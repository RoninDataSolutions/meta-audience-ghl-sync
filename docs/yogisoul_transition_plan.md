# YogiSoul — Engagement → Conversion Campaign Transition Plan

**Account:** `act_89313216`
**Drafted:** 2026-05-14
**Replaces:** Playbook §10 (Week 1–4 roadmap), modified to drop the Messages
campaign per current direction.

---

## Starting state (as of today)

| Asset | Status | Daily | Notes |
|---|---|---|---|
| `May 30 - Ad Split` | ACTIVE | $20 | Wrong objective (engagement), original baseline |
| `YS — Conversions — Prenatal Yoga — May 2026` | PAUSED | $15 | New conversion campaign, 3 ads PAUSED, awaiting Meta review |
| `YS — Master Template — F25-44 — 10 States — 20260513` | n/a | — | Saved Audience, applied manually to the ad set in UI |
| `YS — All-Time Buyers — 20260513` (custom audience) | Ready | — | 71 contacts, used as exclusion + future LAL seed |
| `YS — IG DMs Last 365 Days` (custom audience) | Ready | — | Meta-native, used as exclusion |
| LAL on Buyers | Not built | — | Rejected by Meta (<100 matched). Revisit when buyer count grows. |

---

## Why dual-run before cutover

Two reasons not to kill the engagement campaign on day 0:

1. **Meta learning phase.** New conversion campaign needs ~7–14 days of
   signal to exit "Learning" and stabilize CPA. If you kill engagement on
   day 0, you have a real revenue gap during this window.
2. **Audience separation already in place.** The new campaign excludes the
   IG-DM audience the engagement campaign mostly targets. The two campaigns
   won't bid against each other in auctions.

The exception: if the engagement campaign starts losing money fast or
delivers zero bookings during the dual-run, kill it sooner.

---

## Day 0 — when Meta approves the 3 new ads (1–24h)

| Campaign | Action | Daily |
|---|---|---|
| `May 30 - Ad Split` | **Reduce** budget from $20 → **$10/d** | $10 |
| `YS — Conversions — Prenatal Yoga` | **Flip to ACTIVE** | $15 |
| **Total spend** | | **$25/d** |

Pre-launch sanity checks before flipping conversion ACTIVE:

- [ ] All 3 ads approved by Meta (no "In Review" or "Disapproved")
- [ ] Saved Audience applied to the ad set in UI (verify the Audience
      panel shows 13M–16M reach, not "United States: 230M")
- [ ] EMQ score ≥ 6.0 in Events Manager → Purchase event
- [ ] Stripe → CAPI 6h cron has fired at least once successfully
      (`docker logs ghl-meta-sync | grep "Daily run"`)
- [ ] Pixel-CAPI dataset connected on the ad set (you'll see Purchase
      event listed in the Optimization section)

---

## Day 7 — first review checkpoint

Open the conversion campaign in Ads Manager. Choose the matching scenario:

| Conversion campaign shows… | Action |
|---|---|
| **2+ bookings via CAPI, CPA < $120** | Reduce engagement to **$5/d**. New campaign is finding buyers — let it take more of the budget. |
| **0 bookings, but creative-level engagement is normal (CTR > 0.8%)** | Hold engagement at $10/d. Wait one more week — learning phase often shows no conversions for 7–10 days at low budget. |
| **0 bookings AND CTR < 0.4%** | Something's wrong. Don't change budget. Debug: |
| | • EMQ < 6.0? Check Events Manager. |
| | • Ads disapproved? Check Ad status column. |
| | • Saved Audience missing? Check ad set Audience panel. |
| | • Hold engagement at $10/d during debug. |

**Do not change ad creative or audience during Day 7 review** — every change
resets the learning phase clock. Only adjust budget.

---

## Day 14 — cutover

If the conversion campaign delivered any bookings at all by now:

| Campaign | Action |
|---|---|
| `May 30 - Ad Split` | **Pause** (don't delete — keeps it available if conversion underperforms) |
| `YS — Conversions — Prenatal Yoga` | **Hold** at $15/d for another 7 days |
| **Total spend** | **$15/d** — 100% going to the right objective |

If the conversion campaign still has zero bookings by Day 14, it's not
just learning phase — escalate to a creative/audience review before
continuing. See "Failure mode" below.

---

## Day 21 — scale decision

Open the conversion campaign's CPA metric:

| CPA range | Action |
|---|---|
| **< $95** | Scale daily budget to **$20**. Then hold for another 7 days. Don't scale faster than 20% per change. |
| **$95–$140** | Hold at $15/d. Test one new creative variant (e.g. swap a still-image carousel for a 2nd reel format). |
| **> $140** | Pause campaign, audit creative + audience + landing page. Don't keep burning. Restart with a tighter audience or new creative. |

---

## Failure mode — what if conversion never produces bookings

If Day 14 hits zero bookings:

1. **Verify pixel events are actually firing** in Events Manager → Test
   Events. Open `yogisoul.yoga` in a separate browser, complete a booking
   flow, watch for the Purchase event to land.
2. **Check ad disapprovals** — Meta sometimes silently disapproves
   pregnancy-related creative under "Sensitive Content" rules. If any ad
   shows "Disapproved", appeal or edit per Meta's reason.
3. **Re-open engagement campaign at $15/d** as a safety net while
   debugging — better the wrong objective with bookings than the right one
   with none.
4. **Add the buyer LAL when eligible** — if `contact.ltv > 0` count grows
   past ~150 (currently 71), Phase 4 will succeed and the LAL becomes the
   primary targeting layer, which usually unsticks struggling conversion
   campaigns.

---

## What we deliberately dropped (and the risk it carries)

The original playbook included a **Messages campaign** in Week 3. You've
chosen to skip it. The risk:

> People who would have responded to a DM-objective ad now don't have a
> dedicated ad path. They might still DM organically, or they might just
> not engage.

Two ways to recover that traffic later (not now — they're v2):

1. **Retargeting ad set inside the conversion campaign.** Once the buyer
   LAL is buildable (≥100 Meta-matched buyers), add a second ad set
   targeting "video viewers 75%" + "IG engagers 30d" + "website visitors
   30d" with offer-led creative (the Free Trial carousel is perfect).
   Budget: $5–7/d on top of the prospecting $15/d.
2. **Convert DMs to self-serve bookings.** Set up a GHL automation that
   replies to new IG DMs with a Calendly link. Captures DM intent without
   needing a Messages-objective campaign.

---

## Cleanup checklist (do anytime)

| Asset | Status | What to do |
|---|---|---|
| `YS — All-Time Buyers — 20260513` (id `6959821445685`) | empty, failed upload | Delete in Ads Manager → Audiences |
| `YS — All-Time Buyers — 20260513` (id `6959821740885`) | empty, failed upload | Delete |
| `YS — All-Time Buyers — 20260513` (id `6959822482885`) | populated but rejected hashes | Delete |
| `YS — All-Time Buyers — 20260513` (id `6959823867085`) | 71 received, 0 invalid | **Keep** — this is the live one |

Three of the four buyer audiences are duplicate failed attempts from the
hash-fix iteration today. Only the last one has real data in it.

---

## Summary calendar

```
Today      : ads in Meta review                $0  + $20 = $20/d  (no change yet)
+1–2 days  : ads approved → flip ACTIVE        $15 + $10 = $25/d  (Day 0)
+7 days    : checkpoint → reduce engagement    $15 + $5  = $20/d  (Day 7)
+14 days   : pause engagement                  $15 + $0  = $15/d  (Day 14, cutover)
+21 days   : scale decision                    $15–$30/d          (Day 21)
```

---

## Open monitoring questions

Things to revisit during the transition:

- **Daily CAPI sent rate** — should sit at 100% (every Stripe payment →
  CAPI event sent). Lower means the cron is stuck or the fbclid/email
  fallback is failing.
- **GHL contact.ltv freshness** — re-check the rollup weekly. As `total_ltv
  > 0` count grows, eventually the buyer LAL becomes eligible.
- **EMQ score trend** — should hold ≥ 6.0. A drop means a hash format
  regression in the daily sync or a token issue.

If any of these go sideways during the transition, **fix the data issue
first**, don't tune the ad campaign.
