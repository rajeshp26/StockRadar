// @vitest-environment node
import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";

import { checkRateLimit } from "@/lib/rate-limit";

const source = readFileSync(new URL("../lib/rate-limit.ts", import.meta.url), "utf8");

describe("optional Upstash dependency resolution (WEB-023)", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.restoreAllMocks();
  });

  it("does not hand a static optional specifier to the bundler", () => {
    expect(source).not.toMatch(/import\(["']@upstash\//);
    expect(source).toContain("/* webpackIgnore: true */ name");
    expect(source).toContain('["@upstash", packageName].join("/")');
  });

  it("falls back to the in-memory limiter when the optional packages are absent", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("UPSTASH_REDIS_REST_URL", "http://localhost.invalid");
    vi.stubEnv("UPSTASH_REDIS_REST_TOKEN", "test-token");
    const error = vi.spyOn(console, "error").mockImplementation(() => {});

    await expect(checkRateLimit(`web023-${Date.now()}`, "read")).resolves.toBe(true);
    expect(error).toHaveBeenCalledWith(
      expect.stringContaining("Optional module @upstash/ratelimit unavailable"),
      expect.any(String),
    );
  });
});
