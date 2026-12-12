import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import {
  ACCOUNT_TYPE_COLORS,
  DEFAULT_ACCOUNT_TYPE_COLOR,
} from "@/features/portfolio/types/portfolio.types";

describe("account type badge classes (WEB-016)", () => {
  it("uses complete static Tailwind class strings", () => {
    expect(Object.keys(ACCOUNT_TYPE_COLORS)).toEqual([
      "TFSA", "RRSP", "Non-registered", "FHSA", "401k", "IRA", "Roth IRA",
    ]);
    for (const classes of Object.values(ACCOUNT_TYPE_COLORS)) {
      expect(classes).toMatch(/^bg-\w+-500\/10 text-\w+-400 ring-\w+-500\/20$/);
    }
    expect(DEFAULT_ACCOUNT_TYPE_COLOR).toMatch(
      /^bg-\w+-500\/10 text-\w+-400 ring-\w+-500\/20$/,
    );
  });

  it("never interpolates a color name into a class template", () => {
    const source = readFileSync(
      resolve(process.cwd(), "src/features/portfolio/components/PortfolioOverview.tsx"),
      "utf8",
    );
    expect(source).not.toMatch(/bg-\$\{/);
    expect(source).not.toMatch(/text-\$\{/);
  });
});
