import { useQuery } from "@tanstack/react-query";

import { api } from "@/lib/api/endpoints";
import { isApiConfigured } from "@/lib/api/client";

/**
 * Whether the signed-in user holds the admin role, as the backend sees it (GET /api/v1/me,
 * which reads public.user_roles server-side). user_roles has no client grants, so a direct
 * Supabase read always fails; asking the backend is the only reliable check.
 *
 * Only decides what the UI shows: every privileged backend endpoint re-checks the role itself.
 */
export function useAdminStatus(): { isAdmin: boolean; isPending: boolean; error: Error | null } {
  const query = useQuery({
    queryKey: ["me"],
    staleTime: 5 * 60_000,
    retry: false,
    enabled: isApiConfigured(),
    queryFn: ({ signal }) => api.getMe(signal),
  });
  return {
    isAdmin: query.data?.is_admin === true,
    isPending: isApiConfigured() && query.isPending,
    error: query.error,
  };
}

export function useAdminRole(): boolean {
  return useAdminStatus().isAdmin;
}
