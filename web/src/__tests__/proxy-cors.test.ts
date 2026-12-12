import { describe, expect, it } from "vitest";

import {
  isAllowedProxyPreflightOrigin,
  parseAllowedProxyOrigins,
} from "@/lib/proxy-cors";

describe("proxy CORS preflight (WEB-007)", () => {
  it("allows nothing when no origins are configured", () => {
    expect(parseAllowedProxyOrigins(undefined)).toEqual([]);
    expect(isAllowedProxyPreflightOrigin("https://evil.example", [])).toBe(false);
  });

  it("accepts only exact configured origins", () => {
    const allowed = parseAllowedProxyOrigins(
      " https://app.example.com , https://preview.example.com ",
    );
    expect(isAllowedProxyPreflightOrigin("https://app.example.com", allowed)).toBe(true);
    expect(isAllowedProxyPreflightOrigin("https://app.example.com.evil.test", allowed)).toBe(false);
    expect(isAllowedProxyPreflightOrigin("http://app.example.com", allowed)).toBe(false);
  });

  it("rejects wildcard and missing origins even if configured", () => {
    const allowed = parseAllowedProxyOrigins("*,");
    expect(allowed).toEqual([]);
    expect(isAllowedProxyPreflightOrigin("*", ["*"])).toBe(false);
    expect(isAllowedProxyPreflightOrigin(null, ["https://app.example.com"])).toBe(false);
  });
});
