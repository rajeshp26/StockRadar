import { describe, expect, it } from "vitest";

import { shouldRequireAuth } from "@/lib/proxy-auth-config";

describe("proxy authentication requirement (WEB-002)", () => {
  it("requires auth by default when the variable is omitted in any environment", () => {
    expect(shouldRequireAuth(undefined, "development")).toBe(true);
    expect(shouldRequireAuth(undefined, "test")).toBe(true);
    expect(shouldRequireAuth(undefined, "production")).toBe(true);
  });

  it("requires auth when the variable is empty or malformed", () => {
    expect(shouldRequireAuth("", "development")).toBe(true);
    expect(shouldRequireAuth("yes", "development")).toBe(true);
    expect(shouldRequireAuth(" TRUE ", "development")).toBe(true);
  });

  it("honours an explicit opt-out only outside production", () => {
    expect(shouldRequireAuth("false", "development")).toBe(false);
    expect(shouldRequireAuth("FALSE", "test")).toBe(false);
    expect(shouldRequireAuth(" false ", "staging")).toBe(false);
  });

  it("never allows an opt-out in production, even if explicitly requested", () => {
    expect(shouldRequireAuth("false", "production")).toBe(true);
    expect(shouldRequireAuth("FALSE", "PRODUCTION")).toBe(true);
  });

  it("treats NODE_ENV case-insensitively and defaults to development", () => {
    expect(shouldRequireAuth("false", undefined)).toBe(false);
    expect(shouldRequireAuth("false", " Production ")).toBe(true);
  });
});
