import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

const mockUseAccountLinks = vi.fn();

vi.mock("@/features/portfolio/hooks/usePortfolio", () => ({
    useAccountLinks: () => mockUseAccountLinks(),
}));

import { AccountLinkReconciler } from "@/features/portfolio/components/AccountLinkReconciler";

function link(overrides: Record<string, unknown> = {}) {
    return {
        link_id: 2,
        status: "suggested",
        primary_side: "live",
        match_method: "content",
        match_score: 0.54,
        evidence: { holdings_overlap: 0.4694, transaction_overlap: 0.3391 },
        csv_account: {
            account_id: 9,
            account_name: "TFSA (5ZHK5CAD)",
            account_type: "TFSA",
            currency: "CAD",
            data_source: "csv_import",
            is_active: true,
        },
        live_account: {
            account_id: 26,
            account_name: "Wealthsimple Trade TFSA",
            account_type: "TFSA",
            currency: "CAD",
            data_source: "snaptrade",
            is_active: true,
        },
        created_at: null,
        ...overrides,
    };
}

function harness(overrides: Record<string, unknown> = {}) {
    const confirm = { mutate: vi.fn(), isPending: false };
    const reject = { mutate: vi.fn(), isPending: false };
    const setPrimary = { mutate: vi.fn(), isPending: false };
    mockUseAccountLinks.mockReturnValue({
        links: { isLoading: false, isError: false, data: [link(overrides)] },
        confirm,
        reject,
        setPrimary,
    });
    render(<AccountLinkReconciler />);
    return { confirm, reject, setPrimary };
}

describe("AccountLinkReconciler", () => {
    beforeEach(() => vi.clearAllMocks());

    it("renders the suggestion with both sides and the overlap evidence", () => {
        harness();
        expect(screen.getByTestId("account-link-suggestion")).toBeTruthy();
        expect(screen.getByText(/TFSA \(5ZHK5CAD\)/)).toBeTruthy();
        expect(screen.getByText(/Wealthsimple Trade TFSA/)).toBeTruthy();
        expect(screen.getByText(/47% holdings overlap/)).toBeTruthy();
        expect(screen.getByText(/34% transaction overlap/)).toBeTruthy();
    });

    it("confirms with the live side as primary", () => {
        const { confirm } = harness();
        fireEvent.click(screen.getByTestId("account-link-use-live"));
        expect(confirm.mutate).toHaveBeenCalledWith({ linkId: 2, primarySide: "live" });
    });

    it("confirms with the CSV side as primary", () => {
        const { confirm } = harness();
        fireEvent.click(screen.getByTestId("account-link-use-csv"));
        expect(confirm.mutate).toHaveBeenCalledWith({ linkId: 2, primarySide: "csv" });
    });

    it("rejects a false match", () => {
        const { reject } = harness();
        fireEvent.click(screen.getByTestId("account-link-reject"));
        expect(reject.mutate).toHaveBeenCalledWith(2);
    });

    it("keeps confirmed links collapsed until reviewed", () => {
        harness({ status: "confirmed", primary_side: "live" });
        expect(screen.queryByTestId("account-link-confirmed")).toBeNull();
        fireEvent.click(screen.getByRole("button", { name: /linked to live history/i }));
        expect(screen.getByTestId("account-link-confirmed")).toBeTruthy();
    });

    it("switches the visible source on a confirmed link", () => {
        const { setPrimary } = harness({ status: "confirmed", primary_side: "live" });
        fireEvent.click(screen.getByRole("button", { name: /linked to live history/i }));
        fireEvent.click(screen.getByTestId("account-link-switch-source"));
        expect(setPrimary.mutate).toHaveBeenCalledWith({ linkId: 2, primarySide: "csv" });
    });

    it("renders nothing when there are no links", () => {
        mockUseAccountLinks.mockReturnValue({
            links: { isLoading: false, isError: false, data: [] },
            confirm: { mutate: vi.fn(), isPending: false },
            reject: { mutate: vi.fn(), isPending: false },
            setPrimary: { mutate: vi.fn(), isPending: false },
        });
        const { container } = render(<AccountLinkReconciler />);
        expect(container.firstChild).toBeNull();
    });
});
