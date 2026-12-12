import { afterEach, describe, expect, it, vi } from "vitest";

async function loadApiBaseURL() {
  vi.resetModules();
  const { api } = await import("@/lib/api");
  return api.defaults.baseURL;
}

describe("API base URL", () => {
  afterEach(() => {
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it("falls back to the Next.js proxy in production when no override is set", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("NEXT_PUBLIC_API_URL", "");

    expect(await loadApiBaseURL()).toBe("/api/proxy");
  });

  it("honours an explicit backend URL in production", async () => {
    vi.stubEnv("NODE_ENV", "production");
    vi.stubEnv("NEXT_PUBLIC_API_URL", "https://api.example.test");

    expect(await loadApiBaseURL()).toBe("https://api.example.test");
  });

  it("keeps the existing development fallback", async () => {
    vi.stubEnv("NODE_ENV", "development");
    vi.stubEnv("NEXT_PUBLIC_API_URL", "");

    expect(await loadApiBaseURL()).toBe("/api/proxy");
  });
});
