# SnapTrade Integration Design

**Status:** Design complete — no open questions, not implemented
**Scope:** Add SnapTrade as a second ingestion mechanism alongside CSV upload
**Related:** [PORTFOLIO_DESIGN.md](./PORTFOLIO_DESIGN.md) · [EVENT_SOURCING_CQRS_DESIGN.md](./EVENT_SOURCING_CQRS_DESIGN.md)
**Supporting POC:** [`backend/scripts/poc/snaptrade_mapping_poc.py`](../scripts/poc/snaptrade_mapping_poc.py) — 161/161 checks pass, exit 0

---

## Table of Contents

1. [What this document decides](#1-what-this-document-decides)
2. [Verified starting point](#2-verified-starting-point)
3. [Proposed architecture](#3-proposed-architecture)
4. [Authentication models (phased)](#4-authentication-models-phased)
5. [Connection lifecycle](#5-connection-lifecycle)
6. [Data model](#6-data-model)
7. [Sync pipeline: activities → events](#7-sync-pipeline-activities--events)
8. [Positions as source of truth](#8-positions-as-source-of-truth)
9. [Cash handling](#9-cash-handling)
10. [Symbol mapping](#10-symbol-mapping)
11. [Idempotency and replay safety](#11-idempotency-and-replay-safety)
12. [Webhooks](#12-webhooks)
13. [Rate limits, retries, backoff](#13-rate-limits-retries-backoff)
14. [Failure modes](#14-failure-modes)
15. [API contracts](#15-api-contracts)
16. [Frontend](#16-frontend)
17. [Migrations](#17-migrations)
18. [Security and privacy](#18-security-and-privacy)
19. [Test and evidence plan](#19-test-and-evidence-plan)
20. [Rollout](#20-rollout)
21. [Assumptions](#21-assumptions)
22. [Decisions and open questions](#22-decisions-and-open-questions)
23. [Out of scope](#23-out-of-scope)
24. [Production-readiness review](#24-production-readiness-review)
- [Appendix A — POC results](#appendix-a--poc-results)

---

## 1. What this document decides

The request: let a user connect a brokerage account through SnapTrade and have
its trades and positions flow into the existing portfolio analysis, without
rebuilding the portfolio module.

Three decisions are already made by the requester and shape everything below.

| # | Decision | Consequence |
|---|---|---|
| D-1 | **Support both SnapTrade models, phased**: Personal-key single-user first, Commercial multi-user behind a flag | Phase 1 stores no per-user secret at all; Phase 2 adds encrypted `user_secret` storage |
| D-2 | **Sync activities *and* full positions; positions are the source of truth for connected accounts** | Replay still owns realized gains and history; broker positions own quantity/cost |
| D-3 | **Do not write recurring `position_state_checkpoint` events** | A checkpoint clears holdings and cash at its effective date, destroying realized gains and performance history |

D-3 is not a preference. [`shared/replay_engine.py:255-284`](../shared/replay_engine.py)
clears and replaces account state on a checkpoint event, reconstructing each
holding from quantity/average-cost alone — `realized_gain_loss` and `lots`
([`shared/replay_engine.py:30-38`](../shared/replay_engine.py)) are not restored,
so realized gains and lot history are lost. On top of that,
[`infrastructure/repositories/event_store.py:45-79`](../infrastructure/repositories/event_store.py)
rejects a *backdated* projection-sourced state import outright. A nightly
checkpoint would either destroy history or be rejected — both are wrong. The
design therefore never writes one; positions are carried by a dedicated store
(§6) and merged into the read model (§8).

Every decision that was open in an earlier draft is resolved in §22 with the
evidence that settled it. What remains unknown is *vendor behaviour that cannot
be observed without credentials*, enumerated in §19.3, and it is recorded as
assumptions in §21 rather than as an undecided design.

---

## 2. Verified starting point

Everything in this section was read in the repository during this design pass.
It is stated here because the design is only as good as these facts.

### 2.1 The import pipeline already writes events and nothing else

`_process_import_background` resolves duplicate keys **before any write**
([`application/services/portfolio_service.py:355-371`](../application/services/portfolio_service.py)),
resolves companies
([`:394-410`](../application/services/portfolio_service.py)), then appends
`transaction_imported` events and updates account timestamps
([`:446-496`](../application/services/portfolio_service.py)). It does not insert
into `portfolio_transactions`; that table is frozen
([`docs/EVENT_SOURCING_CQRS_DESIGN.md:272`](./EVENT_SOURCING_CQRS_DESIGN.md)).

This is the single most important fact for the design: **a SnapTrade sync can
reuse the exact same persistence step**, with a different upstream adapter.

### 2.2 The event payload is canonical and the identity function is reusable

[`shared/portfolio_event_payload.py:79-95`](../shared/portfolio_event_payload.py)
fixes the key set of every `transaction_imported` payload.
`csv_row_fingerprint` ([`:204-218`](../shared/portfolio_event_payload.py))
canonicalises decimals and hashes a fixed field tuple
([`:174-189`](../shared/portfolio_event_payload.py)).
`csv_import_event_key` ([`:221-230`](../shared/portfolio_event_payload.py))
formats `csv_<brokerage>_<sha256[:32]>_<occurrence>`.

The fingerprint function takes a plain mapping, so it is reusable as-is. Only
the `csv_` prefix is CSV-specific.

### 2.3 The replay engine has a fixed activity vocabulary

[`shared/replay_engine.py:213-225`](../shared/replay_engine.py) declares
`CASH_ACTIVITY_TYPES`, `DEPOSIT_ACTIVITY_TYPES = {"MoneyMovement", "BonusPayment"}`,
`COST_REDUCTION_ACTIVITY_TYPES = {"ReturnOfCapital"}` and
`HOLDING_ACTIVITY_TYPES = set(SHARE_MOVEMENT_ACTIVITY_TYPES)`, where
`SHARE_MOVEMENT_ACTIVITY_TYPES = frozenset({"Trade", "InternalSecurityTransfer"})`
([`shared/cdr_utils.py:156`](../shared/cdr_utils.py)).

SnapTrade's vocabulary (`BUY`, `SELL`, `DIVIDEND`, `REI`, …) is **not** this
vocabulary. Mapping is mandatory; the POC proves each mapped row lands in a set
the engine consumes.

Replay orders events by effective date with corporate actions first
([`shared/replay_engine.py:565-602`](../shared/replay_engine.py)), so *historical*
activities are correct as long as they carry the right `transaction_date`. Only
checkpoint-shaped state imports are date-restricted.

### 2.4 The projection handler owns `portfolio_holdings` and rewrites it wholesale

[`services/event_projection_handler.py:172-208`](../services/event_projection_handler.py)
deletes **all** holdings for an account and re-inserts rows derived from replay
state, via the `atomic_swap_holdings` RPC with a delete+insert fallback.

A SnapTrade positions sync that writes `portfolio_holdings` directly will be
silently erased the next time any event for that account is projected. This is
the second load-bearing constraint, and §8 is entirely about handling it.

`portfolio_holdings.company_id` is `NOT NULL` with a FK to `companies`
([`scripts/restore_all_constraints.sql:165-183`](../scripts/restore_all_constraints.sql)),
so a position with an unresolvable instrument cannot be written at all.
`symbol` is `varchar(20)`. Two row fields are hardcoded: `currency` is always
`"CAD"` and `last_transaction_date` is always *today*
([`services/event_projection_handler.py:187-190`](../services/event_projection_handler.py)),
both of which are wrong for a live broker position (§8.2).

### 2.5 Cash is read from the frozen table

`get_cash_balance` sums `net_cash_amount` from `portfolio_transactions`
([`infrastructure/repositories/portfolio_repository.py:1168-1205`](../infrastructure/repositories/portfolio_repository.py)),
and `get_net_deposits` does the same
([`:1207-1215`](../infrastructure/repositories/portfolio_repository.py)).
The overview endpoint reads cash through that function
([`application/services/portfolio_service.py:1116-1121`](../application/services/portfolio_service.py)).
The daily snapshot job reads it too, **only** on the legacy branch
([`application/jobs/portfolio_snapshot_job.py:694-728`](../application/jobs/portfolio_snapshot_job.py)),
because the replay branch derives cash from `state.cash_by_currency` /
`state.cash_balance` inside `build_snapshot_from_replay`
([`shared/replay_engine.py:822-827`](../shared/replay_engine.py),
[`:858`](../shared/replay_engine.py)).

`ENABLE_EVENT_REPLAY_SNAPSHOTS` defaults to `False`
([`config.py:544-548`](../config.py)), so today the default path is the legacy
one: **cash comes from a table that new imports no longer write.** For CSV this
is a pre-existing gap. SnapTrade must not inherit it — §9.

### 2.6 `portfolio_accounts` has no uniqueness guarantee

`get_or_create_account` documents and relies on a unique constraint on
`(user_id, brokerage_id, account_external_id)`
([`infrastructure/repositories/portfolio_repository.py:177-226`](../infrastructure/repositories/portfolio_repository.py)),
but the DDL has no such constraint
([`scripts/restore_all_constraints.sql:145-160`](../scripts/restore_all_constraints.sql)).
Two concurrent first-syncs can create duplicate accounts. SnapTrade sync is
scheduled *and* webhook-driven, so concurrent first-sync is the normal case, not
an edge case. The constraint must be added before this ships (§17).

### 2.7 Existing import endpoints and their limits

`POST /portfolio/import` is rate-limited to 5/min and `GET
/portfolio/import/{batch}/status` to 30/min
([`api/portfolio.py:732-738`](../api/portfolio.py),
[`:793-795`](../api/portfolio.py)). Auth resolves `user["sub"]` to a DB integer
user id. Import history rows live in `portfolio_import_history`
([`scripts/restore_all_constraints.sql:308-333`](../scripts/restore_all_constraints.sql)),
whose status vocabulary is `pending|processing|completed|failed`.

`portfolio_cash_activity` exists but is referenced only by backup/introspection
scripts — it is dead schema, not a cash store.

---

## 3. Proposed architecture

```
┌──────────────┐
│  Web (React) │
│  Connect UI  │
└──────┬───────┘
       │  1. POST /portfolio/snaptrade/connect
       ▼
┌─────────────────────────────┐
│ FastAPI (api/snaptrade.py)  │──── 2. SnapTrade login ──► portal URL (5 min TTL)
│  auth → db user id          │                             │
└──────┬──────────────────────┘                             ▼
       │                                            ┌────────────────┐
       │  3. user completes brokerage OAuth          │ SnapTrade      │
       │◄────────────────────────────────────────────│ Connection     │
       │                                             │ Portal         │
       ▼                                             └───────┬────────┘
┌─────────────────────────────┐                             │
│ POST /webhooks/snaptrade    │◄──── 4. signed webhook ─────┘
│ verify HMAC + replay window │
│ enqueue sync job (dedupe)   │
└──────┬──────────────────────┘
       │
       ▼
┌──────────────────────────────────────────────────────────────┐
│ SyncJob (async, per broker account)                          │
│                                                              │
│  activities ──► adapter ──► ParsedTransaction                │
│       │              (reuses fingerprint + occurrence)       │
│       ├─► dedupe via EventStore.get_existing_idempotency_keys│
│       ├─► company resolution (existing helper)               │
│       └─► EventStore.append_events_batch   ← same as CSV     │
│                                                              │
│  positions ──► portfolio_broker_positions (as-of snapshot)    │
│  balances  ──► portfolio_broker_cash     (per currency)       │
│       │                                                      │
│       └─► build_holdings_rows(): broker qty/cost             │
│            + replay realized_gain_loss ──► atomic swap        │
│                                                              │
│  snapshot job / overview / performance: unchanged read path   │
└──────────────────────────────────────────────────────────────┘
```

The same sync job is also enqueued at connect with a 60-second delay (§5) and
by the recurring poll (§13); all three paths share one `dedupe_key`.

The design principle: **one new adapter, one new authority merge, no new read
model.** `portfolio_holdings` stays the single holdings table so that the ~40
read sites that query it keep working unchanged.

---

## 4. Authentication models (phased)

SnapTrade has two key models and they are not variants of one thing — they
change what the backend must store.

| | Personal key | Commercial key |
|---|---|---|
| Registration | Not required; no `registerUser` call | `POST /snapTrade/registerUser` per end user |
| Per-user secret | None — the key *is* the user | `userId` + `userSecret` per user |
| Tenant model | One user (the key owner) | Many users |
| Sandbox | Available on non-production personal keys | Available on test keys (5 users) |
| Production go-live | Immediate | Requires KYC / production approval |

### Phase 1 — Personal key (default, single user)

- Config: `SNAPTRADE_MODE=personal`, `SNAPTRADE_CLIENT_ID`,
  `SNAPTRADE_CONSUMER_KEY` from environment only.
- `registerUser` is skipped and `userId`/`userSecret` are omitted from calls.
- **Nothing per-user is persisted** beyond `portfolio_brokerage_connections`
  pointing at the configured key owner. There is no secret to encrypt, so
  Phase 1 ships with no new secret-at-rest surface.
- Access control: every SnapTrade endpoint requires the authenticated user, and
  the handler asserts the resolved DB user id equals
  `SNAPTRADE_PERSONAL_OWNER_USER_ID`. Without that assertion a personal-key
  deployment is a cross-tenant data leak the moment a second account signs up.

### Phase 2 — Commercial key (multi-user, flagged)

- Config: `SNAPTRADE_MODE=commercial`, plus
  `SNAPTRADE_CREDENTIAL_ENCRYPTION_KEY` (Fernet key, environment only).
- `registerUser` on first connect; store `user_secret` encrypted in
  `portfolio_brokerage_connections.user_secret_ciphertext`. Never log it — it is
  already masked by the existing whole-token `secret` rule; the gaps are
  `consumer_key` and `client_id` (§18).
- `SNAPTRADE_MODE` defaults `"personal"`; commercial is opt-in. Phase 1 code
  must run with the mode unset/`personal` and no commercial columns populated.

`cryptography` is already a transitive dependency at `50.0.2`
(`requirements.txt`), so Fernet needs no new package — but its presence must be
asserted at startup when `SNAPTRADE_MODE=commercial`, and the service must
refuse to start rather than silently storing plaintext.

### Dependency decision (Q-1, resolved as R-10)

**Decision: no SnapTrade SDK. A hand-written `httpx` client against the REST
API.** The seam is unchanged — one module, one `SnapTradeClient` interface with
`list_accounts`, `list_transactions`, `list_positions`, `list_balances`,
`create_portal_url` — but the implementation is `httpx.AsyncClient`, which the
backend already pins at `httpx[http2]==0.28.1` (`backend/requirements.txt`).

The decision is not a preference. Four facts settle it, each with executable
evidence in the POC (§19.1):

| Fact | Evidence |
|---|---|
| `snaptrade-python-sdk==13.4.13` requires `aiohttp<4,>=3.10.11` at runtime | SDK wheel `METADATA`, `Requires-Dist` |
| `aiohttp` is **not** in `backend/requirements.txt`, while every other SDK requirement (`certifi`, `cryptography`, `frozendict`, `python-dateutil`, `typing_extensions`, `urllib3`) already is | POC parses the real `requirements.txt` and asserts both directions |
| The SDK cannot be imported in this environment without adding `aiohttp` — `import snaptrade_client.request_after_hook` raises `ModuleNotFoundError: No module named 'aiohttp'` at `snaptrade_client/api_client.py:26` | executed in this pass |
| The request signature is reproducible from the vendor's own implementation to the byte | five golden vectors, POC section 8 |

The signer is the only genuinely non-obvious part of the wire protocol, and it is
now pinned rather than reimplemented from prose. The vendor function
`snaptrade_client.request_after_hook.compute_request_signature` signs
`base64(HMAC-SHA256(consumer_key, canonical_json({content, path, query})))`,
where an absent or empty body is `null` (not `{}`). The POC's `sign_request`
reproduces five vectors computed by executing the vendor's function source
itself, including a `POST /snapTrade/login` body — so a hand-rolled client is
verified against the vendor, not against my reading of the docs.

What the SDK would have bought is `TypedDict` models. Those are not runtime
validation — they are type hints, unenforced at the boundary — and they are
generated from the same OpenAPI document the design already transcribes (§7.1).
The cost is a new unpinned HTTP stack in a 200-package lockfile, weekly release
churn (13.x ships roughly weekly), and a vendor bug that becomes our outage.

Consequence for the adapter: every response field is validated at the boundary
explicitly (`float(str)`, `Decimal`, `datetime.fromisoformat`), because nothing
else will. `snaptrade-python-sdk` must **not** be added to `requirements.txt`;
§19.2 adds a regression check that it stays absent.

#### Wire authentication the direct client must reproduce

Verified from the SDK's `configuration.py:443-512` auth settings and
`request_after_hook.py`:

| Element | Personal | Commercial |
|---|---|---|
| Query param | `clientId` | `clientId`, `userId`, `userSecret` |
| Query param | `timestamp` (Unix seconds) | `timestamp` |
| Header | `Signature` | `Signature` |
| HMAC key | consumer key | consumer key |

Two consequences decide the client implementation:

- **The signature covers the query string**, so `clientId`, `timestamp`,
  `userId`, `userSecret` and the pagination params must all be present in the URL
  *before* signing, and the exact same string must be sent. Building the request
  as "sign path, then append auth" produces a signature the server rejects on
  every call. The POC's golden vectors include both the commercial
  (`userId`/`userSecret`) and the personal (`clientId`/`timestamp`) query shapes.
- **The signed path is the resource path**, because the base host
  `https://api.snaptrade.com` carries no path prefix (`configuration.py:131`).
  A client that signs `/<something>` after a path rewrite signs the wrong string.
  This is a real trap: the vendor's *manual signature* page shows
  `/api/v1/symbols` and its Python helper prepends `/api/v1`, but that prefix is
  the **legacy** endpoint form — the reference marks it deprecated and the
  canonical routes are root-relative (`/accounts/{accountId}/transactions`), which
  is what the SDK signs (`request_after_hook.py:49`). The POC asserts both that
  the default host contributes no prefix and that adding `/api/v1` changes the
  signature.

The timestamp tolerance is not documented in the SDK, so it is a §19.3 item, not
an assumption baked into a retry policy: the client stamps a fresh `timestamp`
per attempt.

---

## 5. Connection lifecycle

```
Not connected ──connect──► Portal offered ──user completes──► Connected
      ▲                          │                               │
      │                          │ expires (5 min)               │ initial sync
      └────── disconnect ────────┴── connection error ────────────┘
                                                                  │
                                                          Sync active ──► Degraded
                                                          (webhook + poll)  (broker disabled)
```

1. **`POST /portfolio/snaptrade/connect`** (authenticated, `3/minute`)
   - Phase 1: assert personal-owner user. Phase 2: `registerUser` if no
     `snaptrade_user_id` exists, persist encrypted secret.
   - Call `POST /snapTrade/login` with `customRedirect` (and
     `immediateRedirect=false`). The endpoint takes **no `redirectURI` body
     parameter** (SDK 13.4.13 `login.py`: body is `broker`, `customRedirect`,
     `immediateRedirect`, `reconnect`, `connectionType`, `showCloseButton`,
     `darkMode`, `locale`, `connectionPortalVersion`). The signed, short-lived
     `state` (user id + nonce) travels **inside** `customRedirect` as a query
     parameter, because the portal does not echo an opaque state back (§5.1).
   - Return `{redirectURI, expiresAt}` from the response's `redirectURI` +
     `sessionId`. The URL expires in 5 minutes; the UI must offer a regenerate
     action rather than a dead button.
2. **Portal** — the user authenticates with their brokerage inside SnapTrade's
   hosted UI. This application never sees brokerage credentials; that is the
   entire security benefit of the integration and must be stated in the UI.
3. **Callback** — the portal redirects to `customRedirect` with
   `?status=SUCCESS&connection_id=…` or `?status=ERROR&status_code=…&error_code=…`
   or `?status=ABANDONED` (§5.1). The backend verifies the signed `state` that it
   put in the redirect URL and *then* calls `GET /accounts/all`; it does not trust
   anything else in the redirect, and `connection_id` is used only as a log
   correlation id until the API read confirms it.
4. **Account mapping** — filter first, then map (§5.2). For each supported
   account, resolve a stable identity (§5.3), assert no cross-path duplicate, and
   upsert `portfolio_broker_accounts` plus a `portfolio_accounts` row via the
   existing `get_or_create_account` with `brokerage_code = 'snaptrade'`.
5. **Initial sync** — enqueue an `initial` sync for each account with
   `not_before = now + 60 s`. The `ACCOUNT_TRANSACTIONS_INITIAL_UPDATE` webhook
   (1-60 s after connect) is the fast trigger; the delayed job is the
   deterministic backstop if the webhook is lost. Both go through the same
   `dedupe_key` (§13), so the second one is coalesced rather than run twice.
   Waiting 60 s avoids a guaranteed-failed poll against history that is not
   ready yet, without depending on webhook delivery.
6. **Disconnect** — mark the connection `revoked`, stop scheduling, and leave
   historical events intact. Deleting events on disconnect would rewrite the
   user's performance history; deletion is a separate, explicit user action.

### 5.1 The portal redirect echoes no state, so `state` must ride in the URL

The portal appends a fixed status query string and nothing else. There is no
documented opaque `state` echo, so a callback handler cannot rely on one. The
design therefore sends its own signed state in `customRedirect`'s query string:

```
customRedirect = https://app.example.com/portfolio?st=<signed user_id|nonce|exp>
```

Verified constraints:

- `customRedirect` is honoured for top-level navigation but **ignored inside an
  iframe**. The frontend must open the portal in a top-level redirect or a new
  tab, never an iframe — otherwise the callback never fires and the connection is
  orphaned until the next poll finds it.
- `immediateRedirect=true` skips the success screen. Left `false` so the user
  sees confirmation before returning.
- The callback's `status=ERROR`/`ABANDONED` paths are handled explicitly: no
  account rows are created and the modal shows the vendor `status_code`.
- Because `customRedirect` already carries a query string, the portal's status
  parameter cannot be assumed to be first or only. The handler parses `st` and
  `status` independently by name, verifies `st` before acting on either, and
  never rebuilds the query string from a presumed order.

### 5.2 Account filtering: only investment accounts become portfolio accounts

`Account.account_category` is a closed vocabulary —
`INVESTMENT | DEPOSIT | LOC | ANNUITY | MORTGAGE` (SDK `type/account.py`). A
`DEPOSIT` or `MORTGAGE` account has no positions and would render as a
permanently empty portfolio, so it is skipped with a recorded reason.

`status` is `open | closed | archived | unavailable`. `closed`/`archived` are
skipped; `unavailable` is **kept**, because the vendor documents it as a
temporary condition and dropping it would silently lose a real account that later
recovers. A `null` category is kept with a warning — dropping every account from
a brokerage that does not report the field is worse than showing one empty
account.

`is_paper` accounts are skipped because simulated and real positions must never
share one analysis, and no downstream code can detect the mix. The rule has one
explicit exception for vendor sandbox testing: in a non-production environment,
`SNAPTRADE_ALLOW_PAPER_ACCOUNTS=true` permits them (default `false`, R-16).
Production ignores the flag — a paper account is never ingested there.

### 5.3 Account identity: `institution_account_id` first, never the SnapTrade id alone

`Account.id` is regenerated when a connection is deleted and re-added, so it
cannot recognise the same brokerage account twice. The vendor documents
`institution_account_id` as "a stable and unique account identifier provided by
the institution" that "can be used to check if a user has connected the same
brokerage account across multiple connections". Identity resolution is therefore:

| Rank | Signal | Condition |
|---|---|---|
| 1 | `institution_account_id` | present and non-empty |
| 2 | normalised `number` | present and **not masked** |
| 3 | `Account.id` | always available; recognises nothing across reconnects |

A masked `number` (`****4321`, `XXX-1234`) is not a signal: it shares a tail with
every other account at that brokerage, so using it manufactures false matches.
The POC asserts all three ranks and the masked-number rejection.

#### Durable identity and reconnect (R-17)

Ranking alone is not enough: the *stored* identity must be the stable one, or a
re-link recognises nothing. Three places previously used the transient
`Account.id` and are now keyed on the ranked identity:

| Store | Key |
|---|---|
| `portfolio_accounts.account_external_id` | `snaptrade:<identity_source>:<identity_value>` |
| `portfolio_broker_accounts` lookup | `(user_id, identity_source, identity_value)` |
| event fingerprint `account_external_id` slot | the same durable key, read from the **persisted** mapping row |

The model is **accounts are durable, connections are replaceable**:

1. Resolve the account identity (§5.3) and derive the durable key.
2. Look for the user's existing `portfolio_broker_accounts` row with that
   `(identity_source, identity_value)` **before** looking at
   `(connection_id, snaptrade_account_id)`.
3. If it exists, **rebind it in place** — update `connection_id` and
   `snaptrade_account_id`, keep `broker_account_id`, `activities_cursor`,
   `position_authority` and all history. A second row for one account would
   violate `uq_broker_account_portfolio` anyway.
4. Reuse its `portfolio_accounts` row and normalise `account_external_id` to the
   durable key. `is_active` is untouched, so the dashboard neither double-counts
   nor loses the account.
5. If the previous connection has no remaining broker accounts, mark it
   `superseded` (a new status value, migration 025). A `revoked` connection is
   never rewritten — revocation is the stronger fact.

`Account.id` remains rank 3 for accounts whose institution supplies nothing
stable; for those a reconnect legitimately cannot be distinguished from a new
account, and the row is created as before.

Two live authorizations can expose the same institution account (a re-link that
did not revoke first). Mapping groups upstream rows by durable key and picks
one: an explicit callback authorization wins, an unscoped background run keeps
the already-bound authorization, and with nothing bound the lowest
`(connection_id, account_id)` wins. This is what stops a stale authorization
from flipping the link back and forth. `superseded` connections are skipped by
webhook dispatch, manual sync and status refresh, so their events cannot compete
with the authoritative link.

### 5.4 A brokerage already imported through CSV (Q-9, resolved as R-12)

**Decision: always create a new `portfolio_accounts` row for the SnapTrade
account, and raise a `duplicate_account` warning when a *CSV-imported* account
looks like the same brokerage. Never merge the two event streams.**

This rule is **cross-source only**. A SnapTrade account that reappears through a
new SnapTrade connection is the *same* account and is rebound, not duplicated
(§5.3, R-17). The duplicated-account defect this section prevents is the CSV ↔
SnapTrade one, where the two identity schemes are genuinely different.

The alternative — reuse the CSV account row and point both importers at it —
looks tidier on the dashboard and is wrong. CSV identity and SnapTrade identity
are different schemes (`csv_<brokerage>_<hash>` vs `snaptrade_<hash>`), so the
same trade imported by both paths writes two events with two keys and no
deduplication can reconcile them. The account would permanently double-count.

So detection is advisory:

1. Resolve the SnapTrade account identity (§5.3).
2. Compare it, for the same user, against `portfolio_accounts.account_external_id`
   for CSV-imported accounts and against other `portfolio_broker_accounts`
   identities. Comparison normalises both sides (strip non-alphanumerics, upper)
   and checks **every** signal the SnapTrade account carries, not only the
   strongest: a CSV import commonly stored the account number while SnapTrade
   exposes the institution id.
3. On a hit, still create the new row, and attach a `duplicate_account` warning
   naming the existing account id and the matched signal. The UI offers "retire
   the CSV account", which is the user's decision, not an automatic delete.

Masked numbers never produce a match. The POC asserts the positive cases
(number-equals-external-id, institution-id-equals-external-id) and the negative
cases (masked number, unrelated account).

### 5.5 Connection health

A connection that SnapTrade reports as disabled returns its **last cached**
state from the API. The design must not treat that cached payload as fresh —
`sync_status` drives a `Degraded` badge and the sync run records
`stale_upstream=true` (§14).

---

## 6. Data model

All new tables are additive. No existing column is altered except the
uniqueness constraint in §17.

### 6.1 `portfolio_brokerage_connections`

One row per linked brokerage authorization.

```sql
CREATE TABLE IF NOT EXISTS public.portfolio_brokerage_connections (
  connection_id             serial PRIMARY KEY,
  user_id                   integer NOT NULL REFERENCES public.users(user_id) ON DELETE CASCADE,
  provider                  text NOT NULL DEFAULT 'snaptrade'
                            CHECK (provider IN ('snaptrade')),
  snaptrade_user_id         text NOT NULL,
  user_secret_ciphertext    text,            -- Phase 2 only, Fernet
  snaptrade_authorization_id text,           -- brokerage authorization
  institution_name          text,
  status                    text NOT NULL DEFAULT 'active'
                            CHECK (status IN ('active','degraded','revoked','error')),
  last_webhook_at           timestamptz,
  created_at                timestamptz NOT NULL DEFAULT now(),
  updated_at                timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_connection_authorization UNIQUE (user_id, snaptrade_authorization_id)
);
```

### 6.2 `portfolio_broker_accounts`

Maps one SnapTrade account to one `portfolio_accounts` row and owns the
**authority flag** that §8 depends on.

```sql
CREATE TABLE IF NOT EXISTS public.portfolio_broker_accounts (
  broker_account_id     serial PRIMARY KEY,
  connection_id         integer NOT NULL REFERENCES public.portfolio_brokerage_connections(connection_id) ON DELETE CASCADE,
  account_id            integer NOT NULL REFERENCES public.portfolio_accounts(account_id) ON DELETE CASCADE,
  snaptrade_account_id  text NOT NULL,
  institution_account_id text,
  display_name          text,
  masked_number         text,
  account_category      text,                -- INVESTMENT|DEPOSIT|LOC|ANNUITY|MORTGAGE
  account_status        text,                -- open|closed|archived|unavailable
  identity_source       text NOT NULL DEFAULT 'snaptrade_account_id'
                        CHECK (identity_source IN ('institution_account_id','number','snaptrade_account_id')),
  identity_value        text NOT NULL,       -- normalised, never a masked value
  is_paper              boolean NOT NULL DEFAULT false,
  sync_status           jsonb,               -- raw upstream object, for diagnostics
  position_authority    boolean NOT NULL DEFAULT true,
  activities_cursor     date,                -- last complete window end
  positions_synced_at   timestamptz,
  balances_synced_at    timestamptz,
  created_at            timestamptz NOT NULL DEFAULT now(),
  updated_at            timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT uq_broker_account UNIQUE (connection_id, snaptrade_account_id),
  CONSTRAINT uq_broker_account_portfolio UNIQUE (account_id)
);
CREATE INDEX IF NOT EXISTS idx_broker_accounts_account ON public.portfolio_broker_accounts(account_id);
CREATE INDEX IF NOT EXISTS idx_broker_accounts_identity
  ON public.portfolio_broker_accounts(identity_source, identity_value);
```

`position_authority = true` means "this account's quantity and cost come from
the broker, not from replay". It is the single switch the projection handler
consults; setting it false reverts the account to pure replay behaviour without
deleting anything.

`identity_source`/`identity_value` record **which** signal identified the account
(§5.3), not just the raw fields. That matters because the resolution is ranked —
a later reconnect may supply an institution id where the first connect only had a
number, and the connect flow must be able to tell "same account, stronger
evidence" from "different account". `identity_value` is normalised the same way
both times (§5.3), so the comparison is stable.

There is deliberately **no global unique constraint** on
`(identity_source, identity_value)`: two different users may legitimately connect
the same joint account. Resolution is per user, across that user's connections;
a reconnect rebinds the existing row (§5.3, R-17), while a CSV-imported account
for the same brokerage only produces an advisory `duplicate_account` warning
(§5.4). The unique constraint that *does* exist, `uq_broker_account_portfolio
UNIQUE (account_id)`, is what makes a rebind a move rather than a second link.

### 6.3 `portfolio_broker_positions`

The as-of snapshot of broker positions, kept as the audit trail and the source
for reconciliation. Never read by the dashboard.

```sql
CREATE TABLE IF NOT EXISTS public.portfolio_broker_positions (
  id                    bigserial PRIMARY KEY,
  broker_account_id     integer NOT NULL REFERENCES public.portfolio_broker_accounts(broker_account_id) ON DELETE CASCADE,
  sync_run_id           bigint REFERENCES public.portfolio_sync_runs(sync_run_id) ON DELETE CASCADE,
  as_of                 timestamptz NOT NULL,
  symbol                text,
  instrument_kind       text,
  units                 numeric(20,6),
  price                 numeric(20,6),
  cost_basis            numeric(20,6),
  average_purchase_price numeric(20,6),
  currency              text,
  opening_date          date,
  cash_equivalent       boolean NOT NULL DEFAULT false,
  skip_reason           text,                -- why this row is not a holding
  raw_position          jsonb NOT NULL,
  created_at            timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_broker_positions_batch
  ON public.portfolio_broker_positions(sync_run_id, symbol);
CREATE INDEX IF NOT EXISTS idx_broker_positions_lookup
  ON public.portfolio_broker_positions(broker_account_id, as_of DESC);
```

Only rows from a batch whose `sync_run_id` belongs to a `portfolio_sync_runs`
row with status `completed` or `partial` are "current". A run that dies
mid-write leaves a stale batch that must never be projected; `as_of` alone is
not enough to tell a complete batch from a half-written one. The unique index
turns a retried write of the same batch into an update rather than a duplicate
row, so a retry cannot double-count a position. Positions with no resolvable
symbol are rejected before insert (§8.5), so the index has no NULL-symbol gap.
Older completed batches are retained so a holdings discrepancy can be explained
after the fact.

### 6.4 `portfolio_broker_cash`

Mirrors the `balances` endpoint: one row per currency per sync, plus the
cash-equivalent position value folded in.

```sql
CREATE TABLE IF NOT EXISTS public.portfolio_broker_cash (
  id                bigserial PRIMARY KEY,
  broker_account_id integer NOT NULL REFERENCES public.portfolio_broker_accounts(broker_account_id) ON DELETE CASCADE,
  sync_run_id       bigint REFERENCES public.portfolio_sync_runs(sync_run_id) ON DELETE CASCADE,
  as_of             timestamptz NOT NULL,
  currency          text NOT NULL,
  cash              numeric(20,2) NOT NULL DEFAULT 0,
  buying_power      numeric(20,2),
  source            text NOT NULL DEFAULT 'balances'
                    CHECK (source IN ('balances','cash_equivalent_position')),
  created_at        timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_broker_cash_batch
  ON public.portfolio_broker_cash(sync_run_id, currency, source);
```

The same completed-batch rule as §6.3 applies: cash is read from the newest
`sync_run_id` whose run is `completed` or `partial`, not from the newest
timestamp. Both endpoint sources
(`balances` and `cash_equivalent_position`) must be written in one transaction
before the run is marked `completed` or `partial`, otherwise a reader can see CAD
cash without the USD leg.

### 6.5 `portfolio_sync_runs`

The sync analogue of `portfolio_import_history`. Kept separate rather than
reusing that table because its columns are CSV-shaped (`csv_hash`,
`csv_filename`, `csv_size_bytes`) and its status vocabulary has no `partial`
state, which a multi-endpoint sync needs.

```sql
CREATE TABLE IF NOT EXISTS public.portfolio_sync_runs (
  sync_run_id     bigserial PRIMARY KEY,
  broker_account_id integer NOT NULL REFERENCES public.portfolio_broker_accounts(broker_account_id) ON DELETE CASCADE,
  trigger         text NOT NULL
                  CHECK (trigger IN ('initial','webhook','scheduled','manual')),
  status          text NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','running','completed','partial','failed')),
  window_start    date,
  window_end      date,
  activities_page_offset integer NOT NULL DEFAULT 0,
  activities_fetched integer NOT NULL DEFAULT 0,
  events_appended    integer NOT NULL DEFAULT 0,
  positions_fetched  integer NOT NULL DEFAULT 0,
  holdings_written   integer NOT NULL DEFAULT 0,
  unsupported_types  jsonb NOT NULL DEFAULT '[]'::jsonb,
  warnings           jsonb NOT NULL DEFAULT '[]'::jsonb,
  stale_upstream     boolean NOT NULL DEFAULT false,
  error_message   text,
  started_at      timestamptz NOT NULL DEFAULT now(),
  completed_at    timestamptz
);
CREATE INDEX IF NOT EXISTS idx_sync_runs_account
  ON public.portfolio_sync_runs(broker_account_id, started_at DESC);
```

`partial` is a first-class outcome: activities may succeed while balances fail.
The UI must show that honestly rather than a green tick.

### 6.6 `portfolio_webhook_deliveries`

Replay protection that does not depend on the clock alone.

```sql
CREATE TABLE IF NOT EXISTS public.portfolio_webhook_deliveries (
  webhook_id    text PRIMARY KEY,
  provider      text NOT NULL DEFAULT 'snaptrade',
  event_type    text NOT NULL,
  account_id    text,
  event_ts      timestamptz NOT NULL,
  received_at   timestamptz NOT NULL DEFAULT now(),
  payload_hash  text NOT NULL
);
```

A repeated `webhookId` is accepted at the HTTP layer (200, so SnapTrade stops
retrying) and performs no work. The claim is made **with an atomic
`INSERT ... ON CONFLICT (webhook_id) DO NOTHING` before any job is enqueued**;
a `SELECT`-then-`INSERT` would let two concurrent deliveries of the same
webhook both pass the check and enqueue two syncs. If the primary key conflicts,
return 200 immediately even when the new payload differs — `payload_hash` is
kept for forensics, not for a second decision path.

---

## 7. Sync pipeline: activities → events

> **Terminology.** SnapTrade calls the rows "activities" everywhere except the
> endpoint name, which is `transactions`. This document says "activity" for one
> row and "transactions endpoint" for the call, matching the vendor.

### 7.1 Contract

```
GET /accounts/{accountId}/transactions
    ?startDate=YYYY-MM-DD&endDate=YYYY-MM-DD   # BOTH OPTIONAL
    &offset=<int32 >= 0>&limit=<1..1000>       # BOTH OPTIONAL
```

Verified against the generated SDK for `13.4.13`
(`snaptrade_client/paths/accounts_account_id_transactions/get.py` and
`snaptrade_client/paths/__init__.py:ACCOUNTS_ACCOUNT_ID_TRANSACTIONS`):

- `RequestRequiredQueryParams` is **empty**. `startDate`, `endDate`, `type`,
  `offset`, `limit` are all `typing.Optional[...] = None`. Omitting `startDate`
  is therefore a legal, documented request — not a trick. This is what makes the
  first sync possible without inventing a floor (§7.2).
- `limit` is `inclusive_minimum = 1`, `inclusive_maximum = 1000`, default 1000.
  Asking for more than 1000 is a validation error, not a clamp.
- `offset` is `int32`, minimum 0 — so it caps at 2 147 483 647, far beyond any
  real history.
- Response body is `AccountTransactionsResponse`:
  `{ data: List[Activity], pagination: { offset, limit, total } }`.
  `pagination.total` is the number to terminate on (§13).
- `GET /accounts/{accountId}/activities` (the older endpoint) is **deprecated**
  in this SDK version. The generated client carries the replacement note and the
  legacy `/api/v1` host path carries `Deprecation: @1781222400` (2026-06-12, in
  the past). The design does not call it: its rows are
  `AccountUniversalActivity` with different field names, and it has no
  `pagination.total`.

#### `Activity` field contract (SDK `type/activity.py`)

Everything the mapper touches, and its exact type. This table is the boundary
the adapter validates; nothing else in the SDK enforces it.

| Field | Type | Notes |
|---|---|---|
| `transaction_id` | `str \| None` | vendor: "when available". **Never** used as identity (§11) |
| `type` | `str` | open string, **not** a closed enum — unknown values must be handled (§7.4) |
| `date` | `datetime` | the only date field. UTC. There is **no** `trade_date` or `settlement_date` |
| `description` | `str` | free text; may be restyled without an economic change |
| `instrument` | `Instrument \| None` | a tagged union keyed by `kind` (below) |
| `priced_in` | `Cash \| Crypto \| None` | currency the cash fields are denominated in |
| `amount` | `str` | **string** decimal. Cash value; may be `"0.00"` |
| `price` | `str \| None` | **string** decimal, per unit |
| `units` | `str` | **required string**. Cannot be absent |
| `fee` | `str` | **string** decimal, not optional |
| `fx_rate` | `str \| None` | recorded in `raw_position`/`raw_data`; not applied |

There is **no** top-level `currency` and **no** `external_reference_id`. The
currency comes from `priced_in` (§7.3). Numbers being strings is not a quirk to
paper over: `Decimal(value)` is the only safe parse, and `float()` first would
reintroduce binary rounding before the fingerprint is computed.

#### `Instrument` union (tagged by `kind`)

| `kind` | Symbol form | Other fields |
|---|---|---|
| `stock`, `etf`, `mutualfund`, `cef`, `adr`, `preferred_stock` | formatted trading symbol (`VAB.TO`, `HBND.U.TO`, `FTN.PR.A.TO`) | `id`, `raw_symbol` (no suffix), `description?`, `currency`, `exchange` (a **MIC string** e.g. `XTSE`), `figi_instrument?` |
| `option` | OCC symbol | `id`, `description` only — no currency, no exchange |
| `crypto` | trading pair | `id`, `raw_symbol`, `exchange?` |
| `future`, `future_option`, `cfd`, `tokenized_asset`, `other` | vendor-specific | not representable in `portfolio_holdings` |
| `cash` | none | `code` (ISO-4217) only |

`exchange` is a **string MIC code**, not the nested `{code, suffix}` object the
deprecated `UniversalSymbol` used. The stored symbol therefore cannot be derived
from it (§10.2).

### 7.2 Windowing

```
first run:        startDate omitted, endDate omitted      -> full history
                      gated on sync_status.transactions.initial_sync_completed
                      floor = sync_status.transactions.first_transaction_date
incremental run:  window_end   = today
                  window_start = activities_cursor - OVERLAP
                  OVERLAP      = 7 days (SNAPTRADE_SYNC_OVERLAP_DAYS)
```

**Why the first run has no window (Q-8, resolved as R-11).** The two candidate
options were "account opening date" and "a 24-month window". Both are guesses:

- an account opening date is not always available — `Account.opening_date` and
  `funding_date` are documented as present only for some brokerages — and when
  absent the guess silently truncates history;
- 24 months is arbitrary. It discards legitimate older trades and has no
  relationship to what the vendor will actually return.

Neither is needed. `startDate` is optional, so the first run asks for the whole
history and lets the vendor bound it. The *real* floor is then readable from
`sync_status.transactions.first_transaction_date`, and `pagination.total` bounds
the loop. `plan_backfill` in the POC encodes exactly this and is asserted for:
wait when the initial sync has not completed, omit both dates, terminate on
`total`, return `partial` at the page cap, and resume at the exact offset.

The initial-sync trigger is the `ACCOUNT_TRANSACTIONS_INITIAL_UPDATE` webhook with
the delayed connect-time job as the deterministic backstop; both coalesce on one
`dedupe_key` (§5). Until `initial_sync_completed` is true there is nothing to
read, so the run records `initial_sync_incomplete` and reschedules rather than
polling a history that does not exist yet.

The overlap exists because brokerages post late: a trade dated Friday can appear
Monday. Because the event key is content-derived (§11), re-reading 7 days costs
nothing — the duplicate lookup returns every key and the batch appends zero rows.
After a window completes without error, `activities_cursor = window_end`.

**Resume is bound to the query, not just the offset.** An offset is meaningless
without the parameters that produced the result set it indexes into. When the
previous run for the account ended `partial` with `pagination_incomplete`, the
next activities fetch reuses that run's `window_start`/`window_end` (both `NULL`
for a first sync) and starts at its `activities_page_offset`. `activities_cursor`
advances only when the loop terminates on `pagination.total`. Computing a fresh
`window_start` while resuming an old offset would silently skip rows.

### 7.3 Mapping table

The POC encodes this table and asserts every mapping lands in a set the replay
engine consumes ([`scripts/poc/snaptrade_mapping_poc.py`](../scripts/poc/snaptrade_mapping_poc.py)).

| SnapTrade `type` | internal `activity_type` | `sub_type` | direction | cash | quantity sign |
|---|---|---|---|---|---|
| `BUY` | `Trade` | `BUY` | `LONG` | − | + |
| `SELL` | `Trade` | `SELL` | `LONG` | + | **−** |
| `DIVIDEND` | `Dividend` | `DIV` | — | + | — |
| `SUBSTITUTE_DIVIDEND` | `Dividend` | `DIST` | — | + | — |
| `CAPITAL_GAINS_LONG` / `CAPITAL_GAINS_SHORT` | `Dividend` | `DIST` | — | + | — |
| `INTEREST` | `Interest` | `INTEREST` | — | + | — |
| `FEE` | `Fee` | `FEE` | — | − | — |
| `TAX` | `WithholdingTax` | `TAX` | — | − | — |
| `CONTRIBUTION` | `MoneyMovement` | `CONTRIBUTION` | — | + | — |
| `WITHDRAWAL` | `MoneyMovement` | `WITHDRAWAL` | — | − | — |
| `TRANSFER` | `InternalSecurityTransfer` | `TRANSFER` | — | carry value ¹ | as delivered |
| `EXTERNAL_ASSET_TRANSFER_IN` | `InternalSecurityTransfer` | `TRANSFER_IN` | — | carry value ¹ | + |
| `EXTERNAL_ASSET_TRANSFER_OUT` | `InternalSecurityTransfer` | `TRANSFER_OUT` | — | carry value ¹ | − |
| `REI` | **two rows**: `Dividend`/`REI` (+) **and** `Trade`/`BUY` (−) | | | | + |
| `STOCK_DIVIDEND` | `Trade` | `STOCK_DIVIDEND` | `LONG` | 0 | + |

¹ A transfer is **not** a cash activity (`InternalSecurityTransfer` is absent from
`CASH_ACTIVITY_TYPES`), so no cash moves. But replay derives the transferred
position's cost per share from `abs(net_cash_amount) / quantity`
([`shared/replay_engine.py:329-332`](../shared/replay_engine.py)). Writing `0`
there silently zeroes the cost basis of every transferred position, which then
shows as 100% unrealized gain. The adapter therefore carries `abs(units) × price`
(upstream `amount` when non-zero) into `net_cash_amount` for transfers.

Two reply facts drive the last column, and both are silent-corruption risks:

- **Quantity sign is the buy/sell decision.** Replay branches on
  `quantity > 0` vs `quantity < 0`
  ([`shared/replay_engine.py:322`](../shared/replay_engine.py) /
  [`:356`](../shared/replay_engine.py)), and `_classify_lot_action` rejects a
  `SELL` with positive quantity
  ([`shared/snapshot_builder.py:345-354`](../shared/snapshot_builder.py),
  asserted by [`tests/test_portfolio_snapshots.py:70-71`](../tests/test_portfolio_snapshots.py)).
  The POC now calls both real functions rather than only citing the test.
  A `SELL` mapped from positive upstream `units` would be replayed as a *buy*,
  doubling the position instead of halving it. The adapter signs quantity by
  activity type; it never trusts the sign upstream delivered.
- **Cash sign is normalised from `abs(amount)`** (§7.6), so the mapping is stable
  whichever sign convention a brokerage uses.

The POC runs the real `ReplayEngine` over the mapped events and asserts the
resulting quantity (13.5), cost basis (745.20 / 55.2 avg), realized gain (5.60),
cash (316.35) and net deposits (750.00). That is what makes the table a verified
mapping rather than a plausible one.

`type` is an **open string**, not a closed enum, so the mapper has three
outcomes for any value, and all three are asserted: mapped, unsupported-with-a-
reason (§7.4), and `unmapped activity type '<x>'` for a value the design has
never seen. The third is not a silent drop — the run records it and the UI shows
it, which is how a new vendor activity type becomes visible instead of becoming
a missing trade.

A missing `priced_in` is the fourth outcome: the activity is rejected as
`missing_currency` rather than defaulting to CAD. Guessing a currency
mis-states every cash total and the net-deposit figure, and no later stage can
detect the guess. The POC asserts the rejection.

Two rows for `REI` is required, not stylistic: one `transaction_imported` event
cannot both add cash and add shares. Folding it into one row either loses the
shares or invents cash. The POC asserts the pair is cash-neutral and that the
legs get distinct occurrences in a fixed order (cash before shares).

### 7.4 Deliberately unsupported types

| Type | Why | Where it goes |
|---|---|---|
| `SPLIT` | The existing splits reconciler already writes `split` events from the market-data `splits` table; a second writer would double-apply | Not mapped; recorded in `unsupported_types` with the reason |
| `ADJUSTMENT` | No replay semantics | `unsupported_types`; surfaced in the sync run |
| `OPTIONEXPIRATION` / `OPTIONASSIGNMENT` / `OPTIONEXERCISE` | `portfolio_holdings` keys on `company_id`; an option contract is not a company | `unsupported_types`; §23 |
| `BUY_TO_OPEN` / `BUY_TO_CLOSE` / `SELL_TO_OPEN` / `SELL_TO_CLOSE` | Option open/close types in the vendor's own `type` list; same contract reason | `unsupported_types`; §23 |
| `REI` on unsupported instrument | Same option/margin reason | `unsupported_types` |

Dropping a type silently is not acceptable; every unmapped type is recorded with
a reason on the sync run so the user sees "3 activity types could not be
imported" instead of an unexplained holdings mismatch.

### 7.5 Steps, mirroring the CSV path exactly

| Step | CSV (`_process_import_background`) | SnapTrade sync |
|---|---|---|
| A | Compute `event_keys` from row fingerprints | Compute keys from **upstream-content** fingerprints (§11.2) |
| B | `get_existing_idempotency_keys` | identical call |
| C | `get_or_create_account` per external id | identical call, `brokerage_code='snaptrade'` |
| D | `_ensure_companies_exist_with_tracking` | identical call |
| E | `append_events_batch` | identical call |
| F | `reconcile_transfers(new_events)` | same call plus `prior_events=` from the event log |
| G | `update_account_import_timestamp` | identical, plus broker-account timestamps |
| H | `update_import_progress` | `portfolio_sync_runs` counters — **implemented** as incremental, per-page progress ([§24.7](#247-live-sync-progress-surface)) |

Steps B–F are the *same functions*, not reimplementations. That is what keeps
the two ingestion paths from drifting. Step F is the one deliberate difference:
`reconcile_transfers` accepts `prior_events` specifically so a leg can pair
against an earlier import. A single CSV import is one window, so the existing
call passes only `new_events`; a SnapTrade sync is a rolling 7-day window and an
IST leg routinely arrives in a later window than its counterpart. The sync must
load prior `InternalSecurityTransfer` events for the account and pass them as
`prior_events`, otherwise every cross-window transfer is reported as unpaired
and the user sees a false value drop. The POC proves both halves with the real
function ([§19.1](#191-already-proven-this-design-pass)).

### 7.6 Sign convention

SnapTrade's `amount` sign convention is not assumed. The adapter applies an
explicit sign per activity type to `abs(amount)` (table above). That makes the
*mapped output* invariant to how a brokerage signs the payload: the POC asserts
the replay totals (cash 316.35, net deposits 750.00) rather than the delivered
signs. What it cannot prove is whether the *chosen* direction is right for every
type — an assumption that holds for `BUY`/`SELL` may not hold for `FEE` on a
particular brokerage. Sandbox confirmation is an open verification item
(§19.3).

---

## 8. Positions as source of truth

### 8.1 The problem, stated precisely

`_atomic_write_holdings` rebuilds rows from replay state and deletes everything
else ([`services/event_projection_handler.py:172-208`](../services/event_projection_handler.py)).
Any SnapTrade write to `portfolio_holdings` is therefore temporary.

Replay-derived quantity and broker quantity will also disagree, legitimately:

- a position transferred in creates shares with no matching `Trade` activity in
  the returned window;
- a split announced by the broker may not yet exist in the market-data table;
- cost basis is adjusted by the broker for return-of-capital in ways the event
  log may not capture.

So "positions are the source of truth" cannot mean "events are wrong". It means:

> **quantity, average cost and total cost come from the broker; realized gain/loss
> and the event history come from replay. The two are merged, not swapped.**

### 8.2 The merge

One function, `build_holdings_rows(account_id)`, becomes the only place holdings
rows are produced:

```
replay_state = ReplayEngine.replay_to_date(account_id, as_of=today)
broker_rows  = latest authoritative batch from portfolio_broker_positions
overrides    = _collect_exchange_overrides(account_id)   # unchanged

for each company_id in (replay_state.holdings ∪ broker_rows) − not_holdings:
    quantity              = broker.units                  if broker row else replay.quantity
    average_cost          = broker.unit_cost              if broker row else replay.average_cost
    total_cost            = quantity * average_cost       if broker row else replay.total_cost
    realized_gain_loss    = replay.realized_gain_loss     # ALWAYS replay
    currency              = broker.currency else account currency
    first_purchase_date   = broker.opening_date else replay.trade_date
    last_transaction_date = broker batch as_of date else today (UTC)
    exchange_override     = overrides.get(company_id)
```

`broker.units` and `broker.currency` are table columns; `broker.unit_cost` is
`resolve_unit_cost(position)` (§8.6), and `total_cost` is derived from it so the
two can never disagree. `broker.as_of` is already a column, which is what makes a
stale batch visible.

The broker is also the authority on **what is a holding**. A symbol the batch
marks `skip_reason` (crypto, option, short, zero units, cash-equivalent fund) is
removed from the union entirely, not just skipped as a broker row: a crypto
`BUY` still creates a replay holding, and without this exclusion the replay row
would leak an instrument §8.5 says `portfolio_holdings` cannot represent.

`realized_gain_loss` has no broker equivalent in the positions payload, so it
must stay replay-derived; taking it from the broker would silently zero it.

Two row fields are hardcoded today and must become inputs on the merge path:

- `_atomic_write_holdings` writes `"currency": "CAD"` for every holding
  ([`services/event_projection_handler.py:187`](../services/event_projection_handler.py)).
  A brokerage position genuinely denominated in USD (the POC's `HBND.U.TO`
  case) would be stored as CAD. The merge path takes `currency` from the broker
  row and otherwise from the account's `portfolio_accounts.currency` — the
  broker's own reporting currency — using `"CAD"` only when no account currency
  is stored. Hard-coding CAD would mis-label every USD holding that replay
  alone carries.
- `last_transaction_date` is written as *today* for every row
  ([`:190`](../services/event_projection_handler.py)). For a broker row that is
  wrong by construction: use the position batch's `as_of`, so a stale sync is
  visible instead of being re-stamped as fresh.

### 8.3 The authority guard

`_atomic_write_holdings` gains one early exit:

```python
if self._broker_positions_are_authoritative(account_id):
    rows = build_holdings_rows(account_id)     # merge, not pure replay
else:
    rows = self._rows_from_replay_state(state) # today's behaviour, unchanged
```

`_broker_positions_are_authoritative` reads
`portfolio_broker_accounts.position_authority` (cached per account per poll
cycle, one query per rebuild at most).

Behaviour for every non-SnapTrade account is byte-identical to today. That is a
testable claim and §19 makes it a regression test.

### 8.4 Ordering within one sync

Positions must be written **after** the events for the same run:

```
1. activities → events                 (so replay has the new trades)
2. positions + balances → snapshot tables
3. rebuild portfolio_holdings          (merge reads both)
4. projection handler sees new events  (guard sends it down the merge path)
```

If step 1 succeeds and step 3 fails, the sync run is `partial`; the next run
re-does steps 1-3 and appends zero events (idempotent), so recovery is just
another sync.

### 8.5 Positions that are not holdings

A broker position may legitimately not be a holding:

| Case | Treatment |
|---|---|
| `cash_equivalent = true` (money-market fund) | Not a holding. Its market value is added to cash with `source='cash_equivalent_position'` |
| `instrument.kind` not in `{stock, etf, mutualfund, cef, adr, preferred_stock}` | Skipped, `skip_reason='unsupported_instrument_kind:<kind>'` |
| `units < 0` | Skipped, `skip_reason='short_position'`, surfaced as a warning |
| `units = 0` | Skipped, `skip_reason='zero_units'` |
| no resolvable symbol | Skipped, `skip_reason='missing_symbol'` |
| company resolution fails | Skipped, `skip_reason='unresolved_company'`, recorded as a warning |

`portfolio_holdings` can represent the first six instrument kinds and nothing
else: a holding is keyed by `company_id`, and `companies` holds equities. An
option contract, a future, a CFD and a bond reported as `kind='bond'` have no
`companies` row to point at, so the POC asserts they are recorded **with a
reason**, not silently dropped and not forced into a fake company.

The POC asserts the cash-equivalent value is **reported, not dropped**: a
`portfolio_holdings` row cannot represent cash, so the value has to come back
through the cash path or the account total is silently short.

Short positions (`units < 0`) are rejected loudly rather than clamped — the
`abs()` alternative turns a short into a long, which is a silent, unbounded error
in the account's total value. `portfolio_holdings` has no short model, and the
existing snapshot job raises on negative quantity
([`application/jobs/portfolio_snapshot_job.py:715-717`](../application/jobs/portfolio_snapshot_job.py)).

**Brokerages that do not expose holdings.** `HoldingsStatus` carries a
`holdings_unavailable` flag meaning the brokerage does not return positions at
all. For such an account the vendor recommends using the account's total value
instead. The design must not read "no positions returned" as "the account is
empty": when `holdings_unavailable` is set, the sync records `position_authority
= false` for that account, keeps replay-derived holdings, and shows a
"positions not provided by brokerage" notice. Writing an empty positions batch
would otherwise project to zero holdings and look like a liquidation.

### 8.6 Cost basis interpretation

The two payloads name cost basis differently and the vendor documents the
semantics:

| Payload | Field | Vendor documentation |
|---|---|---|
| `AccountPosition` (`/positions/all`) | `cost_basis` | "Book price or average purchase price for the position. For options, this is per-share." |
| `Position` (legacy) | `average_purchase_price` | "Cost basis **per share**" |

The adapter prefers whichever field is present and treats both as **per-unit**.
It still does not trust that blindly: a total-cost misinterpretation inflates a
position by its unit count, so the row is flagged
(`cost_basis_looks_like_total_cost`) when `units × cost_basis` exceeds
`units × price × 5`, and the flag becomes a warning. A silent wrong cost would
propagate into every unrealized-gain figure, so a visible flag is preferred to a
confident guess. §19.3 keeps confirming this per brokerage a sandbox item — the
documentation is explicit, but the payloads are brokerage-sourced.

### 8.7 Position payload contract

`GET /accounts/{accountId}/positions/all` returns
`AllAccountPositionsResponse { results: List[AccountPosition], data_freshness }`.
Per position:

| Field | Type | Notes |
|---|---|---|
| `instrument` | `Instrument` | same tagged union as an activity (§7.1) |
| `units` | `str` | string decimal; **negative = short** |
| `price` | `str` | string decimal, last price |
| `cost_basis` | `str \| None` | string decimal, per unit |
| `currency` | `str \| None` | position currency (may be `null`) |
| `cash_equivalent` | `bool` | money-market / cash sweep |

`data_freshness` is recorded on the run so "stale but valid" is distinguishable
from "fresh" without re-reading the payload.

The deprecated `Position` shape (`symbol.symbol.type.code`, nested `currency`
object, numeric `units`) is still produced by some endpoints; the POC normalises
both shapes to one descriptor so the mapper has a single code path and the
`SecurityType.code` vocabulary (`cs`, `et`, `oef`, …) maps onto the same
instrument kinds. `Position.tax_lots` is disabled by default and is **not**
consumed; the design does not depend on lot-level data from SnapTrade.

---

## 9. Cash handling

### 9.1 The gap, and why SnapTrade must not inherit it

Cash today is read from `portfolio_transactions`
([§2.5](#25-cash-is-read-from-the-frozen-table)). New imports write events only.
For a SnapTrade account, the consequences differ by path:

| Path | Active when | Cash source | SnapTrade result |
|---|---|---|---|
| Legacy snapshot | `ENABLE_EVENT_REPLAY_SNAPSHOTS=False` (default) | `portfolio_transactions` | **0** — the table is empty for this account |
| Replay snapshot | flag `True` | `state.cash_balance` from events | Correct, if every cash activity is imported |
| Overview endpoint | always | `get_cash_balance` | **0** regardless of the snapshot flag |

The overview endpoint does not consult the snapshot flag, so "Total Value" would
understate every SnapTrade account by its cash balance. That must be fixed as
part of this work, not inherited.

### 9.2 Proposed read path

`get_cash_balance` gains one precedence rule, not a second implementation:

```python
def get_cash_balance(account_id, target_date, account_currency=None, fx_service=None):
    broker = self.get_broker_cash_as_of(account_id, target_date, account_currency, fx_service)
    if broker is not None:
        return broker                      # SnapTrade-authoritative accounts
    ... existing portfolio_transactions sum, unchanged ...
```

`get_broker_cash_as_of` is the public seam over `_broker_cash_as_of`. It returns
`None` for accounts with no `portfolio_broker_accounts` row, so CSV/legacy
behaviour is untouched. When a row exists it:

1. selects the newest run for the account whose status is `completed` or
   `partial` and whose cash rows have `as_of::date <= target_date` — **not** the
   newest row by timestamp, which could be a half-written batch (§6.4). Both
   sides of that comparison are UTC calendar dates: a sync writes `as_of` with
   `datetime.now(UTC)`, and the overview/snapshot writers pass `now_utc().date()`
   (not the server's local date, which can be one day behind);
2. reads that batch's rows for all currencies and both `source` values;
3. converts each row with `fx_service.get_rate(currency, account_currency,
   target_date)` exactly as the existing function does at
   [`portfolio_repository.py:1196-1204`](../infrastructure/repositories/portfolio_repository.py),
   then sums.

If no completed batch exists at or before `target_date`, the helper returns
`None` and the legacy transaction sum is used, so a brand-new connection does
not display a fabricated zero.

The same helper is used by `get_net_deposits`? **No.** Net deposits must stay
event-derived — it is a performance-benchmark input, and broker balances do not
carry a deposit total. For a SnapTrade account, `MoneyMovement` events supply
it, which is exactly why `CONTRIBUTION`/`WITHDRAWAL` must map to `MoneyMovement`
(§7.3).

**Interaction with `ENABLE_EVENT_REPLAY_SNAPSHOTS`.** When that flag is `True`
the snapshot job bypasses `get_cash_balance` and uses `state.cash_balance`
([`shared/replay_engine.py:822-827`](../shared/replay_engine.py),
[`:858`](../shared/replay_engine.py)), while the overview
endpoint would use broker cash from the precedence rule above. The two would
then disagree for SnapTrade accounts. This pass resolves the fork as **R-3**
(§22.1): `build_snapshot_from_replay` consults the same broker-cash helper, so
both paths agree whatever the flag does. A global flag must not be left off for
one integration.

### 9.3 Reconciliation, not agreement

The POC asserts that activity-derived cash and broker-reported cash **differ**.
That is the point: activities in the returned window may not cover the account's
full history, and pending settlement moves cash after the trade date. The sync
records both numbers on `portfolio_sync_runs`, and a divergence beyond a
configured threshold raises a warning. It does not overwrite the broker figure —
the broker is the authority for "how much cash is there", the events are the
authority for "where it came from".

`GET /accounts/{accountId}/balances` returns `List[Balance]`, one entry per
currency: `{ currency: { code }, cash: number, buying_power: number | null }`.
`cash` is a **number** here (not a string as in activities), can be negative in a
margin account, and already includes money-market funds — which the vendor also
returns as `cash_equivalent = true` positions. The reader therefore takes the
`balances` rows as the cash figure and adds `cash_equivalent_position` rows only
when the account has no balances row for that currency; summing both would
double-count a money-market fund. The POC asserts the per-currency map and that
CAD and USD are compared separately, never summed before FX conversion.

---

## 10. Symbol mapping

SnapTrade returns Yahoo-style dotted symbols (`ENB.TO`, `HBND.U.TO`,
`FTN.PR.A.TO`, `ECF.PRA`); this repository stores `ENB-TO` and converts to the
dotted form only at the provider boundary via `_provider_lookup_symbol`
([`application/services/portfolio_service.py:94-106`](../application/services/portfolio_service.py)).

### 10.1 The existing rule cannot be reused blindly

The obvious implementation — replace every `.` with `-` — is **wrong** and the
POC proves it: `HBND.U.TO` becomes `HBND-U-TO`, and
`_provider_lookup_symbol` only restores a trailing `-TO`, producing `HBND-U.TO`
— a different security.

### 10.2 The rule

The suffix is taken from the **formatted symbol itself**, not from
`instrument.exchange`. `exchange` is a MIC string (`XTSE`, `XNAS`) with no
suffix, and a MIC has no relationship to the trailing characters of the symbol —
deriving `-TO` from `XTSE` would be a lookup table the design has no evidence
for. The vendor states that `symbol` "largely follows the Yahoo Finance ticker
format", so the suffix is already present in it.

```
stored = symbol[: -len(suffix)] + "-" + suffix[1:]
        when symbol.endswith(suffix) and suffix in {".TO", ".V", ".NE"}
stored = symbol        otherwise
```

Only the three suffixes `_provider_lookup_symbol` can restore are hyphenated.
Hyphenating any other suffix (`.L`, `.AX`, `.HK`, `.F`) produces a ticker the
provider boundary cannot turn back into the vendor symbol, so those are stored
verbatim. Dots inside the identifier (share class, preferred series) are always
preserved.

Verified round-trips (POC, 9 provider forms + 4 negative suffixes):

| SnapTrade | stored | `_provider_lookup_symbol(stored)` |
|---|---|---|
| `ENB.TO` | `ENB-TO` | `ENB.TO` |
| `VAB.TO` | `VAB-TO` | `VAB.TO` |
| `HBND.U.TO` | `HBND.U-TO` | `HBND.U.TO` |
| `FTN.PR.A.TO` | `FTN.PR.A-TO` | `FTN.PR.A.TO` |
| `XIC.V` | `XIC-V` | `XIC.V` |
| `SHOP.NE` | `SHOP-NE` | `SHOP.NE` |
| `ECF.PRA` | `ECF.PRA` | `ECF.PRA` |
| `AAPL` | `AAPL` | `AAPL` |
| `VOD.L` | `VOD.L` | `VOD.L` |

The POC also asserts that `TEST.L`, `TEST.AX`, `TEST.HK` and `TEST.F` are stored
verbatim and round-trip unchanged.

The mapping is applied **once**, in the adapter, so stored symbols and event
keys never change.

### 10.3 Constraints and known limits

- `portfolio_holdings.symbol` is `varchar(20)`. A symbol longer than that must
  fail the sync run loudly; truncating would create a symbol that resolves to a
  different security.
- `instrument` is `null` on fees, contributions and withdrawals, and the
  `Activity.instrument` field is nullable — the adapter must not fabricate a
  symbol for those. An activity whose type implies a security but whose
  `instrument` is null is `missing_symbol`, not a cash row.
- CDR detection currently keys on a pattern match in the CSV parser plus
  `exchange_override` on the transaction. SnapTrade's `is_cdr` field is not
  verified (§19.3), so the adapter does **not** infer CDR from provider data: it
  passes `exchange_override=None` and the existing
  `_collect_exchange_overrides` continues to carry historical CDR
  classification from events. Resolved as **R-4** (§22.1).
- `symbol` is formatted; `raw_symbol` is not. Storing `raw_symbol` would lose the
  exchange distinction between `ENB` on NYSE and `ENB` on TSX, so only `symbol`
  is used and `raw_symbol` is retained in `raw_position` for diagnostics.

---

## 11. Idempotency and replay safety

### 11.1 Why the upstream id cannot be the key

SnapTrade documents `transaction_id` as "a stable and unique transaction id
**when available**" — so it is nullable and cannot be the identity. Keying on it
re-imports the entire account history after any reprocessing that omits or
changes it. The POC includes a check that replacing every upstream id leaves the
key set identical.

### 11.2 Identity is upstream-only

The adapter builds the fingerprint from the delivered payload alone, using the
existing `CSV_ROW_IDENTITY_FIELDS` slot names so that `csv_row_fingerprint`
works unchanged:

| slot | SnapTrade source |
|---|---|
| `account_external_id` | durable account key `snaptrade:<identity_source>:<identity_value>` (§5.3), **not** `Account.id` |
| `transaction_date` | `date` date part (UTC) |
| `effective_time` | `date` time part, `None` when midnight |
| `activity_type` | **raw SnapTrade `type`** (`BUY`, `REI`, …) |
| `activity_sub_type` | `None` |
| `direction` | `None` |
| `symbol` | `instrument.symbol` (as delivered) |
| `security_name` | `instrument.description` |
| `currency` | `priced_in.code` |
| `quantity` | `units` (as delivered, **signed** — not the normalised sign) |
| `unit_price` | `price` |
| `commission` | `fee` |
| `net_cash_amount` | **raw `amount`**, not the normalised cash |
| `description` | **`None`** — deliberately excluded |

Three slots look map-shaped and deliberately are not:

- `activity_type` holds SnapTrade's type, never the internal type it maps to.
  If identity were derived from the internal type, editing the mapping table
  would re-key all history and duplicate every account. **The POC proves this by
  remapping `DIVIDEND` and asserting the key set is unchanged.**
- `net_cash_amount` holds the raw amount, so changing our sign normalisation
  cannot re-key anything.
- `quantity` holds the delivered `units`, so the adapter's sign decision is not
  part of identity either. A change to the sign rule is a data migration, not a
  re-key.

`description` is excluded from identity for a different reason: it is the one
field a brokerage can restyle without any economic change. The POC asserts that
appending " (restyled)" to every description leaves the key set identical. Two
rows that tie on every economic field are still kept distinct by the occurrence
index (§11.3), which is what makes excluding free text safe.

The 36-character `transaction_id` is excluded too: it is documented as nullable
and "when available", so it cannot be the identity, and the POC asserts that
replacing every id leaves the key set identical.

`account_external_id` is the durable key rather than the transport account id
for the same reason the key exists at all: SnapTrade regenerates `Account.id`
when a connection is deleted and re-added, so a fingerprint built on it re-imports
the entire account after every re-link. The POC asserts that the same activity
produces the same event key under two different `Account.id`s when both are
mapped through the durable identity, and a *different* key when the raw ids are
used — the defect guard for R-17.

### 11.3 Occurrence index

Key format: `snaptrade_<sha256(identity)[:32]>_<occurrence>` — the CSV shape
with a provider prefix instead of `csv_`.

Two rules make re-sync converge:

1. Rows are **sorted by content** before occurrences are handed out, so a page
   whose same-day rows arrive in a different order produces the same multiset of
   keys.
2. Rows that tie completely are interchangeable, so the residual order between
   them cannot change the result.

The POC asserts three independent mutations produce one identical key set:
reversing the activity order, replacing every upstream id, and editing the
mapping table.

### 11.4 What a same-day duplicate means

Two genuinely identical dividends on one day are two economic events and must
not collapse. They share a fingerprint and are separated by occurrence `0` and
`1` — the same mechanism CSV uses
([`shared/portfolio_event_payload.py:204-218`](../shared/portfolio_event_payload.py)).
The POC asserts this.

### 11.5 Replay safety

- Historical activities are safe: replay orders by `transaction_date`
  ([`shared/replay_engine.py:565-602`](../shared/replay_engine.py)).
- No checkpoint event is ever written (§1, D-3).
- `_assert_state_import_not_backdated`
  ([`infrastructure/repositories/event_store.py:45-79`](../infrastructure/repositories/event_store.py))
  never fires on this path, because no event carries
  `metadata.source = 'portfolio_holdings'` or the checkpoint type.

### 11.6 Small shared helper

`csv_import_event_key` hard-codes the `csv_` prefix. Recommended, behaviour
preserving:

```python
def provider_import_event_key(prefix: str, row_fingerprint: str, occurrence: int) -> str:
    if not row_fingerprint:
        raise ValueError("row_fingerprint is required")
    return f"{prefix.strip().lower()}_{row_fingerprint}_{occurrence}"

def csv_import_event_key(brokerage_code, row_fingerprint, occurrence):
    return provider_import_event_key(f"csv_{brokerage_code}", row_fingerprint, occurrence)
```

No existing key changes; the CSV path is covered by a regression test asserting
the produced keys are byte-identical to today's.

---

## 12. Webhooks

### 12.1 Endpoint

`POST /webhooks/snaptrade` — **unauthenticated but verified**:

1. Read the raw body bytes and parse them **once**. The signature is computed
   over a canonical re-serialisation of the parsed payload, so parsing must be
   lossless: coerce nothing, drop nothing, and never re-serialise from a model
   that omits unknown fields.
2. Verify against an **ordered keyring**: the current `SNAPTRADE_CONSUMER_KEY`
   first, then `SNAPTRADE_CONSUMER_KEY_PREVIOUS` while `now <
   SNAPTRADE_CONSUMER_KEY_PREVIOUS_EXPIRES_AT`. Compare with
   `hmac.compare_digest`, never `==`.
3. Reject when `|now − eventTimestamp| > 300 s`. This is evaluated **after** key
   match so the two rejection reasons stay distinguishable in the metric.
4. `INSERT ... ON CONFLICT (webhook_id) DO NOTHING` into
   `portfolio_webhook_deliveries` **before** any enqueue; on conflict return
   `200` with no work (§6.6).
5. Enqueue the sync job through `enqueue_snaptrade_sync` (§13), not
   `SchedulerRepository.enqueue_job` (PR-1).
6. Return `200` **before** doing any sync work — SnapTrade retries on non-2xx,
   and a retry storm during a slow sync is worse than a missed notification
   (the scheduled poll is the backstop). Every rejection also returns `200`
   with a metric (R-9).

The HMAC key is the **consumer key**. The payload also carries a `webhookSecret`
field; it is a deprecated leftover and is **never** used as the key. The vendor
says so directly: "Webhook secrets are deprecated … the consumer key is different
from the webhook secret that is being deprecated." The POC proves this by signing
with the `webhookSecret` value and asserting the verification fails — otherwise
the signature would be self-certifying.

The signed content is the *canonical* JSON of the parsed payload
(`sort_keys=True`, `separators=(",", ":")`), which is what the vendor's own
handler does, not the raw bytes as received. The POC implements the vendor's
algorithm and the design follows it exactly.

#### Key rotation (Q-10, resolved as R-13)

The vendor documents no consumer-key overlap or rotation window, so rotation is a
**coordinated deploy**, made safe by a keyring rather than by a gap:

```
SNAPTRADE_CONSUMER_KEY                      = new key
SNAPTRADE_CONSUMER_KEY_PREVIOUS             = old key (optional)
SNAPTRADE_CONSUMER_KEY_PREVIOUS_EXPIRES_AT  = ISO-8601 timestamp
```

- The previous key is accepted only while unexpired; after that it is ignored,
  so a leaked old key stops working without a redeploy.
- The window must be **at least 210 minutes** — the vendor's retry schedule
  (first retry at 30 minutes, then 60, then 120) means a delivery signed with the
  old key can legitimately arrive that late. The design sets the default to 24
  hours and the POC asserts acceptance at the full horizon and rejection one
  second after expiry.
- **A retried copy of the original body is rejected by the 300 s replay window**
  even with a valid key. That is a consequence of our own rule, and the POC
  asserts it explicitly: the system must therefore never depend on a retry
  arriving. Duplicate suppression is by `webhook_id` and convergence is the
  scheduled poll (§12.3).

Only `resetUserSecret` exists as a rotation-adjacent endpoint, and it resets the
*per-user* secret, not the consumer key. Nothing in the design assumes a vendor
rotation API.

The POC also asserts the algorithm end to end: a valid delivery is accepted; a
tampered payload, a delivery signed with `webhookSecret`, a 301-second-old
delivery and a 301-second-future delivery are all rejected with distinguishable
reasons.

### 12.2 Event types

**Which schema this deployment receives (PR-19).** Both phases use API keys
(Personal or Commercial), and the vendor states the split explicitly: "API-key
integrations receive the API-key webhook schema, while OAuth applications
receive the versioned `oauth_v1` schema"
(docs.snaptrade.com/docs/webhooks). The SDK ships *only* the OAuth type
(`OAuthWebhookBase`), so the SDK type alone does not describe what an API key
receives — reading it as authoritative is what produced PR-19.

The API-key schema, which is the one that applies here:

| Field | Presence |
|---|---|
| `webhookId` | required |
| `clientId` | required — the partner application |
| `eventTimestamp` | required |
| `userId` | required |
| `eventType` | required; an open string |
| `webhookSecret` | present; deprecated and **never** the HMAC key (§12.1) |
| `accountId` | on account events |
| `brokerageAuthorizationId` | on connection/account events |
| `brokerageId` | on connection events |
| `connectionAttemptedResult` | on `CONNECTION_ATTEMPTED` |

The `oauth_v1` schema (`schemaVersion`, `oauthClientId`, `connectionId` instead
of `clientId`/`brokerageAuthorizationId`, plus `details`) is **also** accepted,
for forward compatibility only. It is cheap, and the alternative failure is
silent: a vendor schema switch would make every delivery fail validation while
still returning `200`, so only the 6-hour poll would sync. Both schemas normalise
to one internal shape (§15.2); `oauth_v1`'s `connectionId` is the same identifier
as the API-key schema's `brokerageAuthorizationId`.

| Event | Action |
|---|---|
| `ACCOUNT_TRANSACTIONS_INITIAL_UPDATE` | Trigger the initial activity sync for that account |
| `ACCOUNT_TRANSACTIONS_UPDATED` | Daily incremental update; trigger a sync (same coalescing) |
| `ACCOUNT_HOLDINGS_UPDATED` | Trigger a positions/balances sync; `details` names which component changed |
| `CONNECTION_ADDED` | Upsert connection + accounts, then trigger initial sync |
| `CONNECTION_UPDATED` | Refresh account metadata and `sync_status`; re-sync if the connection recovered from `degraded` |
| `CONNECTION_ATTEMPTED` | Portal attempt result (`connectionAttemptedResult`); no sync, used for connect UX and metrics |
| `ACCOUNT_REMOVED` | Mark the mapped `portfolio_broker_accounts` row `archived` and drop pending sync jobs; never delete events — they are the account's history |
| `USER_REGISTERED` | Commercial only (`POST /snapTrade/registerUser`); no sync, acknowledged with `200` |
| `TRADE_DETECTION` | Out of scope (account-specific subscription, certain brokerages only); acknowledged with `200` and counted as `unsupported_event` |

`ACCOUNT_HOLDINGS_UPDATED.details` is **per component** and historical
transactions are polled rather than current-day: the handler must not assume the
holdings webhook implies transactions are current. Each event maps to the
endpoint it actually invalidates.

The payload is a **notification, not data**: it carries ids and timestamps, not
transactions. Every webhook results in an API read. Designing it otherwise would
make the endpoint trust unvalidated content.

### 12.3 Why webhooks are not the primary trigger

Webhooks can be delayed, retried out of order, or dropped. The scheduled poll
(§13) is the correctness mechanism; webhooks are the latency optimisation. If
webhook verification ever fails in production the integration still converges,
just slower — that is the intended degradation.

`CONNECTION_UPDATED` also fires when a connection *breaks*. Handling it only as
"re-sync now" would hammer a dead brokerage; the handler must check upstream
connection status first and mark `degraded` instead.

---

## 13. Rate limits, retries, backoff

SnapTrade limits, verified from the SDK's `configuration.py` module docstring
(which encodes the authoritative rules) and the per-endpoint `429` responses:

| Level | Limit | Headers |
|---|---|---|
| Customer | 250 requests/minute by default, scoped to `clientId`, all endpoints | `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset` |
| Per account, Personal users only | 10 requests/minute per `(clientId, accountId)` | `X-RateLimit-Account-Limit`, `X-RateLimit-Account-Remaining`, `X-RateLimit-Account-Reset` |
| Per authenticated user (Commercial) | enforced, **no headers reported** | none |

Three facts in that table are load-bearing:

- The account-level limit applies to **Personal users only** and only for
  integrations it has been rolled out to. It is not yet in force everywhere, and
  the absence of `X-RateLimit-Account-*` headers is explicitly **not** proof the
  limit is off. Pacing must therefore assume it is on.
- Reading balances and reading positions **share the same per-account bucket**,
  and method does not matter, so a sync's three reads all draw on one 10/min
  budget.
- The OAuth-authenticated path is exempt from the customer-level limit. That does
  not apply here (Personal/Commercial keys only) but is why the numbers differ
  from some third-party write-ups.

**No retry layer exists in the SDK's `rest.py`**, and the design does not use the
SDK anyway (§4). Retry, backoff and `Retry-After` handling are ours, and
`response.headers` / `response.status_code` on the `httpx` response are the only
way to observe them.


**Scheduling (decided here, not a SnapTrade fact).** Add a
`SnapTradeSyncScheduler.plan()` next to the existing planners registered in
[`scheduler_worker.py:292-306`](../scheduler_worker.py). It emits one job per
active `portfolio_broker_accounts` row with `dedupe_key =
snaptrade_sync:<broker_account_id>` and `trigger='scheduled'`; default cadence
is every 6 hours, `degraded` accounts back off to 24 hours, and `pending`
connections are skipped. Webhooks provide latency; this poll provides
convergence when a webhook is dropped. R-11 affects only the depth of the first
run, not this cadence.

Implications for this design:

- **Per-account pacing is mandatory**, not per-user. A 12-account user at
  250/min customer-level is fine on average but would trip the 10/min
  account-level limit on every account at once. The sync queue is keyed per
  broker account and holds one token bucket per account.
- **One sync in flight per account.** Enforced by `dedupe_key =
  snaptrade_sync:<broker_account_id>` on the existing `jobs` table: its partial
  unique index admits only one `pending`/`running` job per `dedupe_key`
  ([`scripts/migrate_scheduler_v3_tables.sql:31-34`](../scripts/migrate_scheduler_v3_tables.sql)).
  The handler registers alongside the existing job types in
  [`scheduler_worker.py:283-290`](../scheduler_worker.py).
- **Do not enqueue through `SchedulerRepository.enqueue_job` unchanged.** Its
  "already running" branch inserts a follow-up into `company_refresh_requests`
  using `company_id = resource_id`
  ([`infrastructure/repositories/scheduler_repository.py:160-172`](../infrastructure/repositories/scheduler_repository.py)).
  For a sync job that id is a broker-account id; the value can collide with a
  real company id, and a later consumer would refresh the wrong company. The
  insert exception is swallowed, so the bug is silent. Use a dedicated
  `enqueue_snaptrade_sync` helper with the same dedupe key that:
  1. merges only `trigger`/`reason` into a `pending` job's payload;
  2. returns `coalesced` for a `running` job and writes **no** follow-up row;
  3. treats a unique-index violation on insert as `coalesced`, so two
     concurrent webhook deliveries never produce a 5xx;
  4. returns `enqueued | coalesced` so the endpoint can report honestly.
- **429 handling** honours, in order: `Retry-After`, `X-RateLimit-Account-Reset`,
  `X-RateLimit-Reset`; otherwise exponential backoff with jitter, base 2 s, cap
  5 min, max 5 attempts. After 5 failures the sync run fails and the account is
  marked `degraded` with the error recorded.
- Requests need explicit timeouts. `httpx` is configured with a 30 s
  connect/read timeout and never blocks a request handler on a SnapTrade call.
- Transactions pagination is `offset`/`limit`, `limit ≤ 1000`, terminated on
  `pagination.total` — not on an empty page, which a late re-sort can produce
  mid-loop. A page loop is bounded at 50 pages per run (50,000 activities) and
  **resumable**: persist `activities_page_offset` on `portfolio_sync_runs` and,
  on hitting the cap, mark the run `partial` with a `pagination_incomplete`
  warning rather than silently truncating history. The next scheduled run resumes
  that run's `window_start`/`window_end` **and** its `activities_page_offset`;
  switching the window while keeping the offset would skip rows (§7.2). Date-based
  cursors must not be used for the loop: late-posted rows can appear inside an
  already-read date range, and only an offset re-read finds them.

No SnapTrade call is made inside a request handler except `create_portal_url`
and `list_accounts` during connect, both of which are user-initiated and
rate-limited at the API layer.

---

## 14. Failure modes

| Failure | Detected by | Behaviour | User sees |
|---|---|---|---|
| Portal URL expired (5 min) | `expiresAt` in connect response | No account rows created | "Link expired — try again" |
| User abandons portal | No webhook, no account rows | Connection stays `pending` for 1 h then discarded | Nothing (button re-enabled) |
| Brokerage credentials expired at the broker | `sync_status` / `CONNECTION_UPDATED` | Connection `degraded`; poll backs off to 24 h | Reconnect banner |
| Connection disabled upstream | `CONNECTION_UPDATED` + server-side status check | Positions returned are **last cached**; `stale_upstream=true` | "Showing last synced data from …" |
| Transactions 429 | HTTP 429 | Backoff per §13; sync run `failed` after 5 attempts | "Sync delayed" |
| Transactions 5xx | HTTP status | Retry with backoff; `partial` if positions succeeded | "Partially synced" |
| One unsupported activity type | Mapping table | Recorded in `unsupported_types`, run still `completed` | "3 activity types not imported" |
| Position with unsupported instrument | Position filter | Skipped with `skip_reason`, run `completed` with warning | "2 positions not shown (options)" |
| Company resolution fails for a symbol | `_ensure_companies_exist_with_tracking` | Skipped as `unresolved_company`; holding not written | Warning list |
| Cost basis ambiguous | Heuristic flag | Written with `cost_basis_looks_like_total_cost` warning | Warning list |
| Duplicate webhook | `webhookId` PK | `200`, no work | Nothing |
| Stale webhook (>300 s) | Replay window | `200`, logged + metric | Nothing (poll backstops) |
| Forged webhook | HMAC mismatch | `200`, logged + metric | Nothing; no work enqueued |
| Holdings row not written after events | Step 3 fails | Sync run `partial` | "Positions update pending" |
| Disconnect | User action | Connection `revoked`, scheduling stops, history kept | Account still shown, read-only |

**A `failed` sync never deletes data.** Events already appended stay; holdings
keep the last successfully merged state. The alternative — clearing holdings on
failure — would make a transient network error look like a liquidation.

---

## 15. API contracts

All endpoints are authenticated unless stated. Rate limits follow the existing
`slowapi` pattern ([`api/portfolio.py:732-738`](../api/portfolio.py)).

| Method | Path | Limit | Purpose |
|---|---|---|---|
| `POST` | `/portfolio/snaptrade/connect` | 3/min | Start the link flow; returns portal URL + expiry |
| `GET` | `/portfolio/snaptrade/connections` | 30/min | List connections with status and last sync |
| `POST` | `/portfolio/snaptrade/connections/{id}/sync` | 3/min | Manual sync, enqueues a run |
| `DELETE` | `/portfolio/snaptrade/connections/{id}` | 3/min | Revoke (keeps history) |
| `GET` | `/portfolio/snaptrade/sync/{run_id}` | 30/min | Run status + warnings, for polling |
| `POST` | `/webhooks/snaptrade` | 60/min per IP | **Unauthenticated**, HMAC-verified; the limit is a DoS floor, not a trust control |

### 15.1 Schemas

```python
class SnapTradeConnectRequest(BaseModel):
    # No redirect_uri: POST /snapTrade/login takes no redirectURI body param.
    # The return URL is configuration (SNAPTRADE_REDIRECT_URI), so a client
    # cannot redirect the portal to an arbitrary host.
    broker: str | None = None
    reconnect_authorization_id: str | None = None
    # ^ an authorization UUID owned by this user, NOT a boolean. The vendor
    #   requires the id of the connection being repaired; a boolean would be
    #   silently ignored and would open a second link for the same accounts.

class SnapTradeCallbackResponse(BaseModel):
    success: bool
    status: str                       # SUCCESS | ERROR | ABANDONED | UNKNOWN
    connection_id: str | None         # the query value, for log correlation
    accounts: list[dict]              # {account_id, display_name}
    sync_run_ids: list[int]
    coalesced: int
    warnings: list[str]

class SnapTradeConnectResponse(BaseModel):
    success: bool
    redirect_uri: str | None          # from the login response's redirectURI
    session_id: str | None            # from the login response's sessionId
    expires_at: datetime | None
    error: str | None = None

class SnapTradeConnectionSummary(BaseModel):
    connection_id: int
    institution_name: str | None
    status: Literal["active", "degraded", "revoked", "superseded", "error"]
    accounts: list[SnapTradeAccountSummary]
    last_synced_at: datetime | None

class SnapTradeAccountSummary(BaseModel):
    account_id: int                 # portfolio_accounts.account_id
    display_name: str | None
    masked_number: str | None
    position_authority: bool
    last_activities_sync: datetime | None
    last_positions_sync: datetime | None

class SnapTradeSyncStatusResponse(BaseModel):
    sync_run_id: int
    status: Literal["pending", "running", "completed", "partial", "failed"]
    trigger: Literal["initial", "webhook", "scheduled", "manual"]
    activities_fetched: int
    events_appended: int
    positions_fetched: int
    holdings_written: int
    unsupported_types: list[dict]
    warnings: list[str]
    stale_upstream: bool
    error_message: str | None
    started_at: datetime
    completed_at: datetime | None
```

Ownership is checked on every read: the connection's `user_id` must equal the
resolved DB user id, exactly as the existing portfolio endpoints do
([`api/portfolio.py:746-747`](../api/portfolio.py)).

### 15.2 Webhook

```python
class SnapTradeWebhookPayload(BaseModel):
    """API-key webhook schema — what Personal and Commercial keys receive."""
    webhookId: str
    clientId: str                       # partner app; asserted against SNAPTRADE_CLIENT_ID
    eventTimestamp: datetime
    userId: str
    eventType: str                      # open string; unknown types are logged, not rejected
    accountId: str | None = None
    brokerageAuthorizationId: str | None = None
    brokerageId: str | None = None
    connectionAttemptedResult: str | None = None
    details: dict[str, Any] | None = None
    webhookSecret: str | None = None    # deprecated; never used as the HMAC key


class SnapTradeOAuthWebhookPayload(BaseModel):
    """oauth_v1 — accepted for forward compatibility only; not what an API key gets."""
    schemaVersion: Literal["oauth_v1"]
    webhookId: str
    oauthClientId: str
    eventTimestamp: datetime
    userId: str
    eventType: str
    accountId: str | None = None
    connectionId: str | None = None     # replaces brokerageAuthorizationId
    brokerageId: str | None = None
    connectionAttemptedResult: str | None = None
    details: dict[str, Any] | None = None


def parse_webhook(payload: dict[str, Any]) -> SnapTradeWebhookPayload:
    if payload.get("schemaVersion") == "oauth_v1":
        oauth = SnapTradeOAuthWebhookPayload.model_validate(payload)
        return SnapTradeWebhookPayload(
            webhookId=oauth.webhookId, clientId=oauth.oauthClientId,
            eventTimestamp=oauth.eventTimestamp, userId=oauth.userId,
            eventType=oauth.eventType, accountId=oauth.accountId,
            brokerageAuthorizationId=oauth.connectionId,
            brokerageId=oauth.brokerageId,
            connectionAttemptedResult=oauth.connectionAttemptedResult,
            details=oauth.details,
        )
    if "schemaVersion" in payload:
        raise UnsupportedSchema(payload["schemaVersion"])
    return SnapTradeWebhookPayload.model_validate(payload)
```

The discriminator is `schemaVersion`, and both branches normalise to
`SnapTradeWebhookPayload`, so every handler downstream reads one shape and
`brokerageAuthorizationId` routes the event. An unrecognised `schemaVersion`
raises `UnsupportedSchema` and is rejected with `unsupported_schema` (still
`200`); it must not fall through to the API-key branch and die on a missing
`clientId`.

Verification runs on the **parsed** payload, because the vendor signs
`json.dumps(parsed, sort_keys=True, separators=(",", ":"))` (§12.1), not the raw
bytes. The body must therefore parse losslessly first; a body that is not valid
JSON is rejected with `invalid_json` (still HTTP 200). Pydantic validation runs
**after** signature verification, so a correctly signed but schema-invalid body
is a vendor contract break, not something an attacker can use to probe the
schema. Every rejection returns `200` with a distinct logged reason and metric.
After verification:

- assert `clientId` equals `SNAPTRADE_CLIENT_ID`. The vendor describes it as
  the partner application; that it *is* the configured client id must be
  confirmed on a live delivery (§19.3 item 9) rather than assumed. A valid HMAC
  from a different SnapTrade app must not be able to enqueue work here.
- assert `userId` equals the configured owner (Personal) or the stored
  `snaptrade_user_id` for the connection (Commercial).
- `eventType` is an **open string** — the vendor documents each type separately
  and new ones appear without a client update. An unknown type is logged with a
  metric and returns `200`; rejecting it would make every future vendor event a
  4xx retry storm.

Every rejected delivery returns HTTP `200` with a logged reason and a metric
(`invalid_json`, `signature_mismatch`, `outside_replay_window`, `duplicate`,
`client_mismatch`, `unsupported_schema`). A non-2xx makes the provider retry a
delivery that can never become valid.

---

## 16. Frontend

Minimal surface, reusing the existing portfolio page and service layer.

### 16.1 Components

| Component | Responsibility |
|---|---|
| `ConnectBrokerageModal` | Provider chooser (SnapTrade / CSV upload); on SnapTrade, calls `connect` and redirects; shows the 5-minute expiry with a regenerate action |
| `SnapTradeConnectionCard` | Per-connection status, institution, masked number, last sync, sync-now and disconnect |
| `SnapTradeSyncStatus` | Run status, `partial` badge, warning list, `stale_upstream` notice |
| `SyncWarningList` | Renders `unsupported_types` and `warnings` verbatim with human labels |

`ImportTransactionsModal` stays as-is for CSV; the new modal is a sibling, not a
rewrite of it.

### 16.2 Service additions

Following the existing class shape in
[`web/src/features/portfolio/services/portfolio.service.ts`](../../web/src/features/portfolio/services/portfolio.service.ts):

```typescript
async connectSnapTrade(): Promise<SnapTradeConnectResponse>   // no redirectUri argument
async getSnapTradeConnections(): Promise<SnapTradeConnectionSummary[]>
async syncSnapTradeConnection(connectionId: number): Promise<{ syncRunId: number }>
async disconnectSnapTrade(connectionId: number): Promise<void>
async getSnapTradeSyncStatus(runId: number): Promise<SnapTradeSyncStatusResponse>
```

### 16.3 Polling

Sync status polls at 30/min-equivalent client cadence (every 2 s, stop after
60 s or on terminal state), mirroring the existing CSV import polling. No
long-polling, no websockets — the run is short-lived and the pattern already
exists.

### 16.4 Stack constraints

Mandated stack only: shadcn/ui, Tailwind v4, Lucide icons, Motion. No new
component library, no GSAP, no conditional visual tool without a ledger entry
(§`framework/frontend/effect_justifications.yaml`).

---

## 17. Migrations

Ordered. Each step is independently reversible; the whole set is additive except
step 2.

| # | Change | Reversible by |
|---|---|---|
| 1 | Create the six tables in §6 (idempotent `CREATE TABLE IF NOT EXISTS`), in this order: connections → `portfolio_broker_accounts` → `portfolio_sync_runs` → positions → cash → webhook deliveries; the `sync_run_id` foreign keys from §6.3/§6.4 are declared inline | `DROP TABLE` in reverse dependency order |
| 2 | Add `uq_portfolio_accounts_identity UNIQUE (user_id, brokerage_id, account_external_id)` | `ALTER TABLE portfolio_accounts DROP CONSTRAINT uq_portfolio_accounts_identity` |
| 3 | Insert `portfolio_brokerages` row `('snaptrade', 'SnapTrade', 'CA', is_active=false, parser_class=NULL)` | `DELETE` the row |
| 4 | Optional backfill: none. The integration starts with zero rows | n/a |
| 5 | Widen `portfolio_brokerage_connections.status` CHECK to include `superseded` (migration `025_snaptrade_reconnect_identity.sql`) | `UPDATE ... SET status='revoked' WHERE status='superseded'`, then restore the four-value CHECK |

Step 5 is additive and idempotent (it drops and recreates the named constraint
inside a `DO` block). It exists because a re-link without a prior revoke leaves
the old authorization live at the vendor; marking it `superseded` keeps its
history and stops its webhooks from driving accounts that now belong to the
newer connection (§5.3, R-17).

**Step 2 must run before any SnapTrade traffic.** It is also independently
valuable: it fixes the invariant `get_or_create_account` already assumes
([§2.6](#26-portfolio_accounts-has-no-uniqueness-guarantee)). It will fail if
duplicate accounts already exist, so the migration must first report duplicates:

```sql
SELECT user_id, brokerage_id, account_external_id, count(*)
FROM portfolio_accounts
WHERE account_external_id IS NOT NULL
GROUP BY 1,2,3 HAVING count(*) > 1;
```

Zero rows → safe. Non-zero → a human decides the merge; the migration does not
delete accounts.

The SnapTrade path writes `account_external_id = snaptrade:<identity_source>:<identity_value>`
(§5.3, R-17), which is stable across reconnects and disjoint from the CSV
`csv_<brokerage>_<hash>` scheme, so step 2 does not constrain the CSV↔SnapTrade
duplicate case. That case is detected in the application (§5.4) and deliberately
**not** enforced by a database constraint: two different users may connect the
same joint account, so a global uniqueness rule on an institution id would be
wrong. The `idx_broker_accounts_identity` index (§6.2) makes the per-user check
cheap.

A pre-flight query for existing SnapTrade-looking duplicates is not needed (the
integration starts with zero rows), but the runbook adds a repeatable check
because the CSV and SnapTrade paths can both be used after launch:

```sql
SELECT a.user_id, b.identity_source, b.identity_value, count(*)
FROM portfolio_broker_accounts b
JOIN portfolio_brokerage_connections c ON c.connection_id = b.connection_id
JOIN portfolio_accounts a ON a.account_id = b.account_id
GROUP BY 1,2,3 HAVING count(*) > 1;
```

No change to `portfolio_holdings` DDL is needed. `portfolio_holdings.symbol`
`varchar(20)` is a known limit (§10.3), not a migration.

---

## 18. Security and privacy

| Concern | Control |
|---|---|
| Brokerage credentials | Never touch this system; the user authenticates inside SnapTrade's hosted portal |
| SnapTrade consumer key | Environment variable only; no `Field(default=...)` in `config.py` |
| Per-user secret (Phase 2) | Fernet-encrypted at rest; key from environment; startup fails if `SNAPTRADE_MODE=commercial` and the key is absent |
| Log leakage | `user_secret` is already masked by the whole-token `secret` rule; `consumer_key` and `client_id` are **not** masked today. Add both to `_SENSITIVE_SUBSTRINGS` in [`shared/debug_trace.py:103-124`](../shared/debug_trace.py) — adding `client_id` to `_SENSITIVE_TOKENS` cannot work because `_` is a token separator ([`:257-272`](../shared/debug_trace.py)) |
| Webhook forgery | HMAC-SHA256 over the canonical JSON of the parsed payload, `compare_digest`, 300 s replay window, `webhookId` uniqueness |
| Webhook replay | `portfolio_webhook_deliveries` PK + clock window |
| OAuth redirect hijack | Signed short-lived `state` (user id + nonce), verified before `list_accounts` |
| Cross-tenant access (Phase 1) | Personal mode asserts the authenticated user equals the configured owner |
| Cross-tenant access (Phase 2) | Every query scoped by `user_id`; `get_or_create_account` already takes `user_id` |
| Rate-limit abuse of our endpoints | Existing `slowapi` limits on connect/sync |
| Data retention on disconnect | Events and holdings are retained; `user_secret_ciphertext` is set to `NULL` in the same transaction as `status='revoked'` so a revoked connection holds no reusable credential. Full history deletion stays a separate explicit action |
| Personal-mode startup | Refuse to start when `SNAPTRADE_MODE=personal` and `SNAPTRADE_PERSONAL_OWNER_USER_ID` is unset or non-integer; fail closed rather than serving every signed-in user |

The `security-audit` skill must be run on the change before completion
(`framework/opencode/rules/security-audit.md`): this touches authentication, a
new trust boundary (a public webhook), an external API contract, and secret
storage. G18 must pass.

---

## 19. Test and evidence plan

### 19.1 Already proven (this design pass)

`backend/scripts/poc/snaptrade_mapping_poc.py`, **161/161 checks, exit 0**
(`python scripts/poc/snaptrade_mapping_poc.py`; `ruff check` clean):

| Area | Checks |
|---|---|
| Activity mapping | 9 transactions from 10 activities; `REI` decomposed and cash-neutral; `SPLIT` and option activities reported with reasons; no fabricated settlement date |
| Replay compatibility | every mapped row uses a type replay acts on (no silently-ignored row); `SELL` is a negative quantity whether upstream sends `−2` or `+2`; `BUY` positive; a transfer is not a cash activity but carries its value |
| Replay execution | the **real `ReplayEngine`** replays the mapped events to quantity 13.5, total cost 745.20 (avg 55.2), realized gain 5.60, cash 316.35, net deposits 750.00 |
| Lot + transfer functions | the **real `_classify_lot_action`** accepts the signed `SELL` and rejects a positive-quantity `SELL`; the **real `reconcile_transfers`** pairs two IST legs across windows only when `prior_events` are passed, and reports the same leg as unpaired without them |
| Idempotency | re-sync appends 0; one new activity appends 1; order-invariance; upstream-id-change invariance; description-restyle invariance; mapping-change invariance; occurrence disambiguation |
| Symbols | 9 provider forms round-trip through the real `_provider_lookup_symbol`, plus 4 non-restorable suffixes proven verbatim; the naive replace-all-dots rule is proven broken; stored form proven to come from `symbol`, not the MIC `exchange` |
| Positions | 3 holdings from 6 positions; cash-equivalent value reported not dropped; option and bond skipped with reasons; short rejected loudly; per-unit cost; per-position currency; no fabricated first-purchase date; legacy `Position` shape normalised to the same row; total-cost-shaped basis flagged |
| Webhooks | valid accepted; tampered, `webhookSecret`-signed, stale and future-dated rejected; vendor microsecond timestamp format parses as UTC; the API-key schema normalises with no `schemaVersion`; `oauth_v1` normalises to the same shape via `connectionId`; an unknown `schemaVersion` is rejected loudly |
| Cash | per-currency map, compared per currency; activity cash ≠ broker cash (reconciliation, not agreement) |
| **Q-1 signing** | hand-rolled signer reproduces **five golden vectors computed by executing the vendor's own `compute_request_signature`** (SDK 13.4.13), covering the commercial (`userId`/`userSecret`) and personal (`clientId`/`timestamp`) query shapes plus a login POST body; body key-order independence; empty body signs as `null`; the default host adds no path prefix and adding the legacy `/api/v1` prefix changes the signed string |
| **Q-1 dependencies** | parses the real `requirements.txt`: `httpx` pinned, `urllib3` pinned, `aiohttp` **absent** — the SDK's only unmet runtime requirement |
| **Q-8 backfill** | waits for `initial_sync_completed`; omits `startDate`/`endDate`; terminates on `pagination.total`; `partial` + exact resume offset at the 50-page cap; one page for an empty history; a 120k-row history is bounded, not abandoned |
| **Q-9 identity** | `institution_account_id` ranks first and survives a re-added connection; unmasked `number` normalised; masked number falls back to `Account.id` and cannot false-match; duplicate detection matches both the number and the institution id across paths; unrelated account not flagged |
| **Q-10 rotation** | previous key accepted across the full 30/60/120-minute retry horizon; rejected one second after expiry; absent previous key rejects an old-key delivery immediately; a delayed retry of the original body is rejected by the replay window (so retries are never load-bearing) |
| Account filtering | paper, `DEPOSIT`, `LOC`, `closed`, `archived` excluded with reasons; `null` category and `unavailable` status kept |

**Committed regression suites** replay the same captured sandbox payloads
without network or database:

| File | Covers |
|---|---|
| `tests/test_snaptrade_mapping.py` | Activity mapping (real `INDIVIDUAL`/`IRA` transactions), unsupported/instrument gates, identity invariance, positions, balances, cash-equivalent fold |
| `tests/test_snaptrade_holdings.py` | Broker-authority merge, replay-only currency, symbol exclusion, completed-batch reader |
| `tests/test_snaptrade_webhook.py` | Both schemas, tamper/stale/unknown-version/client mismatch, wire-body hash |
| `tests/test_snaptrade_reconnect.py` | Durable identity, in-place rebind, supersede rules, duplicate advisory, replay-key convergence |
| `tests/test_snaptrade_cash_read.py` | R-3: overview and replay snapshot read one broker-cash seam |

Result: **65 passed, exit 0** (`python -m pytest tests/test_snaptrade_*.py -q`),
`ruff check` clean. Fixtures are verbatim `/accounts/all`, `/accounts/{id}/details`,
`/positions/all`, `/balances` and `/transactions` captures under
`tests/fixtures/snaptrade/`.

This is **L2 (behavioral) evidence for the mapping, replay, identity and
signature logic against in-repo contracts and the vendor's own shipped code.** It
proves nothing about live SnapTrade responses, database persistence, RLS, batch
atomicity, or concurrent sync workers. In particular, the cross-window transfer
check proves the `prior_events` argument is *necessary*, not that the production
sync actually supplies it — that is a §19.2 integration check.

### 19.2 Required before implementation is accepted

| Evidence class | What | Gate |
|---|---|---|
| Unit | Mapping table, fingerprint invariance, symbol round-trip, webhook verify, `build_holdings_rows` merge (broker qty + replay realized G/L) | test run, exit 0 |
| Unit (regression) | Non-SnapTrade accounts produce byte-identical holdings rows and identical CSV idempotency keys | test run, exit 0 |
| Contract | New endpoint schemas, ownership denial (401/403/404), rate-limit shape | contract test |
| Integration | Sync against a fake SnapTrade server (`httpx.MockTransport`) with a disposable DB: events appended once across 3 runs; holdings equal broker units; `partial` on balances failure | G17 system test |
| Data invariant | After N identical syncs: event count unchanged, `portfolio_holdings` row count unchanged, cash unchanged | G17 |
| Integration | Two concurrent webhook deliveries with the same `webhookId` enqueue exactly one job; a unique-index collision returns `coalesced`, never 5xx | G17 |
| Integration | A sync killed after writing half of a positions/cash batch leaves holdings untouched; the reader ignores the incomplete `sync_run_id` | G17 |
| Integration | Outbound IST in window 1 and inbound IST in window 2 produce zero unpaired warnings (`prior_events` supplied) | G17 |
| Unit (regression) | `enqueue_snaptrade_sync` never writes to `company_refresh_requests`; a `running` job yields `coalesced` | test run, exit 0 |
| Contract | Revoke clears `user_secret_ciphertext` in the same transaction; Personal mode refuses to start with no owner id; every webhook rejection returns 200 with a metric | contract test |
| Unit (regression) | `snaptrade-python-sdk` and `aiohttp` stay out of `requirements.txt`; the signer still reproduces the five golden vectors after any `httpx` bump | test run, exit 0 |
| Integration | A masked account number never produces a `duplicate_account` warning; an unmasked one does | G17 |
| Integration | An account with `holdings_unavailable` keeps replay-derived holdings and never writes an empty positions batch | G17 |
| Browser | Connect modal, expiry/regenerate, `partial` badge, warning list, disconnect | G6 |
| Security | `g18_security_audit.sh` | G18 |
| Stack | `g5_frontend_stack.sh` on changed frontend files | G5 |

### 19.3 Sandbox verification still required

These cannot be proven without SnapTrade credentials, and each one can change a
concrete line of code. They are the only remaining unknowns; everything else is
either decided above or proven by the POC.

1. **`amount` sign convention per type.** The mapping applies an explicit sign to
   `abs(amount)`, so output is stable; sandbox confirms the *result* is correct
   for `FEE`/`TAX`/`INTEREST`, which are not symmetric with `BUY`/`SELL`.
2. **`cost_basis` semantics per brokerage.** The SDK documents
   `average_purchase_price` as "cost basis per share" and `cost_basis` as
   per-unit; the heuristic flags a total-cost-shaped value. Confirm on at least
   one real account.
3. **`priced_in` nullability.** It is typed nullable. The adapter rejects the
   activity as `missing_currency`; sandbox confirms how often that fires in
   practice and whether a different field carries the currency when it does.
4. **`pagination.total` stability within one cached day.** The loop terminates on
   `total`; confirm it does not move mid-loop as transactions arrive.
5. **`holdings_unavailable` in practice.** Which brokerages set it, and whether
   `data_freshness` distinguishes a cached payload from a fresh one.
6. **`sync_status.transactions.first_transaction_date` availability.** It is the
   backfill floor; confirm it is populated once `initial_sync_completed` is true
   for the brokerages in scope.
7. **First-sync latency** after `ACCOUNT_TRANSACTIONS_INITIAL_UPDATE`, to confirm
   the 60-second deterministic backstop in §5 is long enough.
8. **`POST /snapTrade/login` round trip.** Confirm `customRedirect` is honoured
   for a top-level redirect, that the portal appends exactly
   `?status=SUCCESS&connection_id=…` (or `ERROR`/`ABANDONED`), and that the
   configured `SNAPTRADE_REDIRECT_URI` is not rewritten. There is no
   `redirectURI` body parameter to confirm.
9. **Webhook field values.** Confirm on a live delivery that `clientId` equals
   `SNAPTRADE_CLIENT_ID` — the docs call it "identifier for the partner
   application", which is not a guarantee of equality — and that
   `eventTimestamp` is UTC ISO-8601 with microseconds. Field *names* for the
   API-key schema come from the vendor's per-event examples; the `oauth_v1`
   names are pinned by the SDK type. The API-key schema is the one that applies
   (PR-19), so an `oauth_v1` delivery is a signal to re-read this item, not the
   expected case.

Until 1-9 are measured, the corresponding rows in §7.3, §8.6 and §9.3 are
**documented-by-vendor but not sandbox-observed**, recorded in §21, not verified
behaviour.

---

## 20. Rollout

| Step | Gate |
|---|---|
| 1. Schema + uniqueness constraint | Migration applied to a disposable DB; duplicate report empty |
| 2. Adapter + mapping, `SNAPTRADE_ENABLED=False` | Unit + POC parity tests green |
| 3. Sync job + projections, flag off | Integration tests; non-SnapTrade regression suite unchanged |
| 4. Webhook endpoint, flag off | Signature/replay tests; endpoint returns 404 when flag off |
| 5. Personal mode, owner-only, flag on for one user | Sandbox end-to-end: connect → initial sync → holdings match → snapshot |
| 6. Frontend | G6 browser evidence |
| 7. Commercial mode | KYC approved, encrypted secrets, multi-user isolation test |

Flag names follow the existing pattern
([`config.py:73-147`](../config.py)); the shipped `Settings` fields are:

```
SNAPTRADE_ENABLED: bool = False
SNAPTRADE_MODE: str = "personal"                      # "personal" | "commercial"
SNAPTRADE_CLIENT_ID: str | None = None                # required when enabled
SNAPTRADE_KEY: str | None = None                      # consumer key (alias: SNAPTRADE_CONSUMER_KEY)
SNAPTRADE_CONSUMER_KEY_PREVIOUS: str | None = None    # rotation only
SNAPTRADE_CONSUMER_KEY_PREVIOUS_EXPIRES_AT: datetime | None = None
SNAPTRADE_PERSONAL_OWNER_USER_ID: int | None = None   # required in personal mode
SNAPTRADE_API_BASE: str = "https://api.snaptrade.com"
SNAPTRADE_REDIRECT_URI: str = "http://localhost:8001/portfolio/snaptrade/callback"
SNAPTRADE_WEBHOOK_TOLERANCE_SECONDS: int = 300
SNAPTRADE_HTTP_TIMEOUT_SECONDS: float = 60.0
SNAPTRADE_MAX_RETRIES: int = 4
SNAPTRADE_SYNC_OVERLAP_DAYS: int = 7
SNAPTRADE_PAGE_LIMIT: int = 1000                      # vendor max
SNAPTRADE_MAX_PAGES: int = 50                         # page cap -> status=partial
SNAPTRADE_ALLOW_PAPER_ACCOUNTS: bool = False          # sandbox verification sets true
SNAPTRADE_SYNC_INTERVAL_HOURS: int = 6
SNAPTRADE_DEGRADED_SYNC_INTERVAL_HOURS: int = 24
SNAPTRADE_INITIAL_SYNC_DELAY_SECONDS: int = 60
```

`SNAPTRADE_CLIENT_ID`, `SNAPTRADE_KEY` / `SNAPTRADE_CONSUMER_KEY`,
`SNAPTRADE_CONSUMER_KEY_PREVIOUS` (optional, rotation only) and (Phase 2)
`SNAPTRADE_CREDENTIAL_ENCRYPTION_KEY` come from the environment with **no
defaults**. The two key names are the same secret under either label; the
`snaptrade_consumer_key` property returns whichever is set.

Rollback for steps 2-5 is `SNAPTRADE_ENABLED=False`: sync jobs stop
being enqueued, endpoints 404, and existing `portfolio_holdings` rows remain
serving. No data is lost, because the tables are additive and events are
immutable.

---

## 21. Assumptions

Each of these is believed but **not verified** against a live account. If one is
wrong, the cited consequence follows. Items that were open questions in the first
draft are no longer here — they are resolved in §22.

| # | Assumption | If wrong |
|---|---|---|
| A-1 | `Activity.date` is ISO-8601 with a UTC offset | Date parsing fails; the sync run fails loudly rather than mis-dating |
| A-2 | `amount` sign varies by brokerage but is consistently signed within one brokerage | Sign normalisation is applied to `abs()`, so mapped output is stable; only sandbox confirms the *direction* is right per type (§19.3 item 1) |
| A-3 | `cost_basis` (per-unit) / `average_purchase_price` (per-share) semantics hold across brokerages | Positions inflated by unit count; the heuristic flags it, but a silent wrong cost is possible |
| A-4 | `priced_in` is non-null for every cash-bearing activity | Activity rejected as `missing_currency`; no wrong number is written, but rows are skipped (§19.3 item 3) |
| A-5 | Sandbox is available on non-production keys | No end-to-end verification before production; §19.3 items stay unverified |
| A-6 | `pagination.total` is stable within one fetch | The loop could re-fetch rows; still idempotent, but the run's page count varies |
| A-7 | `units` is present on every activity (the SDK types it as required) | Non-trade activities carry `"0"`; if a brokerage omits it the mapper raises rather than inventing a quantity |
| A-8 | One SnapTrade account maps 1:1 to one `portfolio_accounts` row | A shared/sub-account structure would need a mapping table change |
| A-9 | `MoneyMovement` is the right internal type for contributions | Net deposits read only `MoneyMovement`/`BonusPayment` ([§2.5](#25-cash-is-read-from-the-frozen-table)); a different type silently zeroes net deposits |
| A-10 | Direct `httpx` reproduces every required behaviour (auth headers, signing, pagination) | The `SnapTradeClient` seam (§4) allows swapping in the SDK without redesign; the signer is already pinned by golden vectors |
| A-11 | The portal accepts `customRedirect` and appends only `?status=…&connection_id=…` | The signed `state` in the URL query is still returned with the redirect, so the callback verification works; if the portal strips the whole query, `state` must move to a server-side nonce store (§19.3 item 8) |
| A-12 | the webhook `clientId` (API-key schema) equals `SNAPTRADE_CLIENT_ID` | A cross-app HMAC could enqueue work; §19.3 item 9 makes confirming this a pre-go-live item. In Personal mode the additional `userId` owner check still blocks it |
| A-13 | `sync_status.transactions.first_transaction_date` is populated once `initial_sync_completed` is true | The backfill loop has no floor; it falls back to unbounded paging bounded only by `pagination.total` and the page cap |

---

## 22. Decisions and open questions

`D-n` items in §1 are the load-bearing architectural decisions. `R-n` items
below were open in an earlier draft and are **resolved** — either because the
codebase forced the answer, or because evidence in this pass settled it. There
are **no open `Q-n` items left**: every question that was open has been decided
with evidence, and the remaining unknowns are enumerated as sandbox items in
§19.3 and assumptions in §21, not as undecided design.

### 22.1 Resolved

| ID | Question | Decision | Why the codebase/evidence decides it |
|---|---|---|---|
| R-1 | New sync-history table or reuse `portfolio_import_history`? | New `portfolio_sync_runs` (§6.5) | The existing table's status CHECK has no `partial` value and its CSV-shaped columns would be lies ([`scripts/restore_all_constraints.sql:308-333`](../scripts/restore_all_constraints.sql)) |
| R-2 | Where does the authority flag live? | `portfolio_broker_accounts.position_authority` (§6.2) | The flag is meaningless without a broker row; no change to the shared `portfolio_accounts` table |
| R-3 | Cash read path | One helper in `get_cash_balance`, consulted by both snapshot branches (§9.2) | Two cash definitions would disagree the moment `ENABLE_EVENT_REPLAY_SNAPSHOTS` is flipped. Implemented as `get_broker_cash_as_of`: the overview path returns it, `build_snapshot_from_replay` overrides `cash_balance`/`total_value` with it, and a `None` result leaves replay-derived cash untouched |
| R-4 | CDR detection from SnapTrade | None: `exchange_override=None`; event-derived overrides stay canonical (§10) | `is_cdr` is unverified; inventing a classification would poison the provider-boundary symbol round-trip |
| R-5 | Initial-sync trigger | Delayed job at connect + webhook fast path, coalesced by one `dedupe_key` (§5) | Webhook-only depends on delivery; immediate-only polls a history that is not ready |
| R-6 | Short positions and options | Reject loudly with a warning (§7.4, §8.5) | `portfolio_holdings` has no short/contract model; the snapshot job already raises on negative quantity |
| R-7 | Cross-window IST pairing | Pass `prior_events` to `reconcile_transfers` (§7.5) | The real function pairs across imports only when prior events are supplied; the POC proves the difference |
| R-8 | Which positions/cash batch is current | Newest batch of a `completed`/`partial` `sync_run_id` (§6.3, §6.4) | `as_of` alone cannot distinguish a complete batch from a half-written one |
| R-9 | HTTP status for rejected webhooks | `200` + log + metric for every rejection (§15.2) | Non-2xx makes the provider retry a delivery that can never become valid |
| R-10 | SDK vs direct HTTP (was Q-1) | **Direct `httpx`**; no vendor SDK (§4) | SDK adds unpinned `aiohttp` (proven absent and proven required), ships weekly, and its `TypedDict`s are not runtime validation; the signer is pinned by five vendor golden vectors |
| R-11 | Historical backfill depth (was Q-8) | **First run omits `startDate`/`endDate`**; floor from `first_transaction_date`; terminate on `pagination.total`; `partial`+resume at the page cap (§7.2, §13) | `startDate`/`endDate` are optional in the shipped endpoint, so neither "account opening" nor "24 months" is needed |
| R-12 | A brokerage already imported via CSV (was Q-9) | **Always create the SnapTrade row**; detect duplicates by every stable signal; warn, never merge (§5.4) | Two identity schemes on one event stream double-count and cannot be deduplicated afterwards |
| R-13 | Webhook key rotation (was Q-10) | **Ordered keyring with expiry**, window ≥ 210 min (default 24 h); coordinated deploy (§12.1) | The vendor documents no overlap window, and its retry schedule reaches 210 min; a keyring removes the forgery gap without assuming vendor support |
| R-14 | Which webhook schema applies (PR-19) | **API-key schema is primary**; `oauth_v1` accepted and normalised to it; an unknown `schemaVersion` is rejected with a metric (§12.2, §15.2) | Both phases authenticate with API keys, and the vendor states API-key integrations receive the API-key schema while only OAuth applications receive `oauth_v1`. The SDK ships only the OAuth type, so it cannot decide this |
| R-15 | Which account endpoints exist in the live API (PR-20) | **Live routes only**: `/accounts/all`, `/accounts/{id}/details`, `/accounts/{id}/positions/all`, `/accounts/{id}/balances`, `/accounts/{id}/transactions`; `/accounts`, `/accounts/{id}`, `/positions`, `/holdings` are retired (410 Gone) | Proven against the live sandbox: the legacy routes return `410 Gone`, not a deprecation warning. The design is written against the routes that answer |
| R-16 | Paper (sandbox) accounts | **Skipped in production, always**; non-production opt-in `SNAPTRADE_ALLOW_PAPER_ACCOUNTS` (default `false`) | The sandbox returns `is_paper=true` only, so a live sandbox proof without the opt-in is impossible; production must still never mix simulated positions |
| R-17 | What survives a reconnect (re-link) | **Accounts are durable, connections are replaceable**: durable key in `account_external_id`, identity-based lookup, in-place rebind of `portfolio_broker_accounts`, event fingerprint on the persisted identity, old connection `superseded` (§5.3, §11.2) | The live sandbox regenerated `Account.id` when the authorization was revoked and re-added; keying any of the three stores on it duplicated the account and re-imported history. The institution id survived |

### 22.2 Former open questions — final answers

- **Q-1 → R-10.** Direct HTTP. The adapter seam is unchanged, so this is
  reversible: swapping in the SDK later would not change any caller.
- **Q-8 → R-11.** No arbitrary window. The `startDate` parameter being optional
  in the shipped endpoint is the fact that makes both candidate answers
  unnecessary.
- **Q-9 → R-12.** No merge. Duplicate detection is advisory and cross-path, and
  the masked-number case is explicitly excluded so the warning is trustworthy.
- **Q-10 → R-13.** Dual-key accept with expiry. Rotation is still a coordinated
  deploy, because no vendor overlap is documented — the keyring makes the deploy
  safe, it does not make it unnecessary.

---

## 23. Out of scope

- Options, futures, short selling, margin balances (§22.1 R-6).
- Real-time quotes — the design explicitly relies on this repository's own price
  data, consistent with SnapTrade's own recommendation.
- Crypto accounts.
- Writing `position_state_checkpoint` events (§1, D-3).
- Two-way sync (editing a transaction here and pushing to the broker).
- Mobile client changes beyond consuming the same endpoints.
- Rewriting `portfolio_holdings` to a multi-source model.

---

## 24. Production-readiness review

This section is the critique pass. Each finding is either fixed in the sections
above or explicitly left open with an owner and a reason. Severity is about
what happens **after** the integration is live, not about design elegance.

### 24.1 Findings and dispositions

| ID | Sev | Finding (evidence) | Disposition |
|---|---|---|---|
| PR-1 | **Critical** | `SchedulerRepository.enqueue_job` writes a "running job" follow-up into `company_refresh_requests` using `company_id = resource_id`, and swallows the insert error ([`scheduler_repository.py:160-172`](../infrastructure/repositories/scheduler_repository.py), [`restore_all_constraints.sql:1460-1468`](../scripts/restore_all_constraints.sql)). A sync resource id is a broker-account id, which can collide with a real company and trigger a wrong company refresh. | §13: dedicated `enqueue_snaptrade_sync`; `running` → `coalesced`, no follow-up row; unique violation → `coalesced`. §19.2 regression check. |
| PR-2 | High | "`newest `as_of` batch`" was not a batch: positions/cash rows had no run id, so a reader could see a half-written snapshot ([§6.3](#63-portfolio_broker_positions), [§6.4](#64-portfolio_broker_cash)). | Added `sync_run_id`, per-batch unique indexes, and a completed-run read rule. §19.2 kill-mid-batch test. |
| PR-3 | High | Webhook replay protection relied on a PK check with no stated insert ordering, and the public endpoint had no rate limit ([§6.6](#66-portfolio_webhook_deliveries), [§15](#15-api-contracts)). | Insert-first `ON CONFLICT DO NOTHING` before enqueue; 60/min DoS floor; all rejections return 200 with a metric. §19.2 concurrent-delivery test. |
| PR-4 | High | Six "open" questions were already implemented in the data model and flow — a reviewer could not tell what was still undecided. | §22 split into resolved `R-1…R-9`; the remaining `Q-1, Q-8, Q-9, Q-10` were then resolved with evidence as `R-10…R-13`. No open questions remain. |
| PR-5 | High | Rolling 7-day windows split IST legs, but step F copied the CSV call `reconcile_transfers(new_events)` ([§7.5](#75-steps-mirroring-the-csv-path-exactly)). | Pass `prior_events`; POC proves the real function behaves differently with/without it (161/161). §19.2 cross-window test. |
| PR-6 | Medium | Redaction claim was wrong: `user_secret` is already masked by the `secret` token, while `consumer_key` and `client_id` are not, and `client_id` cannot be matched as a token because `_` is a separator ([`debug_trace.py:103-124`](../shared/debug_trace.py), [`:257-272`](../shared/debug_trace.py)). | §18 now names the exact substring-list change. |
| PR-7 | Medium | A revoked Commercial connection kept `user_secret_ciphertext` forever. | §18: clear the ciphertext in the same transaction as `status='revoked'`. §19.2 contract check. |
| PR-8 | Medium | Personal-mode owner assertion existed in §4 but the owner config was missing from the rollout config block, so a deployment could start without it. | §20 adds `SNAPTRADE_PERSONAL_OWNER_USER_ID`; §18 requires fail-closed startup. |
| PR-9 | Medium | A bounded page loop would silently truncate a large first sync. | §13: persist `activities_page_offset`, mark `partial` with `pagination_incomplete`, resume next run. |
| PR-10 | Medium | `as_of` is a timestamptz but cash is read as of a date; per-currency FX conversion was described but not specified. | §9.2: `as_of::date <= target_date`, newest completed run, per-row `fx_service.get_rate` mirroring [`portfolio_repository.py:1196-1204`](../infrastructure/repositories/portfolio_repository.py). |
| PR-11 | Medium | No runbook or alerting: a `degraded` account, a stalled sync or a wrong-company refresh could persist unnoticed. | §24.2 metrics and §24.3 runbook added. |
| PR-12 | Low | Evidence cited `tests/test_portfolio_snapshots.py:65` for the positive-quantity SELL case; the assertion is at lines 70-71. | §7.3 cites the real function and the correct test lines; POC calls `_classify_lot_action` directly. |
| PR-13 | Medium | Connecting a brokerage already imported through CSV can double-count holdings. | Resolved as R-12 (§5.4): always create the SnapTrade row, detect duplicates by every stable signal, warn and never merge. |
| PR-14 | Medium | `redirectURI`/`customRedirect` round trip and webhook field casing are unverified. | Resolved in part: the login endpoint takes no `redirectURI` (§5.1), the portal appends only `?status=…`, the webhook field names come from the SDK type (§15.2). The remaining round-trip details are A-11 and §19.3 items 8-9, with a stated fallback. |
| PR-15 | **High** | The design targeted `GET /accounts/{accountId}/activities`, which is deprecated in the shipped SDK and returns a different row shape (`AccountUniversalActivity`: `trade_date`, `settlement_date`, top-level `currency`, `exchange.suffix`) with no `pagination.total`. Every mapping row, the identity slot table and A-4 depended on that obsolete shape. | §7.1 rewritten against `GET /accounts/{accountId}/transactions` and `Activity`; §7.2, §7.3, §8.7, §10.2, §11.2, §13 and §15.2 updated; A-4 removed; POC fixtures rewritten, 161/161. |
| PR-16 | **High** | "SDK vs direct HTTP" was left as an owner decision while the SDK's only unmet dependency (`aiohttp`) was neither pinned nor proven required, and the request-signature algorithm was unverified. | Resolved as R-10 (§4): direct `httpx`, signer pinned by five vendor golden vectors, `aiohttp` absence asserted in the POC. |
| PR-17 | Medium | Backfill depth and CSV-duplicate handling were deferred to owner decisions that the shipped API had already answered. | Resolved as R-11 (§7.2) and R-12 (§5.4), each with POC coverage. |
| PR-18 | Medium | Webhook rotation assumed a dual-key window without naming the retry horizon, and did not address that a retried body is rejected by the replay window. | Resolved as R-13 (§12.1): keyring with 24 h default (≥ 210 min), and the retry/replay interaction is asserted so retries are never load-bearing. |
| PR-19 | **High** | The webhook contract was modelled on `OAuthWebhookBase` — the only webhook type the SDK ships — but both phases authenticate with API keys, and the vendor sends API-key integrations a different schema: `clientId` + `brokerageAuthorizationId`, **no `schemaVersion`**. A model pinned to `schemaVersion: "oauth_v1"` would reject every real delivery while still returning `200`, so only the 6-hour poll would ever sync. §12.2 also omitted `ACCOUNT_REMOVED`, `USER_REGISTERED` and `TRADE_DETECTION`. | §12.2 rewritten against the API-key schema, with `oauth_v1` accepted and normalised as a forward-compatible fallback; §15.2 resolves both to one model; §19.3 item 9 confirms `clientId`; the POC asserts API-key normalisation, `oauth_v1` normalisation and unknown-schema rejection (161/161). |
| PR-20 | **High** | Four account routes the design depended on are retired in the live API: `/accounts`, `/accounts/{id}`, `/positions` and `/holdings` answer `410 Gone`. A design written against them cannot sync at all. | Resolved as R-15: §7.1 targets the live routes only (`/accounts/all`, `/accounts/{id}/details`, `/accounts/{id}/positions/all`, `/accounts/{id}/balances`, `/accounts/{id}/transactions`). The revoke path also moved: `DELETE /authorizations/{id}` is gone, `DELETE /connection/{id}` is the live endpoint and is asynchronous (§24.4 D-6). |

**Not raised as a finding:** SnapTrade `SPLIT` activities. The market-data
splits reconciler already writes `split` events; mapping them again would
double-apply. This was verified in §7.4 and is deliberately excluded.

### 24.2 Observability (required before flag-on)

Emit these with labels `broker_account_id` (never an account number or secret):

| Signal | Type | Purpose |
|---|---|---|
| `snaptrade_sync_duration_seconds` | histogram, by status | Detect a sync that never finishes |
| `snaptrade_sync_failures_total` | counter, by reason (`429`, `5xx`, `company_resolution`, `pagination_incomplete`) | Separate provider outage from mapping bugs |
| `snaptrade_rate_limit_wait_seconds` | gauge | Show whether per-account pacing is adequate |
| `snaptrade_webhook_rejections_total` | counter, by reason (`signature_mismatch`, `outside_replay_window`, `duplicate`, `client_mismatch`, `unsupported_schema`) | Detect a stale consumer key or a replay attack |
| `snaptrade_webhook_schema_total` | counter, by `schema` (`apikey`/`oauth_v1`) | `apikey` is the expected label; a sustained `oauth_v1` means the vendor switched schemas — a planned-migration alarm, not an error |
| `snaptrade_webhook_to_sync_lag_seconds` | histogram | Prove the webhook fast path is actually used |
| `snaptrade_stale_accounts` | gauge | Accounts with `degraded` status or `stale_upstream=true` |
| `snaptrade_unpaired_transfers_total` | counter | Catch a missing `prior_events` regression |
| `snaptrade_unsupported_activities_total` | counter, by type | Drive the mapping backlog |
| `snaptrade_unsupported_webhook_events_total` | counter, by `eventType` | Make `TRADE_DETECTION`/`USER_REGISTERED`/future types visible instead of silent |
| `snaptrade_duplicate_accounts_total` | counter | Detect a user connecting a brokerage already imported via CSV (R-12) |
| `snaptrade_holdings_unavailable_accounts` | gauge | Accounts where the brokerage does not expose positions (§8.5) |
| `snaptrade_webhook_key_label` | gauge/label | Which key verified the last delivery (`current`/`previous`); a sustained `previous` means rotation is incomplete |

Alerts: any `failed` run older than 15 minutes; any account stale for more than
24 hours; webhook rejection rate above 5% over 15 minutes; two consecutive runs
with a holdings/replay mismatch; any `pagination_incomplete` warning.

### 24.3 Runbook

1. Flag off (`SNAPTRADE_ENABLED=False`) is the first stop — syncs stop
   enqueueing and endpoints 404 while existing holdings keep serving.
2. Read the last `portfolio_sync_runs` row for the `broker_account_id`: `status`,
   `window_start`, `window_end`, `activities_page_offset`, `error_message`.
3. Read the run's `warnings` and `unsupported_types` through the status endpoint
   before touching data; most "missing position" reports are a skipped
   instrument, not a lost event.
4. Compare the newest **completed** `portfolio_broker_positions` batch with
   `portfolio_holdings`. A mismatch means either `position_authority=false` or
   the projection guard was bypassed; do not "fix" it by deleting events.
5. If event counts duplicate, verify `uq_portfolio_events_idempotency` still
   exists and that the adapter's keys still use the `snaptrade_` prefix.
6. A webhook that returns 200 but creates no run is either a duplicate
   (check `portfolio_webhook_deliveries`) or a coalesced job (check `jobs`).
7. On revoke, confirm `user_secret_ciphertext IS NULL` and no pending/running
   sync job remains for the connection's accounts.
8. **Rotating the consumer key** (R-13): set
   `SNAPTRADE_CONSUMER_KEY_PREVIOUS` to the outgoing key and
   `SNAPTRADE_CONSUMER_KEY_PREVIOUS_EXPIRES_AT` to at least 210 minutes ahead
   (24 h is the default), deploy with the new `SNAPTRADE_CONSUMER_KEY`, watch
   `snaptrade_webhook_key_label`, then after expiry re-deploy without the
   previous key. Rejections with `signature_mismatch` during the window mean the
   previous key was not set correctly.
9. **A `duplicate_account` warning** (R-12) means the user imported the same
   brokerage via CSV. Confirm with the query in §17 and let the user retire one;
   never delete the CSV account automatically — its events are the only history
   for that period.
10. **`holdings_unavailable`** on an account (§8.5) is not an error: the brokerage
    does not expose positions. Confirm `position_authority=false` and do not
    treat the empty positions batch as a liquidation.

### 24.4 Findings from live verification (D-series)

These were found by running the integration against the live SnapTrade sandbox
and the real local stack, not by reading the SDK. Each is fixed in the code cited.

| ID | Finding (live evidence) | Disposition |
|---|---|---|
| D-1 | Legacy account routes are dead: `/accounts`, `/accounts/{id}`, `/positions`, `/holdings` → `410 Gone`. | Live routes only (R-15, PR-20). |
| D-2 | `clientId` is **not** the value sent to `/snapTrade/login`; the vendor accepted signed requests without it on `/accounts/all`, but the login response echoed `PERS-…` while `SNAPTRADE_CLIENT_ID` is a UUID. | Signer signs the path and timestamp only; webhook `clientId` equality is therefore **not** asserted against the login echo (it is checked when present, see §15.2). Recorded as a §19.3 sandbox item. |
| D-3 | `/accounts/{id}/details` can omit `institution_account_id` on a later read, and transactions carry `priced_in` rather than a top-level currency; a missing `priced_in` must be `missing_currency`, never a defaulted CAD. | Currency falls back to `portfolio_accounts.currency` for replay only; the adapter rejects the row as `missing_currency` when the vendor omits it (§7.3). |
| D-4 | The webhook `payload_hash` must hash the **wire** body. Hashing the enriched/normalised object makes a legitimate retry look like a new delivery. | Fixed: hash is computed before `_normalised` enrichment. |
| D-5 | `/portfolio/transactions` and `/portfolio/accounts/{id}/transactions` read `portfolio_transactions`, which the event-sourced path leaves empty, so SnapTrade activity history is not visible through those endpoints. | Pre-existing systemic gap (CSV behaves the same); out of scope for this integration, recorded so it is not mistaken for a sync defect. |
| D-6 | `DELETE /authorizations/{id}` → `410 Gone`; the live endpoint is `DELETE /connection/{id}` and it is **asynchronous** (200 = queued, completion via `CONNECTION_DELETED`). An unknown id returns `405`. | Revoke calls the live endpoint, reports `vendor_revoked` honestly for the queued outcome, and the webhook handler treats `CONNECTION_DELETED` as confirmation (§5 step 6, §12.2). |
| D-7 | A reconnect regenerates `Account.id` (`b1917551…` → `e0e2fb30…`; `8995e5a3…` → `0403525f…`) while `institution_account_id` stays `SANDBOX-001`/`SANDBOX-002`. The pre-fix code created a second `portfolio_accounts` row and re-imported history. | Fixed by R-17 (§5.3, §11.2, §17 step 5): durable key, in-place rebind, event fingerprint from the persisted identity. |
| D-8 | The sandbox returns a **relative** activity dataset anchored to the connection's creation, so a re-link shifts dates (`SELL TSLA 2026-12-03` → `2026-12-04`). | Sandbox artefact, not an application defect: different content legitimately appends, identical content (same dates/amounts) appends zero on replay — asserted live on a second sync of the same connection. |
| D-9 | The portal **reuses an existing active authorization** for a broker instead of creating a second one, so a "connect again" is an idempotent re-link. | Mapping dedupes by durable key and the callback returns the same portfolio account ids; the `superseded` branch applies when two live authorizations coexist and is covered by the POC (no sandbox route creates that state). |

### 24.5 Final re-verification after the last code change

The API (`:8011`) and scheduler worker were restarted on the final tree and
driven against the same SnapTrade sandbox and local Postgres/PostgREST stack.
No mocks were used for this pass.

| Check | Result |
|---|---|
| `python scripts/poc/snaptrade_mapping_poc.py` | **161/161**, exit 0 |
| `python -m pytest tests/test_snaptrade_*.py -q` | **73 passed**, exit 0 |
| `python -m pytest tests/test_snaptrade_*.py tests/test_portfolio_snapshots.py tests/test_snapshot_job_integrity_tracing.py tests/test_snapshot_run_observability.py -q` | **157 passed**, exit 0 |
| `python -m pytest tests/test_replay_engine.py -q` | **59 passed**, exit 0 |
| `python -m pytest tests/test_scheduler_worker.py tests/test_scheduler_integration.py -q` | **26 passed, 8 skipped**, exit 0 (worker handler assertion widened to the 10 real handlers) |
| Live HTTP smoke: connections, dashboard, overview, all holdings, per-account holdings, manual sync | All 200; connection 6 `active`/5 `revoked`; `net_worth=171554.8639`, `total_value=213864.3228`, `cash_balance=42309.4589`; sync runs 18–21 `completed`, `events_appended=0` on both accounts |
| Live DB check of the R-3 seam | Broker cash `25000.00` (account 18) and `12500.00` (account 19) through both the overview helper and the replay seam; unmapped CSV account 13 → `None` |
| Live sandbox scenario matrix (§24.6) | **123 checks, 0 failed**, exit 0 |

The overview/dashboard numbers are unchanged from the pre-change baseline, and
an unchanged sandbox dataset appends zero events on every repeated sync.

### 24.6 Live sandbox scenario matrix

`snaptrade_matrix.py` (kept outside the repo as a run artifact) drives the
running FastAPI app on `:8011`, the real PostgREST database on `:54321` and the
real SnapTrade sandbox API. It does **not** mock the vendor, the app or the
database. Every request below was executed and its response and persisted
effect asserted; the run ended with **0 failed checks**.

| Section | Scenarios |
|---|---|
| A. Inventory | active + revoked connections coexist; two sandbox accounts mapped; both `is_paper=true` |
| B. Auth | no token → 401; malformed token → 401; non-owner list → `200` with zero rows; non-owner connect → 403; no-token connect → 401 |
| C. Callback | missing `st` → 400 `missing_state`; malformed → 400; tampered → 400 `state_signature_mismatch`; expired → 400 `state_expired`; browser variants → 302 into the app with codes; vendor `ERROR`/`ABANDONED` → honour `status_code`/`error_code`, no rows; unknown `connection_id` → mapped with a warning; `format=json` wins over a JSON `Accept` header |
| D. Connect | portal `redirect_uri` on the vendor host; session id + expiry; unknown broker → coherent `success:false` (no 5xx); unowned reconnect id → 404; revoked vendor authorization → coherent answer; fourth call in a minute → 429 |
| E. Reconnect | active → portal link; revoked → 409; unknown → 404; non-owner → 403 |
| F. Sync | one run per account; immediate second sync coalesces (`enqueued=0`, `coalesced=2`) and leaves **no orphaned run**; revoked → 409; both runs completed with `events_appended=0` on an unchanged dataset; unknown run → 404; unknown connection → 404; foreign run → 404 (no existence leak) |
| G. Webhook | valid → `ok`; duplicate `webhookId` → `duplicate`; tampered/missing signature → `signature_mismatch`; invalid JSON → `invalid_json`; stale timestamp → `outside_replay_window`; foreign `clientId` → `client_mismatch`; unknown `schemaVersion` → `unsupported_schema`; `oauth_v1` accepted and normalised; unknown event type acknowledged; `TRADE_DETECTION` → `unsupported_event`; `CONNECTION_ADDED` without an id → `ignored` |
| H. Degraded/failure lifecycle | a connection whose upstream authorization vanished → `degraded`; the follow-up run fails with `connection_degraded` without a vendor call; a pre-account vendor failure persists `failed` + the vendor error instead of staying `pending`; `ACCOUNT_REMOVED` archives (never deletes) the broker account; `CONNECTION_DELETED` revokes the connection and keeps history; `DELETE` of an already-revoked link reports `vendor_revoked:false` + `vendor_error` |
| I. Read surfaces | connections list keeps `active` + `revoked`; active connection still lists both accounts with `last_synced_at`; dashboard/overview/holdings all served (158 holdings; `net_worth=171554.86`) |

**Defect found by the matrix and fixed.** The first matrix run left 14 sync
runs in `pending` forever. Cause: when a queued (`pending`) sync job absorbed a
new trigger, `enqueue_snaptrade_sync` also overwrote the job's `sync_run_id`
and reported the caller's run as claimed. The run the job had pointed at was
then executed by nobody and polled by nobody. The design (§13) says a pending
job merges **only** `trigger`/`reason`, and the implementation now does exactly
that: the job keeps the run it was created with, the caller discards its own
run, and the payload update is conditional on `status='pending'` so a job the
worker just claimed is never mutated. Regression tests live in
`tests/test_snaptrade_jobs.py`; the post-fix matrix produced **zero** orphaned
runs (`snaptrade_orphans.py`), and the database's 14 pre-fix orphans were
removed.

**Sandbox limits, stated rather than hidden.**

| Limit | Why | How it is covered |
|---|---|---|
| Portal "Done" click | The vendor portal needs a human click to call the redirect URI | The matrix mints a real signed `st` with the same helper/key the server uses and calls the callback with it. The callback logic under test is the production one; only the human click is bypassed |
| `superseded` status | The sandbox reuses the existing active authorization when the same broker is reconnected, so no route creates two live authorizations for the same accounts | Covered by the reconnect unit tests + the mapping POC (D-9); no live claim is made |
| A real brokerage | No live Wealthsimple login in the sandbox | The user connects their own account after go-live approval; the sandbox proves the same code path |
| Paper-only data | The sandbox's accounts are paper | `SNAPTRADE_ALLOW_PAPER_ACCOUNTS` (non-production opt-in) is what lets the run proceed; every row persists `is_paper=true`, and a staging/production deployment that opts in fails at sync time |

### 24.7 Live sync progress surface

The connections list and the portal return banner answer "what is happening now
and how long is left". The backend reports facts; the client only words them.

**Schema.** Migration `026_snaptrade_sync_progress.sql` adds `phase text` and
`activities_total integer` to `portfolio_sync_runs` (idempotent `IF NOT EXISTS`,
plus a PostgREST schema reload).

**Write path.** `_start_sync_run` sets `phase='starting'` and restarts the run
clock at claim time. `_fetch_activities` reports `(fetched, total)` after every
page through `on_progress`, and `_update_run_progress` persists it
best-effort — a progress write failure must never abort a sync that is making
real vendor calls. Phases advance `activities → positions → events → balances →
finalizing`, and a completed run writes `phase='done'`. A failed run keeps the
incremental counters it already reported instead of zeroing them.

**Read path.** `GET /portfolio/snaptrade/connections` returns, per account,
`sync` (the active run, else the latest terminal one) and
`typical_sync_seconds` — the median duration of that account's last five
successful runs. `GET /portfolio/snaptrade/sync/{id}` exposes `phase` and
`activities_total`.

**Estimate rules (client, `lib/snaptrade-progress.ts`).** No percentage is ever
invented; the number is labelled by its source.

| Source | When | Meaning |
|---|---|---|
| `measured` | the run is paging, the vendor gave a `pagination.total`, and at least one page has landed after 2s | remaining pages ÷ measured pages-per-second |
| `history` | no denominator exists for this window | the account's `typical_sync_seconds` minus elapsed |
| `queued` | the run has not been claimed | the whole typical duration |
| none | no denominator and no history, or the run has already outlived its median | the UI prints the stage only, or "estimating" |

A connection-level total is withheld unless every active account has an
estimate: a partial sum would understate the wait.

**Why `history` exists.** Measured on the live connection: an incremental window
is a single page, so `activities_total == activities_fetched`
(11/11, 3/3, 9/9, 1/1, 0/0) and the rate-based projection is correctly empty —
the vendor total covers the window, not a backlog. Without the historical
fallback the user would never see a remaining time in steady state.

**Live evidence** (`snaptrade_progress_live.py`, `snaptrade_eta_live.py`, real
vendor + real Postgres + real app, no mocks):

- every enqueued run was observed `running` with real phase progression and
  non-zero counters; terminal runs carry `phase='done'`;
- the connections API exposed the active run per account while syncing, and
  `activities_total` was non-null;
- with single-page windows, an estimate was present on every active account and
  its source was `history`; `typical_sync_seconds` refreshed after each run;
- `last_synced_at` advanced only on successful runs.

**Operational findings from the live runs.**

| Finding | Consequence | Mitigation |
|---|---|---|
| Two workers on one queue fail silently | A worker started before the code changed kept the old module and won ~3 of 5 jobs, so runs completed with `phase=NULL` while the disk code was correct | Exactly one worker; verify with `ps`/`task-list` before trusting a progress reading |
| `uvicorn --reload` does not observe `/mnt/c` writes | The API served old routes/fields after edits without any error | Restart the API after backend changes; `--reload` is not a guarantee on a Windows-mounted tree |
| No worker running | Runs sit at `pending` and the UI says "Queued — waiting for a worker" | Honest label; no timeout reaper yet (a run stays queued until a worker appears) |
| A refresh job for another user's authorization | `_run_connection_refresh` creates accounts under the configured owner, so a webhook for a reassigned (test) link would rebind that link's brokerage accounts into the owner's portfolio | `job_handler._connection_owner()` guard refuses with `connection_belongs_to_another_user` and calls no vendor API; a brand-new authorization (no row yet) still proceeds |
| A sync run for a connection outside the owner | `execute_sync_run` fails the run with "outside the configured Personal owner" instead of importing | Fail-closed by design; observed live when the test account's runs executed under the real owner |

**Test-account isolation.** SnapTrade data for a *separate* app user is possible
without commercial mode because the endpoint split is user-scoped, not
owner-scoped: list/sync/revoke filter by the authenticated user's rows, while the
single-owner rule guards the portal hand-off. What is owner-bound is execution:
`execute_sync_run` requires the run's connection to belong to
`SNAPTRADE_PERSONAL_OWNER_USER_ID`, so syncing a test account's link requires
starting the API/worker with that account as owner:

```
SNAPTRADE_PERSONAL_OWNER_USER_ID=<test app user_id> \
  /home/rajesh/venv_stockerpro/bin/python -m uvicorn main:app --port 8001
```

While switched, the real account's runs fail closed (they are refused, never
imported), so the switch is for test sessions only and is reverted for real use.
Moving a connection between users is a `user_id` change on
`portfolio_brokerage_connections` plus the mapped `portfolio_accounts` rows; the
vendor authorization is left untouched, so the moved link keeps working.

**Limits.** A first-ever sync has neither a denominator nor a history, so it
shows stages without a time (honest "estimating"). Sub-second phases are not
separately plotted: the connection figure aggregates per-account estimates, and
a run that has already outlived its median stops projecting rather than
counting down to a permanent "~1s left".


---

## Appendix A — POC results

Command:

```
cd backend
python scripts/poc/snaptrade_mapping_poc.py
```

Result: **161/161 checks passed, exit 0** (`2026-12-09`).
`ruff check scripts/poc/snaptrade_mapping_poc.py` → `All checks passed!`

The POC imports the real functions it validates rather than reimplementing them:

- `ReplayEngine.CASH_ACTIVITY_TYPES`, `HOLDING_ACTIVITY_TYPES`,
  `DEPOSIT_ACTIVITY_TYPES`, and `ReplayEngine.replay_to_date` via a
  two-method `EventStore` stub
- `build_transaction_event_data`, `CANONICAL_TRANSACTION_EVENT_FIELDS`,
  `csv_import_event_key`, `csv_row_fingerprint`
- `_provider_lookup_symbol`
- `_classify_lot_action` (`shared/snapshot_builder.py`)
- `reconcile_transfers` and `pair_key` (`shared/transfer_reconciliation.py`)
- the real `backend/requirements.txt`

It also pins what cannot be imported: the request signer is validated against
five golden vectors **computed by executing the vendor's own
`compute_request_signature` source** from `snaptrade-python-sdk==13.4.13`, and
the payload shapes come from that wheel's generated `type/` models.

Representative assertions:

```
[PASS] REI decomposed into dividend + buy
[PASS] SELL delivered with negative units maps to -2 (not double-negated to +2)
[PASS] SELL delivered with POSITIVE units also maps to -2 (sign comes from the type)
[PASS] transfer carries its value so replay keeps the cost basis (not 0)
[PASS] replay nets 10 buy - 2 sell + 0.5 REI + 5 transfer = 13.5 shares
[PASS] replay keeps the transfer's carried cost basis instead of zeroing it (total=745.20, avg=55.2)
[PASS] replay records the sell's realized gain (got 5.60)
[PASS] replay cash equals the signed activity flows (got 316.35)
[PASS] replay net deposits are contribution - withdrawal (got 750.00)
[PASS] the real lot classifier rejects a SELL with positive quantity[PASS] the two IST legs share the real pair_key (symbol, currency, |qty|)
[PASS] IST legs pair across windows when prior_events are supplied
[PASS] the same leg is unpaired without prior events -- sync must pass prior_events
[PASS] second sync of identical activities appends nothing
[PASS] re-ordered activities yield the same keys
[PASS] a restyled free-text description does not re-key history
[PASS] transaction_id changes on reprocessing do not re-key history
[PASS] changing the internal mapping does not re-key existing history
[PASS] HBND.U.TO stores as HBND.U-TO and round-trips to HBND.U.TO
[PASS] non-restorable suffix .L is stored verbatim, not hyphenated
[PASS] the existing replace-all-dots rule is proven to corrupt HBND.U.TO
[PASS] stored form comes from the formatted symbol, not the MIC exchange code
[PASS] cash-equivalent market value is reported, not dropped silently
[PASS] a short position is rejected loudly, never abs()-clamped into a long
[PASS] a total-cost-shaped cost_basis is flagged instead of trusted
[PASS] a missing priced_in is rejected loudly instead of defaulting to CAD
[PASS] tampered payload rejected
[PASS] the deprecated webhookSecret in the payload is not usable as the HMAC key
[PASS] stale delivery rejected
[PASS] API-key webhook schema normalises without a schemaVersion field
[PASS] oauth_v1 is normalised to the same internal shape (connectionId -> authorization id)
[PASS] an unknown schemaVersion is rejected loudly, not read as the API-key schema
[PASS] broker cash and activity-window cash differ -- reconciled, never merged silently
[PASS] hand-rolled signer reproduces the vendor signature for /accounts/abc-123/transactions
[PASS] an empty body signs as null, matching the vendor
[PASS] the default host contributes no path prefix, so the resource path is signed as-is
[PASS] prepending /api/v1 changes the signed string, so the legacy prefix must not be added
[PASS] the web stack already pins httpx, so direct HTTP adds no new HTTP client
[PASS] aiohttp (the SDK's hard runtime dependency) is not in requirements.txt
[PASS] the first sync omits startDate/endDate: no arbitrary window
[PASS] 50,001 transactions mark the run partial rather than truncating silently
[PASS] a capped run persists the exact offset to resume from
[PASS] deleting and re-adding the connection (new Account.id) keeps the identity
[PASS] a masked account number cannot produce a false duplicate match
[PASS] a delivery signed with the previous key is accepted inside the rotation window
[PASS] the rotation window covers the vendor's full 30/60/120-minute retry schedule
[PASS] a delayed retry of the original body is rejected by the replay window: sync must not rely on retries
[PASS] non_investment_account:DEPOSIT is excluded
[PASS] the durable key is provider-prefixed and normalised
[PASS] a reconnect (new Account.id) yields the same durable portfolio key
[PASS] the persisted identity is the authority, so a details payload that omits it cannot re-key history
[PASS] DEFECT GUARD: keying history on Account.id would re-import every activity after a reconnect
[PASS] keying history on the durable identity makes replay a no-op across reconnects
[PASS] two upstream rows for one institution account collapse into one logical account
[PASS] an explicit (callback) link wins over the currently bound authorization
[PASS] an unscoped sync keeps the bound authorization instead of flip-flopping
[PASS] a rebind moves the existing mapping in place and keeps its cursor
[PASS] a link that lost its last account is superseded
[PASS] a revoked link is never rewritten as superseded
```

**Scope limit:** the POC proves mapping, replay, identity and signature behaviour
plus pure in-repo helper contracts. It does not prove any live SnapTrade
behaviour, any database write, batch atomicity, RLS, or concurrent-sync
behaviour. Those are §19.2 and §19.3.
