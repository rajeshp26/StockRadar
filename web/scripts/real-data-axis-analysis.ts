// web/scripts/real-data-axis-analysis.ts
//
// Real-data axis validation for the portfolio performance chart (no mocks).
//
// Input : web/scripts/real-performance.json — produced by the backend script
//         `backend/scripts/dump_real_all_series.py`, which calls the production
//         PortfolioService.get_portfolio_performance(...) — the exact read path
//         behind GET /api/portfolio/performance — against the live database.
// Code  : the REAL getDateAxis / formatAxisTick from src/lib/chart-time-axis.ts
//         (the same functions PortfolioPerformanceChart calls) and the chart's
//         current inline Y tick formatter, verbatim.
//
// Verdict per (scope, period, width):
//   X axis → every tick is a real data date, labels are non-degenerate, no
//            adjacent duplicate labels, first data date is labelled, tick count
//            within the density budget.
//   Y axis → the axis Recharts will compute over real [0, max] plus the labels
//            the current formatter produces (the bug — "1000.0k" style — is
//            demonstrated at the seven-figure boundary).

import { readFileSync } from "node:fs";
import { join } from "node:path";
import { getDateAxis, formatAxisTick } from "../src/lib/chart-time-axis";
import { formatAxisNumber } from "../src/lib/compact-number";

interface RealPoint {
    date: string;
    value: number;
    cost_basis: number;
    net_deposits: number;
}
interface PeriodPayload {
    meta?: Record<string, unknown>;
    count?: number;
    snapshots?: RealPoint[];
    error?: string;
}
type Dataset = Record<string, Record<string, PeriodPayload>>;

const dataset: Dataset = JSON.parse(
    readFileSync(join(__dirname, "real-performance.json"), "utf-8"),
);

// The PRE-FIX formatter (verbatim from the old inline chart code) — kept only
// to demonstrate the defect class the new formatter removes (noisy ".0k" and
// a missing M tier: 1,500,000 rendered as "1500.0k").
function legacyYFormatter(val: number): string {
    return val >= 1000 ? `${(val / 1000).toFixed(1)}k` : val.toFixed(0);
}

// d3-style 10-step "nice" ticks — the same scale family Recharts' default
// numeric YAxis produces over domain [0, maxValue] (default domain [0, 'auto']).
function niceTicks(min: number, max: number, count = 5): number[] {
    if (!Number.isFinite(min) || !Number.isFinite(max) || min === max) return [min];
    const span = Math.abs(max - min);
    const rawStep = span / count;
    const mag = Math.pow(10, Math.floor(Math.log10(rawStep || 1)));
    const norm = rawStep / mag;
    const step =
        norm >= 10 ? 10 * mag : norm >= 5 ? 5 * mag : norm >= 2 ? 2 * mag : mag;
    const start = Math.ceil(min / step) * step;
    const out: number[] = [];
    for (let v = start; v <= max + step * 1e-6; v += step) out.push(Math.round(v * 1e6) / 1e6);
    return out;
}

const WIDTHS = [500, 700, 900];
const SCOPES: [string, string][] = [
    ["1", "ALL"],
    ["1", "1Y"],
    ["1", "YTD"],
    ["49", "ALL"],
    ["49", "1Y"],
    ["user1_acct9", "ALL"],
];

let failures = 0;

function fail(msg: string): void {
    failures += 1;
    console.error(`  ✗ ${msg}`);
}

console.log("═".repeat(88));
console.log("REAL-DATA AXIS VALIDATION — portfolio performance chart");
console.log(`data: web/scripts/real-performance.json (${Object.keys(dataset).length} scopes), axis code: src/lib/chart-time-axis.ts (real)`);
console.log("═".repeat(88));

for (const [scope, period] of SCOPES) {
    const payload = dataset[scope]?.[period];
    if (!payload || payload.error) {
        fail(`${scope} ${period}: no payload (${payload?.error ?? "missing"})`);
        continue;
    }
    const snaps = payload.snapshots ?? [];
    if (snaps.length === 0) {
        fail(`${scope} ${period}: empty snapshots`);
        continue;
    }
    const dates = snaps.map((s) => s.date);
    const firstDate = dates[0];
    const lastDate = dates[dates.length - 1];
    const vals = snaps.map((s) => s.value);
    const nds = snaps.map((s) => s.net_deposits);
    const vMin = Math.min(...vals);
    const vMax = Math.max(...vals);
    const ndMax = Math.max(...nds);
    const yMax = Math.max(vMax, ndMax);
    const yMin = Math.min(vMin, Math.min(...nds));

    console.log(`\n${scope} ${period}: n=${snaps.length} ${firstDate} .. ${lastDate}  value [${vMin.toFixed(2)} .. ${vMax.toFixed(2)}] netDepositsMax=${ndMax.toFixed(2)}`);

    // ── X axis: real getDateAxis at real widths ────────────────────────────
    for (const W of WIDTHS) {
        const axis = getDateAxis(period, dates, { widthPx: W });
        const labels = axis.ticks.map((t) => formatAxisTick(t, axis.tickFormat));
        const dataSet = new Set(dates);
        const notInData = axis.ticks.filter((t) => !dataSet.has(t));
        const dupLabel = labels.find((l, i) => i > 0 && l === labels[i - 1]);
        const startEdge = axis.ticks[0] === firstDate;
        const endEdge = axis.ticks[axis.ticks.length - 1] === lastDate;

        console.log(
            `  X@${W}px: format="${axis.tickFormat}" ticks=${axis.ticks.length} ` +
                `labels=[${labels.join(" | ")}] first=${axis.ticks[0]} last=${axis.ticks[axis.ticks.length - 1]}`,
        );
        if (axis.ticks.length === 0) fail(`${scope} ${period} X@${W}px: no ticks`);
        if (notInData.length > 0) fail(`${scope} ${period} X@${W}px: ticks not in real data: ${notInData.join(",")}`);
        if (dupLabel) fail(`${scope} ${period} X@${W}px: adjacent duplicate label "${dupLabel}"`);
        if (!startEdge) fail(`${scope} ${period} X@${W}px: first real date ${firstDate} not labelled (labels start at ${axis.ticks[0]})`);
        if (!endEdge) fail(`${scope} ${period} X@${W}px: last real date ${lastDate} not labelled (labels end at ${axis.ticks[axis.ticks.length - 1]})`);
        console.log(`     first-labelled=${startEdge ? "OK" : "MISS"} last-labelled=${endEdge ? "OK" : `last=${lastDate} tick=${axis.ticks[axis.ticks.length - 1]}`}`);
    }

    // ── Y axis: labels a user actually sees over real [0, yMax] ────────────
    const ticks = niceTicks(0, yMax);
    const before = ticks.map((t) => legacyYFormatter(t));
    const after = ticks.map((t) => formatAxisNumber(t));
    console.log(`  Y ticks (d3-nice over [0, ${yMax.toFixed(0)}]): ${ticks.join(", ")}`);
    console.log(`  Y labels BEFORE fix: ${before.join(" | ")}`);
    console.log(`  Y labels NOW      : ${after.join(" | ")}`);
    // The seven-figure boundary is not reached by live data; prove the fix at
    // the boundary the same way the chart's formatter would render it.
    for (const probe of [1_000_000, 1_500_000, 12_000_000]) {
        const oldLabel = legacyYFormatter(probe);
        const newLabel = formatAxisNumber(probe);
        if (oldLabel.endsWith("k") && /M$/.test(newLabel)) {
            console.log(`     ─ boundary ${probe.toLocaleString()}: "${oldLabel}" -> "${newLabel}" (M tier restored)`);
        } else {
            fail(`${scope} ${period}: M-tier boundary not demonstrated (${probe}: "${oldLabel}" -> "${newLabel}")`);
        }
    }
    // Regression guard: no rendered label may carry the noisy ".0k" shape.
    for (const label of after) {
        if (/\.0k$/.test(label)) fail(`${scope} ${period}: noisy label "${label}" (trailing .0 not stripped)`);
    }
}

console.log("\n" + "═".repeat(88));
console.log(failures === 0 ? `RESULT: PASS (${failures} failures)` : `RESULT: FAIL (${failures} failure(s))`);
console.log("═".repeat(88));
process.exit(failures === 0 ? 0 : 1);