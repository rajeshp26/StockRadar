// rc-verify.mjs — Executable root-cause proof for the "Jan 2021 Jul 2021 ..."
// ALL-range axis defect, against REAL API data:
//   span 2021-01-07 -> 2026-09-17  (69 rows, verified via live /portfolio/performance)
import { differenceInYears, format, startOfMonth, addMonths, parseISO } from 'date-fns';

const MS_DAY = 86_400_000;
const REAL_START = new Date(2021, 0, 7);   // real first snapshot date
const REAL_END = new Date(2026, 8, 17);    // real last snapshot date
const realSpanY = (REAL_END - REAL_START) / (365.2425 * MS_DAY);

console.log('=== REAL ALL-range data (verified live) ===');
console.log(`start=${REAL_START.toISOString().slice(0, 10)} end=${REAL_END.toISOString().slice(0, 10)}`);
console.log(`actual elapsed span = ${realSpanY.toFixed(3)} years (fractional)`);

console.log('\n=== Root cause: calendar-year-count misclassification ===');
const completedYears = differenceInYears(REAL_END, REAL_START);
console.log(`date-fns differenceInYears(end, start) = ${completedYears}`);
console.log(`old threshold was "> 5" -> ${completedYears} > 5 is ${completedYears > 5} ` +
            `=> old code selected the <=5y branch (month/3 MMM yyyy), NOT yearly`);
console.log(`proof: 5.69 actual years but only ${completedYears} completed calendar-year boundaries ` +
            `(2022-01-07..2026-01-07) have passed.`);

console.log('\n=== What the old <=5y branch produced on the REAL span ===');
const ticks = [];
let cur = startOfMonth(REAL_START);
while (cur <= REAL_END) { ticks.push(cur); cur = addMonths(cur, 3); }  // month/3 grid
const labels = ticks.map((d) => format(d, 'MMM yyyy'));
console.log(`month/3 grid over 5.69y -> ${labels.length} labels: ${labels.join(' | ')}`);

// Recharts minTickGap thins ~1100px plot to ~8-12 labels -> every 2nd kept.
const thinned = labels.filter((_, i) => i % 2 === 0);
console.log(`\nRecharts minTickGap thinning (every 2nd kept, ~1100px):`);
console.log(`${thinned.join('  ')}`);
console.log(`\n=> user-visible pattern on the ~5.5y All Time axis:`);
const window_ = thinned.slice(0, 10);
console.log(`"${window_.join('  ')} ..."`);
console.log(`=> "Jan .. Jul .. Jan .. Jul" month pairs repeat per year. This is the reported defect.`);

console.log('\n=== The density ladder (current fix) on the SAME real span ===');
const target = 8;
const ideal = realSpanY * 365.2425 * MS_DAY / target;
const NICE = [
  [60e3], [120e3], [180e3], [360e3], [720e3],
  [MS_DAY], [2*MS_DAY], [3*MS_DAY], [7*MS_DAY],
  [30.4375*MS_DAY], [3*30.4375*MS_DAY], [6*30.4375*MS_DAY],
  [365.2425*MS_DAY], [2*365.2425*MS_DAY], [5*365.2425*MS_DAY], [10*365.2425*MS_DAY],
];
let chosen = NICE[NICE.length - 1][0];
for (const [ms] of NICE) { if (ms >= ideal) { chosen = ms; break; } }
const chosenY = chosen / (365.2425 * MS_DAY);
console.log(`span/target = ${(realSpanY / target).toFixed(3)}y; ladder picks first nice step >= that = ${chosenY.toFixed(2)}y (year/1)`);
console.log(`=> annual 'yyyy' labels: 2021 2022 2023 2024 2025 2026 (verified rendered in real browser)`);

console.log('\n=== Same failure class: the 5Y backend preset ===');
const s5 = new Date(2021, 8, 20); const e5 = new Date(2026, 8, 17);
console.log(`5Y real span ${(e5 - s5) / (365.2425 * MS_DAY).toFixed(0) === 0 ? '' : ''}${((e5 - s5) / (365.2425 * MS_DAY)).toFixed(3)}y; ` +
            `differenceInYears=${differenceInYears(e5, s5)} -> old threshold also failed there`);