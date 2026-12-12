import { test, expect, type Page } from "@playwright/test";

/* ============================================================================
 * Valuation Overhaul — Evidence-Based E2E Regression (gates 3, 4, 5, 6, E2E)
 * ============================================================================
 *
 * Each describe block maps 1:1 to a phase gate in docs/EVIDENCE_LEDGER.md.
 * Assertions are written against measured reality (see the ledger's Phase 2
 * execution-log row for RBLX) plus the code contracts in this repo:
 *
 *   - Gate 3  → exactly 2 critical-path requests (valuation-summary + quote),
 *                no legacy per-method GETs, 0 console 404s, users/sync <= 1
 *   - Gate 4  → /internal/trace: v_valuation_latest_runs executes recorded
 *                with on_loop_count === 0 (Phase 4 asyncio.to_thread proof),
 *                event-loop lag p95 < 50 ms under load
 *   - Gate 5  → RBLX rule1 = not_applicable/NEGATIVE_EPS (applicability
 *                pre-check), all 5 methods served from the read model
 *   - Gate 6  → deterministic recommendation card ("Valuation Summary" +
 *                "Deterministic" badge, never "AI Summary")
 *
 * RBLX is the regression symbol because the baseline findings (§4.5, §4.6,
 * §4.7) were all confirmed against it: stickerPrice 0, epsForecast -140,
 * recommendation null.
 *
 * Prerequisites: backend + frontend running, global-setup storageState valid.
 * ========================================================================== */

const TRACE_URL = process.env.E2E_API_URL || "http://localhost:8001";
const SYM = "RBLX";

const LEGACY_PER_METHOD = /\/valuations\/(rule1|dcf|ddm|owner_earnings|residual_income)(\/|\?|$)/;
const LEGACY_OVERVIEW = /\/overview(\/|\?|$)/;

interface ApiCall {
  url: string;
  status: number;
}

function collectApiCalls(page: Page): { apiCalls: ApiCall[]; consoleErrors: string[]; pageErrors: string[] } {
  const apiCalls: ApiCall[] = [];
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];

  page.on("response", (resp) => {
    const url = resp.url();
    if (url.includes("/api/")) {
      apiCalls.push({ url, status: resp.status() });
    }
  });
  page.on("console", (msg) => {
    if (msg.type() === "error") {
      consoleErrors.push(msg.text());
    }
  });
  page.on("pageerror", (err) => pageErrors.push(err.message));

  return { apiCalls, consoleErrors, pageErrors };
}

test.describe("Gate 3 — Critical path & request graph (§4.2, §4.4, §4.11)", () => {
  test("VAL-01: Fresh nav fires exactly 1 valuation-summary + 1 quote", async ({ page }) => {
    const { apiCalls } = collectApiCalls(page);

    const summaryRespPromise = page.waitForResponse((r) =>
      r.url().includes("valuation-summary") && r.request().method() === "GET"
    );

    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    const summaryResp = await summaryRespPromise;
    expect(summaryResp.status()).toBe(200);

    // Allow prefetches (fundamentals/moat via idle callback) to settle.
    await page.waitForTimeout(4000);

    const summaries = apiCalls.filter((c) => c.url.includes("valuation-summary"));
    const quotes = apiCalls.filter((c) => c.url.includes(`/stocks/${SYM}/quote`));

    expect(summaries.length, "exactly one valuation-summary request").toBe(1);
    expect(quotes.length, "exactly one quote request").toBe(1);
  });

  test("VAL-02: No legacy per-method valuation GETs or /overview on load", async ({ page }) => {
    const { apiCalls } = collectApiCalls(page);

    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    await summaryRespPromise;
    await page.waitForTimeout(4000);

    const legacyHits = apiCalls.filter((c) =>
      LEGACY_PER_METHOD.test(c.url) || LEGACY_OVERVIEW.test(c.url)
    );

    expect(legacyHits, "no per-method valuation GETs / no /overview").toEqual([]);
  });

  test("VAL-03: 0 console 404s and 0 page errors on load", async ({ page }) => {
    const { consoleErrors, pageErrors } = collectApiCalls(page);

    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    await summaryRespPromise;
    await page.waitForTimeout(4000);

    const console404s = consoleErrors.filter(
      (t) => /404|Failed to load resource|The requested resource/i.test(t)
    );

    expect(console404s, "no console 404s").toEqual([]);
    expect(pageErrors, "no page errors").toEqual([]);
  });

  test("VAL-04: users/sync not per-navigation (<= 1 per fresh nav)", async ({ page }) => {
    const { apiCalls } = collectApiCalls(page);

    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    await summaryRespPromise;
    await page.waitForTimeout(4000);

    const syncs = apiCalls.filter((c) => c.url.includes("users/sync"));
    expect(syncs.length, "users/sync at most once per navigation").toBeLessThanOrEqual(1);
  });

  test("VAL-05: Total API requests per fresh nav well below baseline 15", async ({ page }) => {
    const { apiCalls } = collectApiCalls(page);

    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    await summaryRespPromise;
    await page.waitForTimeout(4000);

    // Baseline (ledger 4.2): 15 API reqs/load. Post-fix expected: summary +
    // quote + holdings + users/sync + 2 idle prefetches ~= 6-7.
    expect(apiCalls.length, "API request count reduced").toBeLessThan(10);
  });
});

test.describe("Gate 5 — Read-model contract & applicability pre-check (§4.3, §4.5, §4.6, §4.8, §4.12)", () => {
  test("VAL-06: Summary payload serves all 5 methods in ONE request", async ({ page, request }) => {
    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    const summaryResp = await summaryRespPromise;
    expect(summaryResp.status()).toBe(200);

    const body = await summaryResp.json();
    const expectedMethods = ["rule1", "dcf", "ddm_gordon", "owner_earnings", "residual_income"];

    for (const m of expectedMethods) {
      expect(body.methods[m], `method ${m} present`).toBeTruthy();
      expect(body.methods[m].status, `method ${m} has status`).toBeTruthy();
    }

    // Endpoint also reachable directly (authenticated API check, gate 4.8):
    const direct = await request.get(`/api/proxy/analysis/${SYM}/valuation-summary`);
    expect(direct.status()).toBe(200);
  });

  test("VAL-07: RBLX rule1 = not_applicable/NEGATIVE_EPS, intrinsicValue null", async ({ page }) => {
    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    const summaryResp = await summaryRespPromise;
    const body = await summaryResp.json();

    const rule1 = body.methods.rule1;
    expect(rule1.status).toBe("not_applicable");
    expect(rule1.reasonCode).toBe("NEGATIVE_EPS");
    expect(rule1.intrinsicValue).toBeNull();
  });

  test("VAL-08: freshnessDays >= 0 for every method (no -140 leak)", async ({ page }) => {
    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    const summaryResp = await summaryRespPromise;
    const body = await summaryResp.json();

    for (const [key, method] of Object.entries(body.methods) as [string, { freshnessDays: number | null }][]) {
      expect(
        method.freshnessDays === null || method.freshnessDays >= 0,
        `${key} freshnessDays >= 0 (got ${method.freshnessDays})`
      ).toBe(true);
    }
  });

  test("VAL-09: Unknown symbol → 404 (per-section isolation, gate 4.8)", async ({ request }) => {
    const resp = await request.get(`/api/proxy/analysis/ZZZZZZ/valuation-summary`);
    expect(resp.status()).toBe(404);
  });
});

test.describe("Gate 6 — Deterministic recommendation when AI unavailable (§4.7)", () => {
  test("VAL-10: Recommendation card shows deterministic fallback, never AI Summary", async ({ page }) => {
    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    await summaryRespPromise;

    const card = page.getByText("Valuation Summary").first();
    await expect(card).toBeVisible({ timeout: 15000 });

    const deterministicBadge = page.getByText("Deterministic", { exact: true });
    await expect(deterministicBadge).toBeVisible();

    const aiSummary = page.getByText("AI Summary", { exact: true });
    expect(await aiSummary.count()).toBe(0);

    const consensus = page.locator("text=Undervalued").or(page.locator("text=Overvalued"))
      .or(page.locator("text=Mixed")).or(page.locator("text=No Data"));
    await expect(consensus.first()).toBeVisible();
  });

  test("VAL-11: Recommendation status never silent-null; deterministic text when disabled", async ({ page }) => {
    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    const summaryResp = await summaryRespPromise;
    const body = await summaryResp.json();

    const rec = body.recommendation;
    expect(rec, "recommendation object never silent-null").toBeTruthy();
    expect(["pending", "disabled", "available"]).toContain(rec.status);

    if (rec.status === "disabled") {
      expect(rec.reasonCode).toBe("PROVIDER_NOT_CONFIGURED");
      expect(rec.text, "deterministic text present when AI disabled").toBeTruthy();
      expect(rec.provider).toBe("deterministic");
    }

    // UI always renders a summary card — deterministic fallback or AI — never nothing.
    const card = page.getByText("Valuation Summary").or(page.getByText("AI Summary"));
    await expect(card.first()).toBeVisible();
  });
});

test.describe("Gate 4 — Server-side trace: no sync .execute() on event loop (§4.1)", () => {
  test("VAL-12: v_valuation_latest_runs executes off-loop; lag p95 < 50ms", async ({ page }) => {
    // Generate authenticated load so the summary read-model query runs.
    const summaryRespPromise = page.waitForResponse((r) => r.url().includes("valuation-summary"));
    await page.goto(`/analysis/${SYM}`, { waitUntil: "domcontentloaded" });
    await summaryRespPromise;
    await page.waitForTimeout(1500);

    // Backend JWT auth requires an Authorization bearer even when the browser
    // cookie jar is shared: the __session cookie is scoped to localhost:3100 and
    // is not sent to the isolated API on 127.0.0.1:8101. Forward it explicitly
    // from the saved session; never log the token value.
    const sessionCookie = (await page.context().cookies()).find(
      (cookie) => cookie.name === '__session',
    );
    if (!sessionCookie?.value) {
      throw new Error('authenticated session cookie missing for trace evidence');
    }
    const resp = await page.request.get(`${TRACE_URL}/internal/trace`, {
      headers: { Authorization: `Bearer ${sessionCookie.value}` },
    });
    if (!resp.ok()) {
      const body = (await resp.text()).slice(0, 300);
      throw new Error(`trace endpoint returned HTTP ${resp.status()}: ${body}`);
    }
    const trace = await resp.json();

    const summaryQuery = trace.execute_by_table?.["v_valuation_latest_runs"];
    expect(summaryQuery, "read-model query traced").toBeTruthy();
    expect(summaryQuery.count).toBeGreaterThanOrEqual(1);
    expect(summaryQuery.on_loop_count, "no sync .execute() on loop (Phase 4)").toBe(0);

    expect(trace.event_loop_lag_ms.p95, "event-loop lag p95 < 50ms").toBeLessThan(50);
  });

  test("VAL-12-negative: anonymous trace access is denied", async ({ request }) => {
    // The isolated APIRequestContext has no browser cookies. This is the
    // negative contract; do not remove auth from the endpoint to make VAL-12 pass.
    const resp = await request.get(`${TRACE_URL}/internal/trace`);
    expect(resp.status(), "anonymous trace access must return 401").toBe(401);
  });
});
