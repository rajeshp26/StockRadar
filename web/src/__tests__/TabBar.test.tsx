import { describe, it, expect, vi } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

import { TabBar } from "@/features/portfolio/components/TabBar";

describe("TabBar — tab semantics and keyboard travel", () => {
    it("exposes a tablist with one selected tab", () => {
        render(<TabBar activeTab="overview" onTabChange={vi.fn()} />);

        expect(
            screen.getByRole("tablist", { name: "Portfolio sections" })
        ).toBeInTheDocument();
        expect(screen.getByRole("tab", { name: /overview/i })).toHaveAttribute(
            "aria-selected",
            "true"
        );
        expect(screen.getByRole("tab", { name: /risk/i })).toHaveAttribute(
            "aria-selected",
            "false"
        );
    });

    it("moves selection with ArrowRight and ArrowLeft", () => {
        const onTabChange = vi.fn();
        render(<TabBar activeTab="overview" onTabChange={onTabChange} />);

        fireEvent.keyDown(screen.getByRole("tab", { name: /overview/i }), {
            key: "ArrowRight",
        });
        expect(onTabChange).toHaveBeenLastCalledWith("dividends");

        fireEvent.keyDown(screen.getByRole("tab", { name: /overview/i }), {
            key: "ArrowLeft",
        });
        expect(onTabChange).toHaveBeenLastCalledWith("connections");
    });

    it("jumps to the first and last tab with Home and End", () => {
        const onTabChange = vi.fn();
        render(<TabBar activeTab="overview" onTabChange={onTabChange} />);

        fireEvent.keyDown(screen.getByRole("tab", { name: /overview/i }), {
            key: "End",
        });
        expect(onTabChange).toHaveBeenLastCalledWith("connections");

        fireEvent.keyDown(screen.getByRole("tab", { name: /overview/i }), {
            key: "Home",
        });
        expect(onTabChange).toHaveBeenLastCalledWith("overview");
    });

    it("omits the transactions tab when showTransactions is false", () => {
        render(
            <TabBar
                activeTab="overview"
                onTabChange={vi.fn()}
                showTransactions={false}
            />
        );

        expect(screen.queryByRole("tab", { name: /transaction/i })).toBeNull();
    });
});
