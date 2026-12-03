import type { User } from "@supabase/supabase-js";

import { supabase } from "@/integrations/supabase/client";

/** The display name given at sign-up (stored by Supabase Auth as user metadata). */
export function signupDisplayName(user: Pick<User, "user_metadata"> | null | undefined): string | null {
  const meta = user?.user_metadata as Record<string, unknown> | undefined;
  for (const key of ["display_name", "full_name", "name"]) {
    const value = meta?.[key];
    if (typeof value === "string" && value.trim()) return value.trim().slice(0, 80);
  }
  return null;
}

let synced = false;

/**
 * Copies the sign-up display name into profiles.preferred_name when the profile has none.
 *
 * The database trigger that creates a profile on sign-up stores only the user id, so the name
 * typed on the sign-up form never reached the profile. This runs once per page load for the
 * signed-in user (RLS: only their own row can be updated) and never overwrites a saved name.
 */
export async function syncProfileNameFromSignup(user: User): Promise<void> {
  if (synced) return;
  synced = true;
  const name = signupDisplayName(user);
  if (!name) return;
  try {
    const { data, error } = await supabase
      .from("profiles")
      .select("preferred_name")
      .eq("id", user.id)
      .maybeSingle();
    if (error || !data || data.preferred_name) return;
    await supabase
      .from("profiles")
      .update({ preferred_name: name })
      .eq("id", user.id)
      .is("preferred_name", null);
  } catch {
    synced = false; // try again on the next navigation
  }
}
