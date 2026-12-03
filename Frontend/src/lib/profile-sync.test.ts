import { describe, expect, it } from "vitest";

import { signupDisplayName } from "./profile-sync";

describe("signupDisplayName", () => {
  it("reads the name the sign-up form stores as display_name", () => {
    expect(signupDisplayName({ user_metadata: { display_name: "  Ayesha  " } })).toBe("Ayesha");
  });

  it("accepts OAuth name fields and ignores blanks", () => {
    expect(signupDisplayName({ user_metadata: { full_name: "Ali Raza" } })).toBe("Ali Raza");
    expect(signupDisplayName({ user_metadata: { display_name: "   " } })).toBeNull();
    expect(signupDisplayName({ user_metadata: {} })).toBeNull();
    expect(signupDisplayName(null)).toBeNull();
  });

  it("caps the length to what the profile form allows", () => {
    expect(signupDisplayName({ user_metadata: { display_name: "x".repeat(200) } })).toHaveLength(80);
  });
});
