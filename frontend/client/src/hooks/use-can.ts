import { useAuth } from "@/contexts/AuthContext";

/**
 * Whether the signed-in user may do `action` on an API resource. The server
 * enforces this either way; here it only keeps a button from being offered that
 * would answer 403. The company's feature cap binds admins too.
 */
export function useCan() {
  const { user, isAdmin } = useAuth();
  const grants = (perms: any, resource: string, action: string) =>
    Array.isArray(perms?.endpoints?.[resource]) && perms.endpoints[resource].includes(action);
  return (resource: string, action: "create" | "read" | "update" | "delete"): boolean => {
    const own = (user as any)?.effective_permissions ?? null;
    const company = (user as any)?.account_permissions ?? null;
    return (isAdmin || grants(own, resource, action)) && (!company || grants(company, resource, action));
  };
}
