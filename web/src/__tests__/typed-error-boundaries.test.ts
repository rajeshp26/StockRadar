import { describe, expect, it } from "vitest";

import {
  errorCode,
  errorMessage,
  errorStatus,
  type ApiErrorLike,
} from "@/lib/errors";

/**
 * WEB-018: API/auth call sites must be able to narrow `unknown` thrown values
 * through typed helpers instead of casting to `any`. These tests pin the
 * observable contract those helpers provide.
 */
describe("typed error boundaries (WEB-018)", () => {
  it("reads an axios-style response detail before the top-level message", () => {
    const error: ApiErrorLike = {
      message: "Request failed with status code 500",
      response: { status: 500, data: { detail: "Server exploded" } },
    };

    expect(errorMessage(error)).toBe("Server exploded");
  });

  it("falls back to the top-level message, then to the supplied default", () => {
    expect(errorMessage({ message: "oops" })).toBe("oops");
    expect(errorMessage("not an object")).toBe("Request failed");
    expect(errorMessage(null, "custom fallback")).toBe("custom fallback");
  });

  it("reads status from an axios-style response, then from the error itself", () => {
    expect(errorStatus({ response: { status: 404 } })).toBe(404);
    expect(errorStatus({ status: 403 })).toBe(403);
    expect(errorStatus(new Error("no status"))).toBeUndefined();
  });

  it("reads a code only when it is a usable string", () => {
    expect(errorCode({ code: "ECONNABORTED" })).toBe("ECONNABORTED");
    expect(errorCode({ code: 42 })).toBeUndefined();
    expect(errorCode(undefined)).toBeUndefined();
  });
});
