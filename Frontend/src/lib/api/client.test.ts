import { describe, expect, it } from "vitest";

import { errorMessageFrom } from "./client";

describe("errorMessageFrom", () => {
  it("reads the backend's error envelope", () => {
    const body = { error: { code: "forbidden", message: "Administrator access required.", request_id: "r" } };
    expect(errorMessageFrom(body, 403)).toBe("Administrator access required.");
  });

  it("falls back to FastAPI's detail string, then to the status", () => {
    expect(errorMessageFrom({ detail: "Not Found" }, 404)).toBe("Not Found");
    expect(errorMessageFrom({ detail: [{ msg: "x" }] }, 422)).toBe("Request failed with status 422");
    expect(errorMessageFrom(null, 500)).toBe("Request failed with status 500");
  });
});
