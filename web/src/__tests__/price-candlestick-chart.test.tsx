import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";
import React from "react";

// KLineChart is canvas + imperative. The test pins the contract this component
// owns: init once, symbol/period/loader wiring, indicator placement, a data
// reload when a period lands, and dispose on unmount.
const { chart, initMock, disposeMock } = vi.hoisted(() => {
  const chart = {
    setSymbol: vi.fn(),
    setPeriod: vi.fn(),
    setDataLoader: vi.fn(),
    createIndicator: vi.fn(),
    setStyles: vi.fn(),
    resetData: vi.fn(),
    scrollToRealTime: vi.fn(),
    resize: vi.fn(),
  };
  return { chart, initMock: vi.fn(() => chart), disposeMock: vi.fn() };
});

vi.mock("klinecharts", () => ({ init: initMock, dispose: disposeMock }));

const { usePriceHistoryMock } = vi.hoisted(() => ({ usePriceHistoryMock: vi.fn() }));

vi.mock("@/features/portfolio/hooks/usePortfolio", () => ({
  usePriceHistory: usePriceHistoryMock,
}));

import { PriceCandlestickChart } from "@/features/analysis/components/price-candlestick-chart";

const ROWS = [
  { date: "2026-12-09", open: 100, high: 105, low: 99, close: 104, volume: 1000 },
  { date: "2026-12-10", open: 104, high: 108, low: 103, close: 107, volume: 1200 },
  { date: "2026-12-11", open: 107, high: 112, low: 106, close: 110, volume: 900 },
];

function history(rows: typeof ROWS | { date: string; open: null; high: null; low: null; close: null; volume: null }[]) {
  return {
    data: { success: true, symbol: "AAPL", days: 365, data: rows },
    isLoading: false,
    isError: false,
  };
}

describe("PriceCandlestickChart", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    usePriceHistoryMock.mockReturnValue(history(ROWS));
  });

  it("maps OHLC rows into the chart's data loader", () => {
    render(<PriceCandlestickChart symbol="AAPL" />);

    expect(initMock).toHaveBeenCalledTimes(1);
    expect(chart.setSymbol).toHaveBeenCalledWith({
      ticker: "AAPL",
      pricePrecision: 2,
      volumePrecision: 0,
    });
    expect(chart.setPeriod).toHaveBeenCalledWith({ type: "day", span: 1 });

    const loader = chart.setDataLoader.mock.calls[0][0];
    const callback = vi.fn();
    loader.getBars({ callback });

    const bars = callback.mock.calls[0][0];
    expect(bars).toHaveLength(3);
    expect(bars[0]).toEqual({
      timestamp: Date.parse("2026-12-09T00:00:00Z"),
      open: 100,
      high: 105,
      low: 99,
      close: 104,
      volume: 1000,
    });
    expect(chart.resetData).toHaveBeenCalled();
  });

  it("puts MA on the candle pane and VOL in its own pane", () => {
    render(<PriceCandlestickChart symbol="AAPL" />);

    expect(chart.createIndicator).toHaveBeenCalledWith({
      name: "MA",
      paneId: "candle_pane",
    });
    expect(chart.createIndicator).toHaveBeenCalledWith({ name: "VOL" });
  });

  it("renders an accessible OHLC table and the period change", () => {
    render(<PriceCandlestickChart symbol="AAPL" />);

    const table = screen.getByRole("table");
    expect(table).toBeInTheDocument();
    expect(screen.getAllByRole("row")).toHaveLength(4); // header + 3 sessions
    // (110 - 100) / 100
    expect(screen.getByText(/10\.00%/)).toBeInTheDocument();
  });

  it("requests a shorter window when the period changes", () => {
    render(<PriceCandlestickChart symbol="AAPL" />);

    fireEvent.click(screen.getByRole("button", { name: "1M" }));

    expect(usePriceHistoryMock).toHaveBeenLastCalledWith("AAPL", 30);
  });

  it("disposes the chart on unmount", () => {
    const { unmount } = render(<PriceCandlestickChart symbol="AAPL" />);

    unmount();

    expect(disposeMock).toHaveBeenCalledTimes(1);
    expect(disposeMock.mock.calls[0][0]).toBeInstanceOf(HTMLElement);
  });

  it("shows an empty state when rows carry no usable prices", () => {
    usePriceHistoryMock.mockReturnValue(
      history([
        { date: "2026-12-09", open: null, high: null, low: null, close: null, volume: null },
      ])
    );

    render(<PriceCandlestickChart symbol="AAPL" />);

    expect(
      screen.getByText(/No daily price history is available for AAPL/)
    ).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });
});
