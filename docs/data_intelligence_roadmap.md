# Data Intelligence Roadmap — One-Stop Shop + Projections + MCP

**Status:** Draft v0.2 · 2026-05-16 (MCP deferred — see §7)
**Owner:** Ronin Data Solutions
**Context:** YogiSoul ads are live (phase 1–7 complete). The app today is a
context layer for the operator. This roadmap turns it into the context layer
that *also* powers AI-driven decisions inside the app. (MCP exposure to
Claude chat is deferred — F2 and F10 are parked until the data layer is
proven in-app first.)

---

## 0. Vision

> Every number a marketer or AI would need to evaluate a Meta campaign should
> be answerable in one place — from raw audience composition all the way to
> projected 365-day LTV — and it should be addressable as MCP resources so
> Claude chat can reason about it without copy-paste.

Two pillars (v0.2):

1. **Ingest** — pull *back* the performance data we don't yet have (Meta
   Insights, creative-level attribution, cohort retention).
2. **Project** — forecast LTV, CAC payback, audience saturation, budget pacing.

A third pillar — **Expose via MCP** — is deferred. See §7.

---

## 1. Current state (what already exists)

Derived from GitNexus route map + flow analysis on 2026-05-15.

| Surface | Routes | Files |
|---|---|---|
| Sync engine (GHL → Meta audiences) | `/sync/*` | `services/sync_service.py`, `api/meta_client.py` |
| Conversions / identity | `/webhooks/stripe-conversion`, `/conversions/*`, `/transactions/*` | `routers/conversions.py` |
| Audit reports (AI-analyzed) | `/audit/trigger`, `/audit/reports/*` | `routers/audit.py` |
| Geo ROAS heatmap | `/heatmap/generate`, `/heatmap/snapshots/*`, `/heatmap/pdf` | `routers/heatmap.py` |
| Multi-account credentials | `/accounts/*` | `routers/accounts.py` |
| YogiSoul playbook phases | CLI | `scripts/phase{1..7}_*.py` |

**MCP surface today:** none (`gitnexus_tool_map` returned 0 tools — greenfield).

---

## 2. Gap analysis — what blocks "trust AI on campaign decisions"

Today the app stores *inputs and snapshots*. To reason about a campaign, an
AI needs:

| # | Gap | Impact |
|---|---|---|
| G1 | **Meta Insights data** — spend/CPM/CTR/freq/ROAS per audience × creative × adset × day | Critical. Without this, no campaign critique is possible. |
| G2 | **Creative-level attribution** — which video/carousel wins for which audience | Closes the loop on phase 7 creatives. |
| G3 | **Time-series, not snapshots** — daily series for trend/anomaly | Heatmap snapshots are a start; needs to extend everywhere. |
| G4 | **Funnel + cohort join** — impression → lead → buyer → repeat | All inputs exist (Meta + GHL + Stripe); nothing joins them. |
| G5 | **Budget pacing model** | Spot saturation before it eats CAC. |
| G6 | **Audience overlap / saturation** | Lookalikes start eating retargeting pools silently. |
| G7 | **No machine-readable export of context** | AI can only see what operator screenshots. |

---

## 3. Feature roadmap

Ranked by value-per-effort. Each feature gets a dedicated section below.

| # | Feature | Solves | Lift | Phase |
|---|---|---|---|---|
| F1 | Meta Insights ingester | G1, G3 | M | **P1** |
| F2 | ~~MCP server (read tools)~~ | ~~G7~~ | ~~S~~ | **Deferred** |
| F3 | Cohort LTV curves | G4 | M | **P2** |
| F4 | LTV/CAC forecast module | projections | M | **P3** |
| F5 | Creative ↔ audience performance map | G2 | S | **P2** |
| F6 | Anomaly digest (Slack/email) | proactive | S | **P3** |
| F7 | Funnel viewer per audience | G4 | M | **P4** |
| F8 | Spend reconciler (Meta vs Stripe vs GHL) | true ROAS | S | **P4** |
| F9 | Audience overlap / saturation detector | G6 | M | **P4** |
| F10 | ~~MCP write tools~~ | ~~agentic actions~~ | ~~S~~ | **Deferred** |

**Surfacing pattern (no MCP):** every feature ships as (a) a Postgres
table/view, (b) a JSON API route under `/api/...`, and (c) a React view
in the dashboard. Same schemas as v0.1 — MCP was only the third channel
on top of those, so dropping it doesn't move the data layer.

---

## F1 — Meta Insights ingester

**Goal:** nightly pull of Meta Marketing API `/insights` into Postgres so we
own the time series.

**Schema (new tables):**

```
campaign_performance
  id, account_id, campaign_id, adset_id, ad_id, audience_id (nullable),
  date_start, date_stop,
  spend, impressions, reach, frequency, clicks, ctr, cpm, cpc,
  conversions, conversion_value, roas,
  fetched_at

ad_creative
  id, account_id, ad_id, creative_id, name, format (video|carousel|image),
  thumbnail_url, video_id, primary_text, headline,
  asset_hash  -- stable join key across renames
```

**Implementation:**
- New `backend/services/meta_insights.py` with `pull_insights(account_id, since, until)`.
- New scheduler job in `backend/scheduler.py` — runs after the audience sync each night.
- API client extension in `backend/api/meta_client.py`: `get_insights()`,
  `list_ads()`, `list_creatives()`.
- Breakdown dimensions: `age`, `gender`, `region`, `publisher_platform`,
  `device_platform` (separate rows per breakdown).
- Idempotent on (`ad_id`, `date_start`, `breakdown_key`).

**Routes:**
- `GET /performance/campaigns?range=30d`
- `GET /performance/ads/{ad_id}?range=30d`
- `GET /performance/audiences/{audience_id}?range=30d`

**Effort:** 1–2 days.

---

## F2 — MCP server (read-only tools) — **DEFERRED**

> **Status:** Parked 2026-05-16. Revisit after F1+F3+F4 prove value in-app.
> Reasoning: surfacing data through MCP only matters once we trust the
> data. Build the data layer first, expose it second. The original spec
> is kept below for when we resume.

**Goal:** Claude chat can pull context without screenshots.

**Pattern:** stdio MCP server at `backend/mcp_server.py` that imports
`services/*` directly. No HTTP hop, no auth duplication. Built with
`fastmcp` (Python).

Alternative considered: `/mcp` route on existing FastAPI (HTTP transport).
Rejected for v1 because Claude Desktop prefers stdio and we'd need a token
model. Revisit if we want remote MCP access.

**Tools (v1, read-only):**

| Tool | Backed by |
|---|---|
| `list_audiences(account_id)` | `scripts/list_audiences.py:main` |
| `get_audience_stats(audience_id)` | F1 data |
| `get_campaign_performance(campaign_id, range)` | F1 data |
| `get_ad_performance(ad_id, range)` | F1 data |
| `get_heatmap_snapshot(date?)` | `/heatmap/snapshots` |
| `get_audit_report(report_id)` | `/audit/reports/{id}/json` |
| `list_audit_reports(account_id, limit)` | `/audit/reports` |
| `query_transactions(filters)` | `/transactions` |
| `get_unmatched_conversions(account_id)` | `/conversions/unmatched` |
| `get_contact(contact_id)` | new — joins GHL profile + Stripe history |
| `get_ltv_cohort(cohort_month)` | F3 |
| `project_ltv(cohort, horizon_days)` | F4 |

**Resources:**
- `audience://<id>` — definition + last sync stats + 30-day performance
- `campaign://<id>` — config + daily performance series
- `audit://<report_id>` — full AI summary + raw context
- `contact://<id>` — GHL profile + Stripe history + LTV curve
- `account://<id>/dashboard` — top-line numbers (spend, ROAS, audiences, runs)

**Auth model:** MCP server reads from same secret manager / DB as the
FastAPI app. Per-account scoping happens via `account_id` arg.

**Install path:** ship a `claude_desktop_config.json` snippet in the repo,
e.g.:
```json
{
  "mcpServers": {
    "ronin-data": {
      "command": "uv",
      "args": ["run", "python", "-m", "backend.mcp_server"]
    }
  }
}
```

**Effort:** 1 day (skeleton + 3–4 tools); rest grows incrementally.

---

## F3 — Cohort LTV curves

**Goal:** for each cohort (defined by `first_seen_at` month + acquisition
source), produce the LTV curve at 7/30/60/90/180/365 days.

**Data joins:**
- `ghl_contacts.first_seen` (already tracked)
- `transactions.amount` + `transactions.created_at` (already stored)
- `ghl_contacts.source` (utm_source / campaign attribution if present)

**New table:**
```
ltv_cohort_snapshot
  cohort_key,            -- "2026-03|meta:lookalike_t3"
  cohort_size,
  day_offset,            -- 7, 30, 60, 90, 180, 365
  cum_revenue,
  cum_buyers,
  ltv_per_acquired,
  computed_at
```

**Recompute trigger:** daily, plus on-demand via `/cohorts/recompute`.

**Routes:**
- `GET /cohorts` — list
- `GET /cohorts/{key}` — full curve
- `GET /cohorts/compare?keys=a,b,c`

**Effort:** 2–3 days.

---

## F4 — LTV / CAC forecast module

**Goal:** answer "what will this campaign's 365-day LTV be?" from 7-day
signal.

**Two models, start simple:**
1. **Baseline:** scale current cohort's day-7 LTV by the historical
   day-7 → day-365 ratio of the most-similar prior cohort (matched on
   source + audience tier).
2. **Bayesian update (v2):** beta-binomial on buyer probability + log-normal
   on revenue-per-buyer, updated as each cohort matures.

**Outputs:**
- Projected LTV @ 30/90/365 with confidence band
- Projected CAC payback date
- Budget headroom = `(projected_LTV * conv_rate * impressions_per_dollar) - spend`

**Endpoint:** `POST /forecast/ltv { cohort_key, horizon_days }`

**MCP tool:** `project_ltv(cohort, horizon_days)` returns same.

**Effort:** 2–3 days for baseline; v2 deferred.

---

## F5 — Creative ↔ audience performance map

**Goal:** which creative wins for which audience tier.

Needs F1 (Insights w/ breakdown by ad). Output:

```
GET /performance/creative-matrix?range=30d

  rows: creatives (with thumbnail, name)
  cols: audiences (tiered lookalikes, retargeting, cold)
  cell: {spend, conversions, roas, ctr}
```

UI: matrix view in dashboard. MCP: `get_creative_matrix(account_id, range)`.

**Effort:** 1 day (after F1).

---

## F6 — Anomaly digest

**Goal:** daily email/Slack: "Tier 3 lookalike CPL up 38% WoW; frequency on
ad #4187 hit 4.2."

Rules (start with thresholds, not ML):
- CPL up >25% WoW for any active adset
- Frequency >3.5
- ROAS drop >30% WoW
- Spend pacing vs target ±20%
- Audience overlap >30% (needs F9)

Re-uses `services/email_service.py` patterns + new
`services/anomaly_detector.py`.

**Effort:** 1 day (after F1).

---

## F7 — Funnel viewer per audience

**Goal:** impression → click → lead → SQL → buyer → repeat, per audience.

Stages:
- impression / click / CTR — from Meta Insights (F1)
- lead — GHL contact created within attribution window
- SQL — GHL pipeline stage advance
- buyer — first Stripe transaction
- repeat — 2nd+ transaction

New table:
```
funnel_event
  contact_id, audience_id (attribution), stage, occurred_at, value
```

Backfill from existing GHL + Stripe data. Surface as
`GET /funnel/audiences/{audience_id}`.

**Effort:** 2–3 days (mostly attribution logic).

---

## F8 — Spend reconciler

**Goal:** true ROAS = Stripe revenue attributable to Meta spend / Meta spend.

Joins:
- Meta spend per day (F1)
- Stripe revenue per day, filtered to contacts attributed to a Meta campaign

Surface as `GET /reconciler/roas?range=30d&audience_id=...`.

Calls out divergence vs Meta-reported ROAS (Meta over-counts via view-through
and last-click).

**Effort:** 1 day after F7.

---

## F9 — Audience overlap / saturation detector

**Goal:** flag when a lookalike audience overlaps too much with retargeting
or with itself across tiers.

Two methods:
- **Meta's Audience Overlap tool** via Marketing API (if exposed for custom
  audiences) — preferred.
- **DIY:** hash overlap on contact IDs across audience membership tables.

Output: pairwise overlap matrix + alert when overlap × spend > threshold.

**Effort:** 2–3 days.

---

## F10 — MCP write tools (agentic actions) — **DEFERRED**

> **Status:** Parked 2026-05-16, blocked on F2.

After read tools settle and we trust the boundaries, add:

| Tool | Effect |
|---|---|
| `trigger_sync(account_id)` | kicks off `/sync/trigger` |
| `trigger_audit(account_id, window)` | kicks off `/audit/trigger` |
| `recompute_ltv(contact_ids)` | `/transactions/recompute-ltv` |
| `confirm_identity_map(map_id)` | `/conversions/identity-map/{id}/confirm` |
| `regenerate_audit_pdf(report_id)` | `/audit/reports/{id}/regenerate-pdf` |

All write tools require a confirmation prompt in Claude chat. None of these
*create* Meta campaigns yet — that stays in the Strategy Advisor flow.

**Effort:** 0.5 day per tool after the MCP skeleton lands.

---

## 4. Build order (phased) — v0.2, MCP dropped

| Phase | Weeks | Deliverables | Why this order |
|---|---|---|---|
| **P1** | 1–2 | **F1** Meta Insights ingester | Hard dependency for F5/F6/F8/F9. Nothing downstream ships without it. |
| **P2** | 2–3 | **F3** Cohort LTV curves · **F5** Creative ↔ audience matrix (parallel) | F3 uses existing GHL+Stripe data (no F1 dep). F5 is 1-day after F1. Run in parallel. |
| **P3** | 3–4 | **F4** LTV/CAC forecast · **F6** Anomaly digest (parallel) | F4 needs F3; F6 needs F1. Independent of each other. |
| **P4** | 4–5 | **F7** Funnel viewer → **F8** Spend reconciler → **F9** Audience overlap | F8 reuses F7's attribution. F9 last (lowest urgency). |
| ~~P5~~ | — | ~~F2/F10 MCP~~ | Deferred until P1–P4 data layer is validated. |

Total: ~5 weeks part-time. Gated on Strategy Advisor v1 not eating the same
hours (see [strategy_advisor_plan.md](./strategy_advisor_plan.md)).

**Critical path:** F1 → (F3 ∥ F5) → (F4 ∥ F6) → F7 → F8 → F9.

**Strategy Advisor handoff:** Advisor's plan generator should consume F1
(performance), F3 (cohorts), and F4 (forecasts) directly via in-process
service imports — no HTTP, no MCP. Schemas in §F1/F3/F4 are the contract.

---

## 5. Open questions

1. **Attribution window** — what's the canonical Meta → GHL → Stripe window?
   30-day click / 1-day view? Affects F7 + F8.
2. ~~Multi-account in MCP~~ — moot while MCP is deferred.
3. **Forecast accuracy bar** — what error rate makes F4 useful vs misleading?
   Need to backtest before exposing in dashboard.
4. **Strategy Advisor handoff schema** — F1+F3+F4 outputs feed Advisor's plan
   generator in-process. Lock the function signatures in P2 so Advisor work
   can start in parallel.
5. **Cost ceiling** — Meta Insights API is free but rate-limited; cohort
   recompute can get heavy. Budget DB + compute before P3.

---

## 6. Why MCP is deferred (v0.2 decision)

Decided 2026-05-16. MCP is the right *eventual* shape — but it's a channel,
not a feature. Three reasons to park it now:

1. **Data first, channels second.** If F1/F3/F4 don't produce numbers we
   trust, exposing them via MCP just lets Claude be confidently wrong
   faster. Prove the data in-app where we can eyeball it.
2. **Dashboard already serves the operator.** Right now the user (Vishal)
   is the only consumer. The dashboard + JSON routes cover that case
   without the MCP install/auth friction.
3. **Strategy Advisor consumes in-process anyway.** The other downstream
   consumer (Advisor) imports services directly. MCP would have been a
   second access path for the same data — wait until we have a third
   consumer that actually needs it.

**Revisit trigger:** when (a) F4 forecasts backtest within an acceptable
error bar AND (b) we want Claude chat or a third-party agent to query
performance without going through the dashboard.

---

## 7. Related docs

- [strategy_advisor_plan.md](./strategy_advisor_plan.md) — consumer of F1/F3/F4
- [AUDIT_BUILD_SPEC.md](./AUDIT_BUILD_SPEC.md) — existing audit module
- [CONVERSION_TRACKING_BUILD_SPEC.md](./CONVERSION_TRACKING_BUILD_SPEC.md) — Stripe/GHL identity
- [ENRICHMENT_ROADMAP.md](./ENRICHMENT_ROADMAP.md) — contact enrichment context
- [yogisoul_transition_plan.md](./yogisoul_transition_plan.md) — current customer
