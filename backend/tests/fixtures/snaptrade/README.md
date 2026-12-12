# SnapTrade sandbox fixtures

Verbatim responses captured from the live SnapTrade **sandbox** API on
2026-12-07 (UTC). They are committed so the adapter is tested against the
vendor's real payloads rather than an invented shape.

| File | Endpoint |
|---|---|
| `accounts_all.json` | `GET /accounts/all` |
| `authorizations.json` | `GET /authorizations` |
| `INDIVIDUAL_details.json` | `GET /accounts/{id}/details` |
| `INDIVIDUAL_positions_all.json` | `GET /accounts/{id}/positions/all` |
| `INDIVIDUAL_balances.json` | `GET /accounts/{id}/balances` |
| `INDIVIDUAL_transactions_p0.json` | `GET /accounts/{id}/transactions?offset=0&limit=1000` |
| `IRA_details.json` | same, IRA account |
| `IRA_positions_all.json` | same, IRA account |
| `IRA_balances.json` | same, IRA account |
| `IRA_transactions_p0.json` | same, IRA account |
| `reconnect_accounts_all.json` | `GET /accounts/all` after revoke + re-link |
| `reconnect_authorizations.json` | `GET /authorizations` after revoke + re-link |
| `reconnect_INDIVIDUAL_transactions.json` | transactions after re-link |
| `reconnect_IRA_transactions.json` | transactions after re-link |

## Why the `reconnect_*` files exist

The sandbox generates its activity history **relative to the authorization's
creation time**. Revoking and re-linking therefore regenerates the same
activities with every date shifted by the re-link interval, while every amount,
unit count and symbol is unchanged. `reconnect_*` is the after-reconnect copy,
captured on the same day as the first set, and the date shift is a fixed +2
days for both accounts.

That is vendor behaviour, not an adapter defect, and it is exactly why the
adapter keys history on content (including the date) instead of assuming the
vendor will replay identical rows over a new authorization. Within one
authorization the dataset is stable: a second sync appends zero events.

Sandbox data only — no live brokerage account or personal data is included.
