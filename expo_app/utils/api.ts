import AsyncStorage from '@react-native-async-storage/async-storage';
import Constants from 'expo-constants';
import { clearQueryCache, invalidateAfterWrite } from '@/utils/queryClient';

// Set per build profile in eas.json (dev/preview -> api-dev, production ->
// api-prod) and overridable via .env for local `expo start`; resolved by
// app.config.ts into expo config extra.
const API_BASE_URL: string =
  Constants.expoConfig?.extra?.apiBaseUrl ?? 'https://api-prod.karma-grp.com';

/**
 * Any 2xx is a success.
 *
 * Not every read in this API answers 200 — GET
 * /customer-order/with-items-and-invoice/<uuid> returns 201 — and screens that
 * tested for exactly 200 rendered a perfectly good response as a load failure.
 */
export const isOk = (status: number) => status >= 200 && status < 300;

interface ApiResponse<T = any> {
  data?: T;
  error?: string;
  status: number;
}

// Registered by AuthContext so a failed refresh routes the user to login.
let onAuthFailure: (() => void) | null = null;
export const setOnAuthFailure = (handler: (() => void) | null) => {
  onAuthFailure = handler;
};

export const PERMS_VERSION_HEADER = 'X-Perms-Version';

// Registered by AuthContext so a permission change re-reads /auth/me.
let onPermsChanged: (() => void) | null = null;
export const setOnPermsChanged = (handler: (() => void) | null) => {
  onPermsChanged = handler;
};

// The fingerprint the cached `user` object is consistent with. Deliberately not
// persisted: on a cold start AuthContext re-reads /auth/me anyway, so the first
// response of the session seeds this and there is nothing to go stale.
let knownPermsVersion: string | null = null;

/**
 * Notice, from any response, that this user's permissions are no longer what the
 * cached profile says.
 *
 * The server revokes on the next request; the app was the stale half, holding a
 * menu built at mount until it was force-quit. Every response carries the current
 * fingerprint, so ordinary traffic is the discovery channel — no poll, no push.
 *
 * The new version is adopted BEFORE the handler runs, which is what stops a loop:
 * the /auth/me call the handler makes returns this same version, so it reads as a
 * match instead of triggering another refresh, forever.
 */
const notePermsVersion = (response: Response) => {
  const version = response.headers.get(PERMS_VERSION_HEADER);
  if (!version) return;
  if (knownPermsVersion === null) {
    knownPermsVersion = version;
    return;
  }
  if (version === knownPermsVersion) return;
  knownPermsVersion = version;
  onPermsChanged?.();
};

const clearStoredAuth = async () => {
  await AsyncStorage.multiRemove(['access_token', 'refresh_token', 'user_email', 'user_data']);
  // so the next user to sign in on this device is not compared against the
  // previous one's fingerprint
  knownPermsVersion = null;
  clearQueryCache();
};

const isWrite = (method: string | undefined) => !!method && method.toUpperCase() !== 'GET';

// 'ok' = new access token stored; 'rejected' = refresh token invalid/expired
// (log the user out); 'network' = transient failure (keep the session).
type RefreshResult = 'ok' | 'rejected' | 'network';

// Single-flight: many parallel 401s trigger exactly one refresh request.
let refreshPromise: Promise<RefreshResult> | null = null;

const refreshAccessToken = (): Promise<RefreshResult> => {
  if (!refreshPromise) {
    refreshPromise = (async (): Promise<RefreshResult> => {
      const refreshToken = await AsyncStorage.getItem('refresh_token');
      if (!refreshToken) return 'rejected';

      try {
        const response = await fetch(`${API_BASE_URL}/auth/refresh`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${refreshToken}`,
          },
        });
        if (!response.ok) return 'rejected';

        const data = await response.json();
        if (!data?.access_token) return 'rejected';

        await AsyncStorage.setItem('access_token', data.access_token);
        return 'ok';
      } catch (error) {
        // offline / flaky connection: don't kill the session over it
        console.error('Token refresh network error:', error);
        return 'network';
      }
    })();
    refreshPromise.finally(() => {
      refreshPromise = null;
    });
  }
  return refreshPromise;
};

/**
 * How long a request may take before it is abandoned. React Native's fetch has no
 * deadline of its own, so on a dead connection a write would otherwise spin forever.
 * Generous, because trip routing legitimately takes tens of seconds.
 */
const REQUEST_TIMEOUT_MS = 60_000;

/** Returned (as status 0) when a request was abandoned at REQUEST_TIMEOUT_MS. */
export const TIMEOUT_ERROR = 'Request timed out';

export interface ApiOptions extends RequestInit {
  /**
   * Sent as Idempotency-Key. Reuse the same key when retrying the same write: the
   * server then replays the first result instead of recording it twice.
   */
  idempotencyKey?: string;
  /** For a POST that changes nothing, such as a preview: other screens are not refreshed. */
  readOnly?: boolean;
}

/** A fresh key for one user action; keep it until that action has succeeded. */
export const newIdempotencyKey = (): string =>
  'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });

const doFetch = async (endpoint: string, options: ApiOptions): Promise<Response> => {
  const token = await AsyncStorage.getItem('access_token');

  const { idempotencyKey, readOnly: _readOnly, ...init } = options;
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init.headers as Record<string, string>),
  };
  if (idempotencyKey) headers['Idempotency-Key'] = idempotencyKey;

  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${endpoint}`, { ...init, headers, signal: controller.signal });
  } catch (e) {
    if (controller.signal.aborted) throw new Error(TIMEOUT_ERROR);
    throw e;
  } finally {
    clearTimeout(timer);
  }
  // checked here rather than in apiCall so it covers the retried request too,
  // and every caller regardless of status: a 403 is the response most likely to
  // be the first sign that permissions moved.
  notePermsVersion(response);
  return response;
};

export const apiCall = async <T = any>(
  endpoint: string,
  options: ApiOptions = {}
): Promise<ApiResponse<T>> => {
  try {
    let response = await doFetch(endpoint, options);

    // access token expired: refresh once and retry the original request
    if (response.status === 401) {
      const refreshed = await refreshAccessToken();
      if (refreshed === 'ok') {
        response = await doFetch(endpoint, options);
      } else if (refreshed === 'rejected') {
        await clearStoredAuth();
        onAuthFailure?.();
        return {
          status: 401,
          error: 'Session expired',
        };
      } else {
        // transient network problem during refresh: surface the error but
        // keep the tokens so the next attempt can succeed
        return {
          status: 401,
          error: 'Network error during session refresh',
        };
      }
    }

    if (response.ok) {
      const data = await response.json();
      // Every screen's reads refresh after a write, whichever screen made it, so no
      // write path can forget to tell the lists and dashboards it touched.
      if (isWrite(options.method) && !options.readOnly) invalidateAfterWrite();
      return {
        status: response.status,
        data,
      };
    }

    const errorText = await response.text();
    return {
      status: response.status,
      error: errorText,
    };
  } catch (error) {
    console.error('API call error:', error);
    return {
      status: 0,
      error: error instanceof Error ? error.message : 'Network error',
    };
  }
};

// refreshAccessToken: also used by the assistant client, whose streaming requests
// don't go through apiCall but must renew an expired token the same way
export { API_BASE_URL, refreshAccessToken };

/**
 * Human-readable text from an apiCall error body. Domain errors come back as
 * `{"error": ...}`, auth/ACL and gates as `{"msg": ...}` (often with a `code`)
 * — handing the raw body to an Alert shows the user JSON. Falls back to the
 * raw text (trimmed), then to `fallback`.
 */
export function apiErrorText(error: unknown, fallback = ''): string {
  const raw = typeof error === 'string' ? error : error == null ? '' : String(error);
  if (!raw) return fallback;
  // a proxy's HTML error page (nginx 502/504) — markup, not a reason
  if (/^\s*</.test(raw)) return fallback;
  try {
    const parsed = JSON.parse(raw);
    const msg = parsed?.error || parsed?.msg || parsed?.message;
    // a 422 says "Validation error" and puts the useful part in pydantic's details:
    // which field, and what is wrong with it
    const fields = Array.isArray(parsed?.details)
      ? parsed.details
          .map((d: any) => {
            const where = Array.isArray(d?.loc) ? d.loc.filter((p: unknown) => p !== 'body').join('.') : '';
            return [where, d?.msg].filter(Boolean).join(': ');
          })
          .filter(Boolean)
      : [];
    if (typeof msg === 'string' && msg) return fields.length ? `${msg}\n${fields.join('\n')}` : msg;
  } catch {
    // not JSON — a plain-text body
  }
  return raw.slice(0, 300) || fallback;
}
