import type { UserPermissions } from "@/lib/types";

/** An editable copy of a saved or preset checklist, every part included. */
export const copyPerms = (p?: Partial<UserPermissions> | null): UserPermissions => ({
  modules: [...(p?.modules ?? [])],
  endpoints: Object.fromEntries(
    Object.entries(p?.endpoints ?? {}).map(([k, v]) => [k, [...v]])
  ),
  own_only: [...(p?.own_only ?? [])],
});

const ALL_ACTIONS = ["create", "read", "update", "delete"];

/**
 * Permissions saved before this resource existed do not mention it, and the API
 * then follows the dashboard read grant (endpoint_allowed in the backend's
 * common/permissions.py). So a missing key and an empty list mean different things.
 */
export const FOLLOWS_DASHBOARD = "balance_sheet_snapshot";

/** The actions a permissions object really grants on a resource. */
export const grantsOf = (endpoints: Record<string, string[]>, resource: string): string[] =>
  endpoints[resource] ??
  (resource === FOLLOWS_DASHBOARD && endpoints.dashboard?.includes("read") ? ALL_ACTIONS : []);

/** Canonical string form, so two permission sets compare regardless of order. */
export const normalizePerms = (p: UserPermissions): string =>
  JSON.stringify({
    modules: [...(p.modules ?? [])].sort(),
    endpoints: Object.fromEntries(
      Object.entries({
        ...p.endpoints,
        [FOLLOWS_DASHBOARD]: grantsOf(p.endpoints ?? {}, FOLLOWS_DASHBOARD),
      })
        .filter(([, a]) => (a ?? []).length > 0)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([k, v]) => [k, [...v].sort()])
    ),
    own_only: [...(p.own_only ?? [])].sort(),
  });
