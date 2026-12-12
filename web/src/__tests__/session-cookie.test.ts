import { afterEach, describe, expect, it, vi } from "vitest";

import {
  SESSION_PERSIST_ERROR,
  persistSessionCookie,
} from "@/lib/session-cookie";

describe("persistSessionCookie (WEB-005)", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it("resolves when the server accepts the session", async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200 });
    vi.stubGlobal("fetch", fetchMock);

    await expect(persistSessionCookie("access-token")).resolves.toBeUndefined();
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it("throws on a non-2xx response instead of silently succeeding", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: false, status: 401 })
    );

    await expect(persistSessionCookie("bad-token")).rejects.toThrow(
      SESSION_PERSIST_ERROR
    );
  });

  it("throws on a network error", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));

    await expect(persistSessionCookie("access-token")).rejects.toThrow(
      SESSION_PERSIST_ERROR
    );
  });
});
