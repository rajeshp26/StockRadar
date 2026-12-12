import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

describe("dead proxy stub (WEB-009)", () => {
  it("never dumps request headers or credentials", () => {
    const source = readFileSync(resolve(process.cwd(), "src/proxy.ts"), "utf8");
    expect(source).not.toContain("Object.fromEntries(request.headers)");
    expect(source).not.toContain("x-forwarded-for");
    expect(source).not.toContain("console.log(`[Middleware]");
  });
});
