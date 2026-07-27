# Data Intelligence Roadmap — One-Stop Shop + Projections

**Status:** v0.3 · 2026-05-20 — **Built** (F2/F10 MCP deferred by design)
**Owner:** Ronin Data Solutions
**Context:** YogiSoul ads are live. The data layer (F1, F3–F9) is complete and
running in production. Plus a Stripe → AWS EventBridge → SQS pipeline that
wasn't in the original roadmap. This doc now reflects what exists, not what's
planned.

---

## 0. Vision

> Every number a marketer or AI would need to evaluate a Meta campaign should
> be answerable in one place — from raw audience composition all the way to
> projected 365-day LTV.

Two pillars, both delivered:

1. **Ingest** — Meta Insights, creative attribution, cohort retention,
   real-time Stripe conversions via EventBridge.
2. **Project** — cohort LTV curves, CAC-payback forecasts, anomaly detection,
   spend reconciliation, audience overlap.

A third pillar — **Expose via MCP** — remains deferred. See §6.

---

## 1. Current state

Derived from GitNexus route map on 2026-05-20 (4,031 symbols / 7,064 edges /
252 execution flows).

### Routes (58 total)

| Surface | Routes | Files |
|---|---|---|
| Sync engine (GHL → Meta audiences) | `/sync/*` | `services/sync_service.py` |
| Conversions / identity | `/conversions/*`, `/transactions/*` (Stripe ingest: EventBridge → SQS → `services/sqs_conversion_drain.py`) | `routers/conversions.py` |
| Audit reports (AI-analyzed) | `/audit/*` | `routers/audit.py` |
| Geo ROAS heatmap | `/heatmap/*` | `routers/heatmap.py` |
| Multi-account credentials | `/accounts/*` | `routers/accounts.py` |
| **Meta Insights (F1)** | `/performance/*` (6) | `routes/performance_routes.py` |
| **Cohort LTV (F3)** | `/cohorts/*` (5) | `routes/cohort_routes.py` |
| **LTV/CAC forecast (F4)** | `/forecast/{ltv,cac-payback}` | `routes/forecast_routes.py` |
| **Anomaly digest (F6)** | `/anomalies` | `routes/anomaly_routes.py` |
| **Funnel viewer (F7)** | `/funnel/{audiences,account}` | `routes/funnel_routes.py` |
| **Spend reconciler (F8)** | `/reconciler/roas` | `routes/reconciler_routes.py` |
| **Audience overlap (F9)** | `/audiences/overlap` | `routes/overlap_routes.py` |

### Tables (data layer)

`sync_configs · sync_runs · sync_contacts · ad_accounts · audit_reports ·
heatmap_snapshots · stripe_transactions · contact_ltv · matched_conversions ·
contact_identity_map · ad_creatives · adset_audiences · campaign_performance ·
ltv_cohort_snapshots`

### Pipelines wired into the daily scheduler

```
02:00 UTC daily (cron 0 2 * * *):
  1. GHL → Meta audience sync
  2. Meta Insights pull (F1: campaign_performance + ad_creatives + adset_audiences)
  3. Cohort LTV snapshot recompute (F3)
  4. Drain EventBridge → SQS conversion queue → process_conversion
  5. Anomaly detection (F6) → bundled into daily email
  6. Stripe → CAPI fallback poll (backstop for EventBridge gaps)
  → send_combined_sync_email(sync_run, conversion_stats, anomaly_result)
```

**MCP surface:** still none. Deferred per §6.

---

## 2. Gap analysis — closed

| # | Gap | Resolved by |
|---|---|---|
| G1 | Meta Insights data per audience × creative × adset × day | F1 + F1.1 |
| G2 | Creative-level attribution | F5 (creative ↔ audience matrix) |
| G3 | Time-series, not snapshots | F1 daily series in `campaign_performance` |
| G4 | Funnel + cohort join | F3 (cohorts) + F7 (Meta+Stripe funnel) |
| G5 | Budget pacing model | F6 spend-pacing anomaly rule |
| G6 | Audience overlap / saturation | F9 (Jaccard from sync membership) |
| G7 | Machine-readable export of context | Partial — JSON routes cover dashboard + Strategy Advisor; MCP for Claude chat deferred |

---

## 3. Feature roadmap — status

| # | Feature | Status | Notes |
|---|---|---|---|
| F1 | Meta Insights ingester | ✅ Built | + F1.1 adset→audience junction |
| F2 | MCP read tools | ⏸ Deferred | See §6 |
| F3 | Cohort LTV curves | ✅ Built | Mature-member filtering avoids early-cohort bias |
| F4 | LTV/CAC forecast | ✅ Built | Baseline only; Bayesian v2 still deferred |
| F5 | Creative × audience map | ✅ Built | Surfaces multi-audience adset double-counting via `caveats` |
| F6 | Anomaly digest | ✅ Built | Wired into daily email with severity-colored rows |
| F7 | Funnel viewer | ✅ Built (scoped) | See F7 note below |
| F8 | Spend reconciler | ✅ Built | Surfaces unmatched-txn count as data-quality signal |
| F9 | Audience overlap | ✅ Built | Custom audiences only — lookalikes are opaque |
| F10 | MCP write tools | ⏸ Deferred | Blocked on F2 |

**Surfacing pattern (no MCP):** every feature ships as (a) a Postgres
table/view, (b) a JSON API route under `/api/...`, (c) consumable in-process
by the Strategy Advisor.

### F7 scoping note

The original spec called for `impression → click → lead → SQL → buyer →
repeat`. For YogiSoul's actual flow — most conversions happen directly on
website + Stripe with no GHL pipeline stage progression — **lead and SQL
stages don't apply**. The funnel ships as:

- **Per audience:** impression → click → meta_conversions (Meta Insights only)
- **Per account:** impression → click → meta_conversions → matched_stripe_buyers → repeat_buyers

This is complete for direct-purchase businesses. A future business with a
GHL pipeline would need the `ghl_contacts` table + `funnel_event` to add
lead-stage visibility, but that's out of scope here.

---

## 3.5 Post-roadmap work (not in original spec, built anyway)

Substantial infrastructure was added beyond the F1-F9 surface area:

| Addition | Why | Where |
|---|---|---|
| **F1.1 — adset→audience junction** (`AdsetAudience`) | An adset can target multiple audiences; can't be modeled by a single column on `CampaignPerformance` | `services/meta_insights.py:sync_adset_audiences` |
| **Stripe → EventBridge → SQS pipeline** | Real-time conversion processing without exposing a public webhook URL. Decoupled from app uptime — SQS retains 14 days. | `services/sqs_conversion_drain.py`, AWS partner event bus |
| **Webflow head snippet → `client_reference_id` parsing** | Carries `fbclid` + `_fbp` + `utm_*` from ad-click landing all the way to CAPI event. Survives the buy.stripe.com hop. | `services/conversion_tracker.py:parse_client_reference_id` |
| **Stripe address auto-enrichment** | Pulls `customer_details.address` from the Checkout Session into CAPI `user_data` (city/state/zip/country hashed). Lifts EMQ score. | `services/conversion_tracker.py:extract_stripe_address` |
| **GHL address writeback** | When the matched GHL contact is missing city/state/zip but Stripe has them, PUT to GHL so the contact stays in sync. Only fills blanks. | `services/conversion_tracker.py:_sync_address_to_ghl` + `api/ghl_client.py:update_contact` |
| **resend_conversion** | Re-sends an existing CAPI event with refreshed user_data, reusing the original `event_id` so Meta merges instead of double-counting. Used to retroactively boost EMQ on historical sends. | `services/conversion_tracker.py:resend_conversion` |
| **Credential resolver coverage** | 4 paths (webhook signature verify, backfill route BG task, retry route, transaction_sync) now resolve through AWS Secrets via `default_account_id` helper. | `services/credential_resolver.py`, all `routers/conversions.py` endpoints |
| **Test isolation** | Conftest overrides `POSTGRES_DB` (pydantic doesn't bind env to `@property`s — the previous `DATABASE_URL` override silently routed tests to prod). Hard-fails if engine DB name doesn't contain `"test"`. | `backend/tests/conftest.py` |

**Test suite:** 85 passing.

---

## 4. Original build phases — all complete

| Phase | Status |
|---|---|
| **P1** F1 Meta Insights ingester | ✅ Built |
| **P2** F3 Cohort LTV · F5 Creative matrix | ✅ Built |
| **P3** F4 LTV/CAC forecast · F6 Anomaly digest | ✅ Built (F6 now wired to email) |
| **P4** F7 funnel (scoped) → F8 reconciler → F9 overlap | ✅ Built |
| ~~P5~~ F2/F10 MCP | Deferred (§6) |

---

## 5. Open questions (still unresolved)

The five originally listed; two are now moot, three remain.

1. **Attribution window** — what's the canonical Meta → GHL → Stripe window?
   30-day click / 1-day view? Affects F8 (spend reconciler) accuracy.
2. ~~Multi-account in MCP~~ — moot.
3. **Forecast accuracy bar** — what error rate makes F4 useful vs misleading?
   Backtest before exposing projections in dashboard UI.
4. ~~Strategy Advisor handoff schema~~ — moot in spirit (Advisor still in
   plan-stage; schemas can be reviewed when Advisor v1 builds).
5. **Cost ceiling** — Meta Insights API is free but rate-limited; cohort
   recompute can get heavy at scale. Monitor as audience count grows.

### Two new questions surfaced during build

6. **CAPI latency vs cron interval** — current cron is daily (`0 2 * * *`).
   EventBridge events sit in SQS up to 24h before drain. Acceptable for
   low-volume free-class flow; revisit if volume rises (suggested fix:
   separate 15-min drain cron, keep the heavy work daily).
7. **`CampaignPerformance.audience_id` dead column** — the F1.1 junction
   table superseded it. Either drop or populate. Currently unused.

---

## 6. Why MCP is deferred (still applies)

Decided 2026-05-16. MCP is the right *eventual* shape — but it's a channel,
not a feature. Three reasons:

1. **Data first, channels second.** F4 forecasts haven't been backtested yet
   — exposing them via MCP would just let Claude be confidently wrong faster.
2. **Dashboard + JSON routes already serve the operator** without MCP
   install/auth friction.
3. **Strategy Advisor consumes services in-process** anyway.

**Revisit trigger:** when (a) F4 forecasts backtest within an acceptable
error bar AND (b) we want Claude chat or a third-party agent to query
performance without going through the dashboard.

---

## 7. Related docs

- [strategy_advisor_plan.md](./strategy_advisor_plan.md) — consumer of F1/F3/F4
- [AUDIT_BUILD_SPEC.md](./AUDIT_BUILD_SPEC.md) — audit module
- [CONVERSION_TRACKING_BUILD_SPEC.md](./CONVERSION_TRACKING_BUILD_SPEC.md) — Stripe/GHL identity
- [ENRICHMENT_ROADMAP.md](./ENRICHMENT_ROADMAP.md) — contact enrichment context
- [yogisoul_transition_plan.md](./yogisoul_transition_plan.md) — current customer
