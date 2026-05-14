# Strategy Advisor — Build Plan (v1)

**Status:** Draft v0.1 · 2026-05-14
**Persona:** Agency operator (Ronin Data Solutions)
**Scope:** v1 = Plan generator + prefilled Ad-Builder wizard. GHL workflow
automation deferred to v2.
**Autonomy model:** Advisor — Claude recommends, user executes (or clicks
"do it for me" on Meta-side actions only).
**Estimated timeline:** 4 weeks.

---

## 1. The problem we're solving

Today, getting from "I ran an audit" to "I have new ads live in Meta" is a
multi-day, multi-tool obstacle course. The YogiSoul launch this week
required:

- Manually reading the audit + heat map PDF
- Manually segmenting GHL contacts
- Manually fixing Meta hash bugs
- Manually building Saved Audiences in Meta UI
- Manually granting Page + IG asset permissions to a system user
- Manually flipping the Meta App to Live mode
- Manually generating Privacy / Terms / Data-Deletion pages
- Running ~7 CLI scripts in the right order

We had to do it manually because we (Ronin Data Solutions) were figuring it
out. **The customer should never have to.** The Strategy Advisor compresses
all of this into "click → review plan → click each action."

## 2. What "advisor" means here

| User does | We do |
|---|---|
| Decide whether to accept each recommendation | Generate the recommendation |
| Run GHL workflow / website / pixel changes themselves | Provide step-by-step instructions + PDF |
| Upload creatives | Build the entire Meta campaign structure |
| Hit "Publish to Meta" | Push ads to Meta as PAUSED drafts |
| Review drafts in Meta UI, flip to ACTIVE | Track which tasks are completed |

**Never auto-spend money. Never modify external systems without explicit
click-through.** Auto-execute is limited to Meta-side ad scaffolding
(campaign + ad set + paused ads).

---

## 3. Inputs the Advisor reads

Everything is already in the database. The Advisor service queries:

| Source | DB table / API | What we extract |
|---|---|---|
| **Audit reports** | `audit_reports` (most recent completed) | Performance metrics, Claude analysis, raw insights from `meta_audit.py` |
| **Heat map** | `heatmap_snapshots` (most recent) | Per-state ROAS, classifications, projected reallocation gain |
| **Conversion data** | `matched_conversions` (last 90d) | CAPI send rate, EMQ proxy, fbclid coverage, match methods |
| **Current Meta state** | Meta API (live) | Active campaigns, ad sets, audiences, pixel/dataset health |
| **GHL contact rollup** | `contact_ltv` + `customFields[contact.ltv]` | Total buyers, LTV distribution, DM channels |
| **Business profile** | `ad_accounts.business_profile` | Industry, ICP, website, business notes added in UI |
| **Per-account credentials** | `CredentialResolver` | Which integrations are live (Meta, GHL, Stripe, CAPI) |

Add one new field to `ad_accounts`: `strategy_advisor_context` (JSON) — for
user-supplied free-text context the user wants Claude to weigh (e.g.
"budget cap is $30/d", "client wants to avoid IG Reels", "freeze until
release Thursday").

---

## 4. The Claude prompt structure

One prompt, structured tightly so output is deterministic.

```
SYSTEM:
You are a paid-ads strategy advisor for marketing agencies. You produce
JSON-only output following the schema below. You never make recommendations
that require autonomous changes to production systems. Every recommendation
must include a verifier — a way the user can confirm it's correct before
acting.

INPUT (structured):
{
  "account": {...},                  // ad_accounts row + business_profile
  "audit": {...},                    // latest AuditReport row (insights only)
  "heatmap": {...},                  // latest HeatmapSnapshot.geographic_breakdown
  "conversions": {                   // computed in advisor_service
    "last_90d_count": int,
    "capi_sent_rate": float,
    "fbclid_coverage": float,
    "match_method_breakdown": {...}
  },
  "meta_state": {                    // fetched live from Meta API
    "active_campaigns": [...],
    "audiences": [...],
    "pixel_health": {...}
  },
  "ghl_state": {
    "total_contacts": int,
    "ltv_field_present": bool,
    "buyers_with_email_pct": float,
    "buyers_with_phone_pct": float
  },
  "user_context": "free text"
}

OUTPUT (JSON, validated against schema):
{
  "summary": "2-3 sentence diagnosis of where they are today",
  "top_priorities": [string, ...],      // 3 max
  "tasks": [
    {
      "id": "stable-slug",
      "category": "ghl|pixel|meta|website|creative|audience|budget",
      "title": "Add CAPI fallback fields for email + phone",
      "rationale": "Why this matters, tied to inputs",
      "verifier": "How user confirms it's done",
      "complexity": "low|medium|high",
      "do_it_for_me": false | {
        "action_type": "create_campaign | upload_audience | ...",
        "parameters": {...}        // schema varies per action_type
      },
      "instructions": "Step-by-step markdown for the manual case",
      "estimated_impact": "qualitative or % uplift estimate"
    }
  ],
  "ad_recommendations": [               // feeds the Ad-Builder wizard
    {
      "campaign_name": "...",
      "objective": "OUTCOME_SALES|OUTCOME_ENGAGEMENT|...",
      "daily_budget_usd": 15,
      "audience_strategy": {
        "saved_audience_id": "...|null",
        "lookalike_source": "...|null",
        "exclusions": [...]
      },
      "ads": [
        {
          "ad_name": "...",
          "format": "reel|carousel|image",
          "primary_text": "...",
          "headline": "...",
          "description": "...",
          "cta": "BOOK_NOW|...",
          "landing_url": "...",
          "creative_brief": "What the creative should look/sound like"
        }
      ]
    }
  ]
}
```

We already have `api/claude_client.py` from the LTV normalization work — it
gets a second method `generate_strategy(input_payload) -> StrategyPlan`. We
also have Claude Opus 4.7 wired in for the audit flow (per commit `025feb`).

---

## 5. Storage

One new model.

```python
class StrategyPlan(Base):
    __tablename__ = "strategy_plans"

    id = Column(Integer, primary_key=True)
    account_id = Column(String(50), index=True, nullable=False)
    generated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc))

    # Inputs snapshot (everything the Advisor saw)
    input_payload = Column(JSON, nullable=False)

    # Claude's structured output
    plan = Column(JSON, nullable=False)

    # User edits to the plan (notes, rejected tasks, etc.)
    user_overrides = Column(JSON, default=dict)

    # Lifecycle
    status = Column(String(20), default="draft")  # draft | active | superseded
    superseded_by = Column(Integer, ForeignKey("strategy_plans.id"), nullable=True)


class StrategyTask(Base):
    __tablename__ = "strategy_tasks"

    id = Column(Integer, primary_key=True)
    plan_id = Column(Integer, ForeignKey("strategy_plans.id"), nullable=False)
    task_slug = Column(String(64), nullable=False)            # stable across re-plans
    title = Column(String(255), nullable=False)
    category = Column(String(30), nullable=False)
    payload = Column(JSON, nullable=False)                    # full task object
    status = Column(String(20), default="todo")               # todo | in_progress | done | dismissed
    completed_at = Column(DateTime, nullable=True)
    notes = Column(Text, nullable=True)
```

Re-running the Advisor against the same account creates a new `StrategyPlan`
and marks the previous one `superseded`. Tasks that match by `task_slug`
carry their `status` forward — so the user doesn't lose progress on tasks
that are still recommended.

---

## 6. User-facing outputs

Three deliverables for the same plan:

### 6a. Structured task list in-app

A new page: **Strategy** (top-nav tab between "Audit" and "Conversions").

```
┌─ Strategy ────────────────────────────────────────────────────────┐
│ YogiSoul · Generated 2026-05-14 14:22 · [↻ Regenerate]            │
│                                                                    │
│ ┌─ Summary ─────────────────────────────────────────────────────┐ │
│ │ Current campaign optimizes for the wrong objective. CAPI is   │ │
│ │ live but missing fallback fields. 36 states should be excluded.│ │
│ └────────────────────────────────────────────────────────────────┘ │
│                                                                    │
│ Top priorities                                                     │
│  1. Replace engagement campaign with conversion campaign           │
│  2. Tighten Meta geo to the 11 high-ROAS states                    │
│  3. Add CAPI fallback fields (em, ph) to backfill expired fbclid   │
│                                                                    │
│ Tasks                                                              │
│ ┌──────────────────────────────────────────────────────────────┐  │
│ │ ☐ [meta] Replace engagement campaign with OUTCOME_SALES      │  │
│ │   High impact · Estimated +40% CPA improvement               │  │
│ │   [ Do it for me → ]  [ Open instructions ]  [ Dismiss ]    │  │
│ ├──────────────────────────────────────────────────────────────┤  │
│ │ ☐ [ghl] Set up DM-qualifying workflow                        │  │
│ │   Medium impact · Reduces non-buyer DM volume by ~70%        │  │
│ │   [ Open instructions ]  [ Mark done ]  [ Dismiss ]         │  │
│ ├──────────────────────────────────────────────────────────────┤  │
│ │ ✓ [audience] Upload All-Time Buyers to Meta   (done)        │  │
│ └──────────────────────────────────────────────────────────────┘  │
└────────────────────────────────────────────────────────────────────┘
```

Per-task actions:
- **"Do it for me"** — only present when `do_it_for_me` is non-null in the
  plan. Opens a confirmation modal, then calls the matching backend action.
- **"Open instructions"** — slides out a markdown panel with step-by-step
  detail. Includes screenshots where we have them.
- **"Mark done"** — manual completion. Adds `completed_at`.
- **"Dismiss"** — task irrelevant. Adds to `user_overrides.dismissed`.

### 6b. PDF report

Existing `audit_pdf.py` becomes the template. New endpoint:
`GET /api/strategy/plans/{id}/pdf`. Sections:

1. Cover — account name, date, plan ID
2. Executive summary
3. Current state — KPIs from inputs
4. Recommended changes — grouped by category
5. Week-by-week action plan — uses task `complexity` field to bucket weeks
6. Appendix — input snapshot for reproducibility

ReportLab, same engine as the heat map PDF.

### 6c. Ad-Builder wizard

When `ad_recommendations[]` is non-empty, the Strategy page shows a
prominent **"Build these campaigns"** button.

The wizard is a single-page form with everything Claude pre-filled. The
user only has to:

1. Confirm names/copy (or edit)
2. Upload creative files (drag-drop)
3. Hit **Publish to Meta as drafts**

Internally, the wizard's submit handler is a thin wrapper over the existing
`phase7_create_campaign.py` logic — promote that code from script to a
service module (`services/meta_publisher.py`) so both the wizard and the
CLI can call it.

```
┌─ Ad-Builder Wizard ────────────────────────────────────────────────┐
│ Campaign 1 of 1                                                    │
│                                                                    │
│ Campaign name        [YS — Conversions — Prenatal Yoga — May 2026]│
│ Objective            [Sales ▾]                                     │
│ Daily budget         [$15]                                         │
│ Saved Audience       [YS — Master Template — F25-44 — 10 States ▾]│
│ Lookalike            [None ▾]                                      │
│                                                                    │
│ Ads in this campaign:                                              │
│                                                                    │
│ ┌─ Ad 1: Trimester Safety Reel ─────────────────────────────────┐ │
│ │ Primary text   [2nd or 3rd trimester — I've got you 🤰 …]    │ │
│ │ Headline       [Safe for 2nd & 3rd trimester — first class free]│
│ │ Description    [Live online prenatal yoga · First class free]  │
│ │ Landing URL    [https://yogisoul.yoga]                         │ │
│ │ CTA            [Book Now ▾]                                    │ │
│ │ Video file     [⤴ Upload .mp4]  ─OR─  [Meta video ID:______]   │ │
│ │ Brief from Claude: "30s reel, talking head + class clips…"     │ │
│ └────────────────────────────────────────────────────────────────┘ │
│ ┌─ Ad 2: Format Clarity Reel ──────────────────────────────────┐  │
│ ...                                                                │
│                                                                    │
│ [ Save draft ]  [ Publish to Meta as drafts → ]                   │
└────────────────────────────────────────────────────────────────────┘
```

**The wizard never publishes ACTIVE.** Ads land in Meta as PAUSED. User
reviews in Meta UI, flips to ACTIVE manually. This protects against bad
plans burning ad spend.

---

## 7. Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│ React UI                                                          │
│  ┌──────────────────────┐  ┌────────────────────────────┐        │
│  │ Strategy page         │  │ Ad-Builder wizard          │        │
│  │ (task list)           │  │                            │        │
│  └─────────┬─────────────┘  └─────────┬──────────────────┘        │
│            │                          │                            │
└────────────┼──────────────────────────┼────────────────────────────┘
             ▼                          ▼
   GET /api/strategy/plans/...   POST /api/strategy/publish
   POST /api/strategy/regenerate POST /api/strategy/tasks/{id}/execute
             │                          │
┌────────────▼──────────────────────────▼────────────────────────────┐
│ FastAPI routers/strategy.py                                        │
│  ┌─────────────────────────┐  ┌───────────────────────────────┐   │
│  │ services/                │  │ services/                     │   │
│  │ strategy_advisor.py      │  │ meta_publisher.py             │   │
│  │ ─ build_input_payload    │  │ ─ promoted from phase7 script │   │
│  │ ─ call_claude            │  │ ─ used by wizard AND CLI      │   │
│  │ ─ persist_plan           │  └───────────────────────────────┘   │
│  └─────────┬────────────────┘                                       │
│            ▼                                                        │
│  api/claude_client.py.generate_strategy()                          │
└─────────────────────────────────────────────────────────────────────┘
             │
             ▼
        Anthropic API
        (Claude Opus 4.7, JSON-only response)
```

The CLI scripts we built today (`phase1_*` through `phase7_*`) keep working —
they share the same service layer the UI calls into.

---

## 8. v1 implementation plan — 4 weeks

### Week 1 — Backend foundations

- [ ] **Models** — `StrategyPlan`, `StrategyTask` in `models.py`
- [ ] **Input payload builder** — `services/strategy_advisor.py` aggregates
      audit + heat map + conversions + Meta state + GHL state into one JSON
- [ ] **Claude client extension** — `claude_client.generate_strategy()` with
      strict JSON-mode and schema validation (pydantic)
- [ ] **Plan persistence** — save the plan, link tasks, handle re-generation
      with status carry-forward
- [ ] **Promote `phase7_create_campaign.py`** to `services/meta_publisher.py`
      with three public functions:
      `create_or_update_campaign()`, `create_or_update_adset()`,
      `create_or_update_ads()`. CLI script becomes a thin wrapper.

### Week 2 — API + task execution

- [ ] **Router** — `routers/strategy.py`
  - `POST /api/strategy/regenerate` (force a fresh plan)
  - `GET /api/strategy/plans` (list)
  - `GET /api/strategy/plans/{id}` (detail)
  - `POST /api/strategy/tasks/{id}/status` (mark done/dismissed/in-progress)
  - `POST /api/strategy/tasks/{id}/execute` (calls the right "do it for me"
    action based on `do_it_for_me.action_type`)
- [ ] **Action dispatcher** — maps `action_type` → service function. Initial
      actions to support:
  - `upload_audience` — wraps `phase3_upload_audiences.py`
  - `build_lookalike` — wraps `phase4`
  - `create_campaign` — wraps `meta_publisher.create_or_update_campaign`
- [ ] **PDF endpoint** — `GET /api/strategy/plans/{id}/pdf`
- [ ] **Idempotency keys** — every "do it for me" persists what it did so a
      double-click doesn't double-create

### Week 3 — Strategy page UI

- [ ] **Strategy page** (React) — task list, summary, top priorities
- [ ] **Task card component** — status badge, action buttons, expand for
      instructions markdown
- [ ] **Instructions panel** — slide-out drawer rendering the
      `instructions` markdown with screenshots
- [ ] **Regenerate flow** — confirm modal, progress spinner, diff against
      previous plan ("3 new tasks, 2 carried over, 1 completed last time
      and not recommended again")

### Week 4 — Ad-Builder wizard

- [ ] **Wizard route** — `/strategy/build-ads/{plan_id}`
- [ ] **Per-campaign form** — prefilled from `ad_recommendations[i]`
- [ ] **Per-ad subforms** — copy fields editable, drag-drop video/image
      upload with progress
- [ ] **Submit handler** — POSTs to `/api/strategy/publish` which calls
      `meta_publisher`. Returns the created campaign/ad-set/ad IDs
- [ ] **Post-publish screen** — list of created assets with deep links into
      Ads Manager + a "Mark these tasks complete" button

---

## 9. Open questions / explicit non-goals

### Open

- **Multi-account triggering** — should regeneration be per-account only, or
  is there a "regenerate everything" cron job we want? My default for v1:
  per-account, user-triggered. Add cron later.
- **Reasoning visibility** — should we expose Claude's chain-of-thought
  inline ("why this task?")? Risk: overwhelms the user. Counter: builds
  trust. Default: hide it behind a "Why?" expand.
- **Cost tracking** — Claude Opus calls aren't cheap. Should we cap to one
  regeneration per account per 24h, or just expose the cost in a tooltip?

### Explicit non-goals for v1

- ❌ GHL workflow auto-creation (deferred to v2 — needs GHL Workflow API)
- ❌ Pixel/CAPI auto-implementation on the client's website (still manual)
- ❌ Multi-step "live conversation" with Claude (regenerate is one-shot)
- ❌ Auto-flip ads to ACTIVE
- ❌ Auto-pause underperforming ads (separate "Optimizer" feature in v3)
- ❌ Cross-account portfolio dashboard

---

## 10. The first end-to-end demo

A successful v1 demo, with the YogiSoul account as input:

1. Open Strategy page → click **Generate plan** → 30s wait → plan appears
2. See ~10 tasks across categories
3. Click "Do it for me" on **Upload All-Time Buyers** → progress modal → 71
   contacts uploaded to Meta in seconds → task auto-marks done
4. Click **Build these campaigns** → wizard opens with Campaign 1
   prefilled (matches what we hand-built today)
5. Drag-drop 2 .mp4 reels + 5 carousel images
6. Click **Publish to Meta as drafts** → 3 ads land PAUSED in Meta
7. PDF download → 8-page client-facing report

End to end: ~10 minutes instead of the 3 days it took today.

---

## 11. Risks

| Risk | Mitigation |
|---|---|
| Claude generates bad recommendations and user trusts them | Every task has a `verifier` field. PDF includes input snapshot for client review. |
| Plan drifts when re-generated, frustrating the user | Task `slug` carries `status` forward across re-plans. Diff view shows what changed. |
| "Do it for me" makes irreversible mistakes | Limited to Meta drafts (PAUSED). Idempotent. Confirm modal with explicit summary. |
| Meta API surface keeps shifting (e.g. v22 deprecations) | Pin to `v21.0` at module level. Add a CI check that runs once a week. |
| Token leaks in error tracebacks (we've hit this twice today) | Patch `_request()` in `meta_client.py` to redact `access_token` from raised exceptions BEFORE v1 ships |
| User uploads creatives that fail Meta review | The wizard validates dimensions + format before upload. Display common rejection causes inline. |

---

## 12. What this unlocks

Once v1 is live, the marginal cost of onboarding a new client drops from
~3 days (this week's experience) to ~30 minutes:

1. Add account credentials in Accounts page
2. Run an audit
3. Click "Generate plan"
4. Execute the tasks (mostly "do it for me" + some GHL manual work)
5. Use the wizard to publish ads
6. Hand the client the PDF

That's the wedge: **a one-stop diagnostic + execution layer** for ad-spend
optimization, instead of the current 7-tool patchwork.

v2 candidates (rough priority order):

1. GHL workflow auto-create (deferred from v1)
2. Optimizer — autonomous ad pausing/budget shifting based on CAPI signal
3. Cross-account portfolio dashboard
4. Slack/email digest (we dropped this from v1)
5. White-label PDF reports for agencies
