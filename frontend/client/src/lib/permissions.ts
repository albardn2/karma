import type { UserPermissions } from "@/lib/types";

/** An editable copy of a saved or preset checklist, every part included. */
export const copyPerms = (p?: Partial<UserPermissions> | null): UserPermissions => ({
  modules: [...(p?.modules ?? [])],
  endpoints: Object.fromEntries(
    Object.entries(p?.endpoints ?? {}).map(([k, v]) => [k, [...v]])
  ),
  own_only: [...(p?.own_only ?? [])],
});

/** Canonical string form, so two permission sets compare regardless of order. */
export const normalizePerms = (p: UserPermissions): string =>
  JSON.stringify({
    modules: [...(p.modules ?? [])].sort(),
    endpoints: Object.fromEntries(
      Object.entries(p.endpoints ?? {})
        .filter(([, a]) => (a ?? []).length > 0)
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([k, v]) => [k, [...v].sort()])
    ),
    own_only: [...(p.own_only ?? [])].sort(),
  });
