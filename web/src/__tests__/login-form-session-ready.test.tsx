import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  signInWithPassword: vi.fn(),
  waitForSessionReady: vi.fn(),
  push: vi.fn(),
  toast: vi.fn(),
}));

vi.mock("@/lib/supabase", () => ({
  createClient: () => ({ auth: { signInWithPassword: mocks.signInWithPassword } }),
}));

vi.mock("@/providers/auth-provider", () => ({
  useAuth: () => ({ waitForSessionReady: mocks.waitForSessionReady }),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: mocks.push }),
}));

vi.mock("@/hooks/use-toast", () => ({
  useToast: () => ({ toast: mocks.toast }),
}));

import { LoginForm } from "@/components/auth/login-form";

async function submitForm(user: ReturnType<typeof userEvent.setup>) {
  await user.type(screen.getByPlaceholderText("you@example.com"), "user@example.com");
  await user.type(screen.getByPlaceholderText("••••••••"), "password123");
  await user.click(screen.getByRole("button", { name: "Sign In" }));
}

describe("LoginForm waits for session persistence (WEB-005)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mocks.signInWithPassword.mockResolvedValue({
      data: { session: { access_token: "access-token-123" } },
      error: null,
    });
  });

  it("does not navigate until the session is ready, then navigates", async () => {
    let resolveReady!: (ok: boolean) => void;
    mocks.waitForSessionReady.mockImplementation(
      () => new Promise<boolean>((resolve) => { resolveReady = resolve; })
    );

    const user = userEvent.setup();
    render(<LoginForm />);
    await submitForm(user);

    await waitFor(() => {
      expect(mocks.waitForSessionReady).toHaveBeenCalledWith("access-token-123");
    });
    expect(mocks.push).not.toHaveBeenCalled();

    resolveReady(true);

    await waitFor(() => {
      expect(mocks.push).toHaveBeenCalledWith("/dashboard");
    });
  });

  it("does not navigate when session persistence fails", async () => {
    mocks.waitForSessionReady.mockResolvedValue(false);

    const user = userEvent.setup();
    render(<LoginForm />);
    await submitForm(user);

    await waitFor(() => {
      expect(mocks.waitForSessionReady).toHaveBeenCalledWith("access-token-123");
    });
    expect(mocks.push).not.toHaveBeenCalled();
    expect(mocks.toast).toHaveBeenCalledWith(
      expect.objectContaining({ title: "Login Failed", variant: "destructive" })
    );
  });
});
