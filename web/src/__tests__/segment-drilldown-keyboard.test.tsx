import { fireEvent, render, screen } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { pushMock } = vi.hoisted(() => ({ pushMock: vi.fn() }));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ push: pushMock }),
}));

import { SegmentDrillDown } from "@/features/portfolio/components/SegmentDrillDown";

describe("segment drill-down keyboard activation (WEB-017)", () => {
  beforeEach(() => pushMock.mockClear());

  it("activates a holding row with both Enter and Space", () => {
    render(
      <SegmentDrillDown
        segmentName="Technology"
        holdings={[
          {
            holding_id: 1,
            symbol: "AAPL",
            company_name: "Apple",
            current_value: 100,
            total_cost: 80,
            unrealized_gain_loss_pct: 25,
          } as never,
        ]}
        onBack={() => undefined}
      />,
    );

    const row = screen.getByRole("button", { name: /AAPL/ });
    fireEvent.keyDown(row, { key: "Enter" });
    fireEvent.keyDown(row, { key: " " });

    expect(pushMock).toHaveBeenCalledTimes(2);
    expect(pushMock).toHaveBeenNthCalledWith(1, "/analysis/AAPL");
    expect(pushMock).toHaveBeenNthCalledWith(2, "/analysis/AAPL");
  });

  it("prevents the browser's default Space scroll", () => {
    render(
      <SegmentDrillDown
        segmentName="Technology"
        holdings={[
          {
            holding_id: 1,
            symbol: "MSFT",
            company_name: "Microsoft",
            current_value: 100,
            total_cost: 80,
            unrealized_gain_loss_pct: 25,
          } as never,
        ]}
        onBack={() => undefined}
      />,
    );

    const row = screen.getByRole("button", { name: /MSFT/ });
    expect(fireEvent.keyDown(row, { key: " " })).toBe(false);
  });
});
