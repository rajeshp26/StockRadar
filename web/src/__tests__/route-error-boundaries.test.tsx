import { fireEvent, render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

import AuthenticatedError from "@/app/(authenticated)/error";
import GlobalError from "@/app/global-error";

describe("route-level error boundaries (WEB-013)", () => {
  afterEach(() => vi.restoreAllMocks());

  it("offers retry and a safe fallback without leaking raw error text", () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const reset = vi.fn();

    render(
      <AuthenticatedError
        error={Object.assign(new Error("SELECT password FROM users"), { digest: "abc123" })}
        reset={reset}
      />,
    );

    expect(screen.getByText("This section could not be loaded")).toBeTruthy();
    expect(screen.getByText("Ref: abc123")).toBeTruthy();
    expect(screen.queryByText(/SELECT password/)).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(reset).toHaveBeenCalledOnce();
    expect(screen.getByRole("link", { name: "Back to portfolio" }).getAttribute("href")).toBe(
      "/portfolio",
    );
  });

  it("provides a standalone root-layout fallback with retry", () => {
    const reset = vi.fn();
    render(<GlobalError error={new Error("root layout broke")} reset={reset} />);

    expect(screen.getByText("StockerPro hit an unexpected error")).toBeTruthy();
    expect(screen.queryByText("root layout broke")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(reset).toHaveBeenCalledOnce();
  });
});
