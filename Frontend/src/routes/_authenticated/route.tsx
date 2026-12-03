import { createFileRoute, Outlet, redirect } from "@tanstack/react-router";
import { supabase } from "@/integrations/supabase/client";
import { GlobalFiltersProvider } from "@/lib/filters";
import { syncProfileNameFromSignup } from "@/lib/profile-sync";

/**
 * Managed auth gate for the whole protected subtree. Runs client-side only
 * (the session lives in browser storage), so SSR is disabled here.
 */
export const Route = createFileRoute("/_authenticated")({
  ssr: false,
  beforeLoad: async () => {
    const { data: { user } } = await supabase.auth.getUser();
    if (!user) {
      throw redirect({ to: "/auth" });
    }
    // Non-blocking: the sign-up display name reaches the profile on first sign-in.
    void syncProfileNameFromSignup(user);
  },
  component: () => (
    <GlobalFiltersProvider>
      <Outlet />
    </GlobalFiltersProvider>
  ),
});
