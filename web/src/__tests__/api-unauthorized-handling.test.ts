import { beforeEach, describe, expect, it, vi } from "vitest";

const { unauthorizedHandler } = vi.hoisted(() => ({
  unauthorizedHandler: vi.fn(),
}));

vi.mock("@/features/auth/services/token-manager", () => ({
  getUnauthorizedHandler: () => unauthorizedHandler,
}));

import api from "@/lib/api";

function failingAdapter(status: number) {
  return () =>
    Promise.reject({
      isAxiosError: true,
      config: {},
      message: "Request failed",
      response: { status, data: { detail: "denied" } },
    });
}

describe("API unauthorized handling (WEB-004)", () => {
  beforeEach(() => {
    unauthorizedHandler.mockClear();
  });

  it("signs out on 401 and rejects with the status", async () => {
    await expect(
      api.get("/protected", { adapter: failingAdapter(401) } as never)
    ).rejects.toMatchObject({ status: 401 });
    expect(unauthorizedHandler).toHaveBeenCalledTimes(1);
  });

  it("does NOT sign out on a 403 authorization/CSRF rejection", async () => {
    await expect(
      api.get("/protected", { adapter: failingAdapter(403) } as never)
    ).rejects.toMatchObject({ status: 403 });
    expect(unauthorizedHandler).not.toHaveBeenCalled();
  });

  it("does not sign out on other errors", async () => {
    await expect(
      api.get("/protected", { adapter: failingAdapter(500) } as never)
    ).rejects.toMatchObject({ status: 500 });
    expect(unauthorizedHandler).not.toHaveBeenCalled();
  });
});
