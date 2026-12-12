// @vitest-environment node
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const DEV_CSRF_STATE_KEY = "__stockerproDevCsrfState";

describe("CSRF dev fallback (WEB-024)", () => {
  beforeEach(() => {
    delete (globalThis as Record<string, unknown>)[DEV_CSRF_STATE_KEY];
  });

  afterEach(() => {
    delete (globalThis as Record<string, unknown>)[DEV_CSRF_STATE_KEY];
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
    vi.resetModules();
  });

  it("uses one ephemeral random secret instead of a fixed fallback", async () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("CSRF_SECRET", "");
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    vi.resetModules();
    const csrf = await import("@/lib/csrf");

    const first = csrf.generateCsrfToken();
    const second = csrf.generateCsrfToken();

    expect(first).not.toBe(second);
    expect(csrf.validateCsrfToken(first)).toBe(true);
    expect(csrf.validateCsrfToken(second)).toBe(true);
    expect(warn).toHaveBeenCalledTimes(1);
    expect(warn).toHaveBeenCalledWith(
      expect.stringContaining("ephemeral development secret"),
    );
  });

  it("still fails closed in production without CSRF_SECRET", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("CSRF_SECRET", "");
    vi.resetModules();
    const csrf = await import("@/lib/csrf");

    expect(() => csrf.generateCsrfToken()).toThrow(/required in production/);
  });
});
