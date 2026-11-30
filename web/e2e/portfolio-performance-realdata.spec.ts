import { test as base, expect, type Page } from '@playwright/test';

// Real-data end-to-end validation of the portfolio performance chart.
//
// Unlike portfolio-performance-axis.spec.ts (which mocks every portfolio API
// via page.route), this spec runs against the LIVE stack — real backend at
// :8001, real frontend at :3000, real Supabase data for the logged-in user
// (global-setup captures the auth storage state via a real login). The policy
// is data-driven: whatever the live /performance?period=ALL API returns is the
// ground truth the DOM is asserted against.
//
// Covered (All Time / YTD / 1Y, trend + bar):
//   - timeline content  : every rendered x-axis label is a quarter (ALL spans
//                         <= 8y) or a year (ALL spans > 8y), a month with an
//                         optional year suffix (YTD/1Y), and is present in the
//                         real snapshot dates, with no adjacent duplicates
//   - y-axis content    : compact k/M labels, no ".0k" noise (regression for
//                         the pre-fix "20.0k"/"1500.0k" formatter)
//   - correct values    : tooltip for the last point matches the last real
//                         snapshot (date + portfolio + net deposits)
//   - full series shown : bar variant renders one rect per real snapshot
//   - no frozen plateau : the payload tail must vary — regression for the
//                         pre-fix cascade freeze that pinned every interior
//                         point at one stale anchor (flat line + false spike)

type Snapshot = { date: string; value: number; cost_basis: number; net_deposits: number };

/**
 * The payload the chart itself received, per period.
 *
 * The DOM must be asserted against the data the chart actually rendered, and the harness must not
 * add load the product then has to survive. Both rule out issuing a second request from the test:
 *
 *   * a duplicate `page.request.get('/api/proxy/portfolio/performance?period=X')` is a DIFFERENT
 *     query from the chart's own (`...&period=X&account_ids=7,8,9`), so it compares the DOM
 *     against a payload the chart never received;
 *   * `/portfolio/performance` is rate-limited at 20/minute per user
 *     [VERIFIED: backend/api/portfolio.py:1796-1797]. Measured in a full 8-test run (two
 *     projects, one worker): the duplicates exhausted the budget and the backend answered `429`
 *     on `?period=YTD`, which surfaced as `expect(resp.ok()).toBe(true)` failing in the mobile
 *     project only -- the desktop project had spent the budget first. The product was healthy;
 *     the harness was the load.
 *
 * Listening to the chart's own response fixes both: no extra requests, and the assertion is
 * against the exact payload the DOM was built from.
 */
class PerformancePayloads {
  private readonly payloads = new Map<string, Snapshot[]>();
  private readonly failures = new Map<string, string>();
  private readonly waiters = new Map<string, Array<() => void>>();

  resolve(period: string, snapshots: Snapshot[]): void {
    this.payloads.set(period, snapshots);
    this.failures.delete(period);
    const waiting = this.waiters.get(period) ?? [];
    this.waiters.delete(period);
    for (const wake of waiting) wake();
  }

  fail(period: string, detail: string): void {
    this.failures.set(period, detail);
  }

  async get(period: string, timeoutMs = 60000): Promise<Snapshot[]> {
    const ready = this.payloads.get(period);
    if (ready) return ready;

    let timer: ReturnType<typeof setTimeout> | undefined;
    const arrived = await Promise.race([
      new Promise<Snapshot[]>((resolve) => {
        const waiting = this.waiters.get(period) ?? [];
        waiting.push(() => resolve(this.payloads.get(period)!));
        this.waiters.set(period, waiting);
      }),
      new Promise<null>((resolve) => {
        timer = setTimeout(() => resolve(null), timeoutMs);
        timer.unref?.();
      }),
    ]);
    clearTimeout(timer);

    if (arrived) return arrived;
    const failure = this.failures.get(period);
    throw new Error(
      `the chart never received a successful /portfolio/performance?period=${period} payload` +
        (failure ? ` (last response: ${failure})` : ' (no request observed)') +
        ' -- the DOM cannot be asserted against real data'
    );
  }
}

const test = base.extend<{ performance: PerformancePayloads }>({
  // `auto: true` is load-bearing: Playwright sets a fixture up when the test body asks for it,
  // which is AFTER `beforeEach`. A non-auto fixture therefore missed the payload the chart fetches
  // on mount (period 1Y) -- measured: both `trend 1Y` tests failed with "no request observed"
  // while ALL/YTD passed, because those periods are clicked in the test body. Auto fixtures are
  // set up before hooks, so the mount-time request is captured.
  performance: [
    async ({ page }, use) => {
      const performance = new PerformancePayloads();
      page.on('response', (response) => {
        if (!response.url().includes('/api/proxy/portfolio/performance')) return;
        const period = new URL(response.url()).searchParams.get('period') ?? '1Y';
        if (!response.ok()) {
          performance.fail(period, `HTTP ${response.status()}`);
          return;
        }
        response
          .json()
          .then((body) => {
            if (body?.success && Array.isArray(body.snapshots)) {
              performance.resolve(period, body.snapshots as Snapshot[]);
            } else {
              performance.fail(period, 'response was not a success payload');
            }
          })
          .catch((err: Error) => performance.fail(period, `unparseable body: ${err.message}`));
      });
      await use(performance);
    },
    { auto: true },
  ],
});

const COMPACT_Y_RE = /^[0-9]+(\.[0-9])?[kMB]?$/;
const NOISY_K_RE = /\.0k$/; // the pre-fix "100.0k" shape
const YEAR_RE = /^20\d\d$/;
// "Sep" (single calendar year) or "Sep'25" (the window crosses a calendar year)
const MONTH_RE = /^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)(?:'\d{2})?$/;
const QUARTER_RE = /^Q[1-4]'\d{2}$/;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const MS_PER_YEAR = 365.2425 * 86_400_000;

/** "Q3'25" for an ISO date key — the label chart-time-axis.ts renders. */
function quarterLabel(dateKey: string): string {
  const year = Number(dateKey.slice(0, 4));
  const quarter = Math.floor((Number(dateKey.slice(5, 7)) - 1) / 3) + 1;
  return `Q${quarter}'${String(year).slice(2)}`;
}

/** Span in years between the first and last snapshot date (chronological input). */
function spanYearsBetween(dates: string[]): number {
  const first = new Date(dates[0]).getTime();
  const last = new Date(dates[dates.length - 1]).getTime();
  return (last - first) / MS_PER_YEAR;
}

function perfPanel(page: Page) {
  return page.locator('.glass-panel', { hasText: 'Portfolio Performance' });
}

function perfXAxis(page: Page) {
  return perfPanel(page).locator('.recharts-xAxis .recharts-cartesian-axis-tick-value');
}

function perfYAxis(page: Page) {
  return perfPanel(page).locator('.recharts-yAxis .recharts-cartesian-axis-tick-value');
}

function parseCompact(label: string): number {
  const m = label.match(/^([0-9]+(?:\.[0-9])?)([kMB])?$/);
  if (!m) return NaN;
  const mult = m[2] === 'k' ? 1e3 : m[2] === 'M' ? 1e6 : m[2] === 'B' ? 1e9 : 1;
  return parseFloat(m[1]) * mult;
}

async function selectAllTime(page: Page, performance: PerformancePayloads) {
  return selectPeriod(page, performance, 'All Time', 'ALL');
}

async function selectPeriod(
  page: Page,
  performance: PerformancePayloads,
  label: string,
  period: string
): Promise<Snapshot[]> {
  // The chart defaults to "1Y" on mount, and React Query's staleTime keeps that data fresh, so
  // re-selecting a period fires a network request only on a cache miss. That is why the payload
  // is read from the recorder (which captured the chart's own response) rather than from a
  // `waitForResponse` here -- and why the test issues no request of its own: `/performance` is
  // limited to 20/minute per user, and a duplicate per period exhausted that budget mid-suite.
  const button = page.getByRole('button', { name: label, exact: true });
  await button.click();
  await expect(button).toHaveClass(/active/);

  const snapshots = await performance.get(period);
  expect(snapshots.length).toBeGreaterThan(1);
  return snapshots;
}

async function assertCompactYAxis(page: Page, snapshots: { value: number; net_deposits: number }[]) {
  // Y-axis content: compact k/M labels, correct magnitudes, no pre-fix noise
  await expect(async () => {
    const labels = (await perfYAxis(page).allTextContents()).map((t) => t.trim()).filter((t) => t.length > 0);
    expect(labels.length).toBeGreaterThanOrEqual(3);
    for (const label of labels) {
      expect(COMPACT_Y_RE.test(label)).toBe(true);
      expect(NOISY_K_RE.test(label)).toBe(false);
      expect(parseCompact(label)).not.toBeNaN();
    }
  // 30s, not 10s: on a dev server the period switch waits for a compile, so the retry loop was
  // measuring the bundler rather than the chart. Measured flake in a full 8-test run.
  }).toPass({ timeout: 30000 });

  const yValues = (await perfYAxis(page).allTextContents())
    .map((t) => parseCompact(t.trim()))
    .filter((v) => Number.isFinite(v));
  const maxValue = Math.max(...snapshots.map((s) => s.value), ...snapshots.map((s) => s.net_deposits));
  const topTick = Math.max(...yValues);
  expect(topTick).toBeGreaterThanOrEqual(maxValue * 0.6);
  expect(topTick).toBeLessThanOrEqual(maxValue * 1.1 + 1);
  expect(yValues[0]).toBe(0); // Recharts default domain starts at 0
}

function assertNoFrozenPlateau(snapshots: { value: number }[]) {
  // Regression for the pre-fix cascade freeze: the whole series except the
  // latest date was pinned at one stale anchor, so the payload tail was a
  // constant plateau. A healthy merged series must vary in its last points.
  const tail = snapshots.slice(-4).map((s) => s.value);
  expect(new Set(tail).size).toBeGreaterThanOrEqual(2);
}

async function assertAllTimeAxes(page: Page, snapshots: { date: string; value: number; net_deposits: number }[]) {
  const sortedKeys = snapshots.map((s) => s.date).sort((a, b) => new Date(a).getTime() - new Date(b).getTime());
  const validYears = new Set(sortedKeys.map((s) => s.slice(0, 4)));
  const validQuarters = new Set(sortedKeys.map((s) => quarterLabel(s)));
  // chart-time-axis.ts pin: ALL spans up to 8 years render quarters, longer
  // histories collapse to an annual grid.
  const quarterly = spanYearsBetween(sortedKeys) <= 8;

  // Timeline content: x-axis labels are real quarters (or years for long
  // histories), no adjacent duplicates
  await expect(async () => {
    const labels = (await perfXAxis(page).allTextContents()).map((t) => t.trim()).filter((t) => t.length > 0);
    expect(labels.length).toBeGreaterThanOrEqual(3);
    for (const label of labels) {
      if (quarterly) {
        expect(QUARTER_RE.test(label)).toBe(true);
        expect(validQuarters.has(label)).toBe(true);
      } else {
        expect(YEAR_RE.test(label)).toBe(true);
        expect(validYears.has(label)).toBe(true);
      }
    }
    for (let i = 1; i < labels.length; i++) {
      expect(labels[i]).not.toBe(labels[i - 1]);
    }
  }).toPass({ timeout: 30000 });

  // Timeline coverage: the axes must span the real history (first and last
  // real label both appear among the rendered labels)
  const rendered = (await perfXAxis(page).allTextContents()).map((t) => t.trim()).filter((t) => t.length > 0);
  if (quarterly) {
    const sortedQuarters = [...validQuarters].sort();
    expect(rendered).toContain(sortedQuarters[0]);
    expect(rendered).toContain(sortedQuarters[sortedQuarters.length - 1]);
  } else {
    const sortedYears = [...validYears].sort();
    expect(rendered).toContain(sortedYears[0]);
    expect(rendered).toContain(sortedYears[sortedYears.length - 1]);
  }

  // Y-axis content: compact k/M labels, correct magnitudes, no pre-fix noise
  await assertCompactYAxis(page, snapshots);

  // Every rendered label is drawn exactly once (density grid, not point spam)
  expect(new Set(rendered).size).toBe(rendered.length);
  expect(sortedKeys.length >= 4).toBe(true);
}

async function assertMonthAxes(page: Page, snapshots: { date: string; value: number; net_deposits: number }[]) {
  const validMonths = new Set(snapshots.map((s) => MONTHS[Number(s.date.slice(5, 7)) - 1]));
  const validYears = new Set(snapshots.map((s) => s.date.slice(0, 4)));
  const monthsPresent = validMonths.size;

  // Timeline content: x-axis labels are real months — "Sep" within a single
  // calendar year, "Sep'25" when the window crosses a year — no duplicates
  await expect(async () => {
    const labels = (await perfXAxis(page).allTextContents()).map((t) => t.trim()).filter((t) => t.length > 0);
    expect(labels.length).toBeGreaterThanOrEqual(2);
    for (const label of labels) {
      expect(MONTH_RE.test(label)).toBe(true);
      expect(validMonths.has(label.slice(0, 3))).toBe(true);
      if (label.length > 3) {
        expect(validYears.has(`20${label.slice(4, 6)}`)).toBe(true);
      }
    }
    for (let i = 1; i < labels.length; i++) {
      expect(labels[i]).not.toBe(labels[i - 1]);
    }
  }).toPass({ timeout: 30000 });

  // Timeline coverage: the axis must span the window, not collapse onto a stale sub-range.
  //
  // "First and last real month both appear" is only a valid invariant when the axis has room to
  // draw every month. Two things were wrong with asserting it unconditionally:
  //   * the months were ordered by NAME, not chronologically, so for a window that crosses a
  //     calendar year (Dec'25 -> Nov'26) "last" resolved to December, which is the first month;
  //   * a 375px axis is density-limited by design. Measured on the real stack: a 12-month window
  //     rendered 4 ticks (Jan/Apr/Jul/Nov). That is correct density, not a truncated axis.
  const renderedMonths = (await perfXAxis(page).allTextContents()).map((t) => t.trim()).filter((t) => t.length > 0);
  const monthOf = (label: string) => label.slice(0, 3);
  const chronological = snapshots
    .map((s) => s.date)
    .sort((a, b) => new Date(a).getTime() - new Date(b).getTime());
  const windowMonths: string[] = [];
  for (const key of chronological) {
    const m = MONTHS[Number(key.slice(5, 7)) - 1];
    if (windowMonths[windowMonths.length - 1] !== m) windowMonths.push(m);
  }
  const rendered = renderedMonths.map(monthOf);
  expect(rendered).toContain(windowMonths[0]);
  if (rendered.length >= windowMonths.length) {
    expect(rendered).toContain(windowMonths[windowMonths.length - 1]);
  } else {
    const lastRendered = windowMonths.lastIndexOf(rendered[rendered.length - 1]);
    expect(lastRendered).toBeGreaterThanOrEqual(Math.floor((windowMonths.length - 1) * 0.6));
  }

  // Y-axis content: compact k/M labels, correct magnitudes, no pre-fix noise
  await assertCompactYAxis(page, snapshots);
  expect(monthsPresent >= 2).toBe(true);
}

async function assertLastPointTooltip(
  page: Page,
  snapshots: { date: string; value: number; net_deposits: number }[]
) {
  const last = snapshots[snapshots.length - 1];
  const wrapper = perfPanel(page).locator('.recharts-wrapper');
  // Scroll first, then measure. `boundingBox()` returns VIEWPORT-relative coordinates, so
  // measuring a chart below the fold yields a y past the viewport and `page.mouse.move` lands
  // outside the page -- no hover, no tooltip, and the failure reads as "the tooltip is hidden"
  // rather than "the pointer never reached the chart". Measured on the real stack at the
  // project's 1280x720 viewport: the wrapper sits at y=640 with height=400, so its centre is
  // y=840, 120px below the viewport. It only passed in a 1440x900 window.
  await wrapper.scrollIntoViewIfNeeded();
  const box = await wrapper.boundingBox();
  expect(box).not.toBeNull();
  // Last category center sits ~half a band from the plot's right edge; with
  // default 5px margins, hovering 6-8px inside the right edge targets it.
  const hoverX = box!.x + box!.width - 7;
  const hoverY = box!.y + box!.height / 2;
  expect(hoverY).toBeGreaterThanOrEqual(0);
  expect(hoverY).toBeLessThanOrEqual(page.viewportSize()!.height);
  await page.mouse.move(hoverX, hoverY);

  const tooltip = perfPanel(page).locator('.recharts-tooltip-wrapper');
  await expect(tooltip).toBeVisible({ timeout: 5000 });
  await expect(async () => {
    const text = (await tooltip.allTextContents()).join(' ');
    expect(text).toContain(last.date);
    expect(text).toContain(String(last.value));
    expect(text).toContain(String(last.net_deposits));
  }).toPass({ timeout: 5000 });
}

test.describe('Portfolio performance chart — All Time / YTD / 1Y, REAL data (no mocks)', () => {

  /**
   * Mount the chart before asserting on it.
   *
   * `OverviewTab` renders `LazyPerformanceChart`, which mounts `PortfolioPerformanceChart` only
   * after its placeholder intersects the viewport (IntersectionObserver, `rootMargin: 200px`).
   * A spec that navigates and asserts without scrolling therefore tests a component that was
   * never mounted. Measured on the real stack at the project's 375x812 viewport: 0
   * `.recharts-wrapper`, 8 `.glass-panel`, and no `/api/proxy/portfolio/performance` request --
   * while the same spec passed at 1280x720, where the placeholder happens to start within the
   * 200px margin. The product behaviour (lazy chart) is intentional; the spec was wrong.
   */
  async function mountPerformanceChart(page: Page) {
    const heading = page.getByText('Portfolio Performance', { exact: true });
    for (let i = 0; i < 12; i++) {
      if (await heading.count()) return heading;
      await page.evaluate(() => window.scrollBy(0, 400));
      await page.waitForTimeout(250);
    }
    return heading;
  }

  test.beforeEach(async ({ page }) => {
    await page.goto('/portfolio?tab=overview', { waitUntil: 'domcontentloaded' });
    const heading = await mountPerformanceChart(page);
    await expect(heading).toBeVisible({ timeout: 30000 });
  });

  test('trend ALL: timeline years + compact y-axis + real tooltip + no frozen plateau', async ({ page, performance }) => {
    const snapshots = await selectAllTime(page, performance);
    await assertAllTimeAxes(page, snapshots);
    await assertLastPointTooltip(page, snapshots);
    assertNoFrozenPlateau(snapshots);

    // Trend series both render (portfolio + net deposits)
    expect(await perfPanel(page).locator('.recharts-area').count()).toBe(2);
    await perfPanel(page).screenshot({ path: 'e2e/evidence/portfolio-performance-realdata-trend-ALL.png' });
  });

  test('bar ALL: one rect per real snapshot + same axes and values', async ({ page, performance }) => {
    const snapshots = await selectAllTime(page, performance);
    await page.getByRole('button', { name: 'Bar', exact: true }).click();

    const barSeriesGroups = perfPanel(page).locator('.recharts-bar-rectangles');
    await expect(barSeriesGroups).toHaveCount(2, { timeout: 10000 });
    await expect(barSeriesGroups.nth(0).locator('.recharts-bar-rectangle')).toHaveCount(snapshots.length);
    await expect(barSeriesGroups.nth(1).locator('.recharts-bar-rectangle')).toHaveCount(snapshots.length);

    await assertAllTimeAxes(page, snapshots);
    await assertLastPointTooltip(page, snapshots);
    await perfPanel(page).screenshot({ path: 'e2e/evidence/portfolio-performance-realdata-bar-ALL.png' });
  });

  test('trend YTD: timeline months + compact y-axis + real tooltip + no frozen plateau', async ({ page, performance }) => {
    const snapshots = await selectPeriod(page, performance, 'YTD', 'YTD');
    await assertMonthAxes(page, snapshots);
    await assertLastPointTooltip(page, snapshots);
    assertNoFrozenPlateau(snapshots);

    expect(await perfPanel(page).locator('.recharts-area').count()).toBe(2);
    await perfPanel(page).screenshot({ path: 'e2e/evidence/portfolio-performance-realdata-trend-YTD.png' });
  });

  test('trend 1Y: timeline months + compact y-axis + real tooltip + no frozen plateau', async ({ page, performance }) => {
    const snapshots = await selectPeriod(page, performance, '1Y', '1Y');
    await assertMonthAxes(page, snapshots);
    await assertLastPointTooltip(page, snapshots);
    assertNoFrozenPlateau(snapshots);

    expect(await perfPanel(page).locator('.recharts-area').count()).toBe(2);
    await perfPanel(page).screenshot({ path: 'e2e/evidence/portfolio-performance-realdata-trend-1Y.png' });
  });
});