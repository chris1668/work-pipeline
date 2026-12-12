# Work Pipeline — Carbon Re-Envisioning: Temporal Field Copilot & Commitments Ledger
**Status:** Architecture & UX Decision Gate (`Phase E Proposal`) | **Scope:** Public Generic Engine (`modules/work_dispatch/`)

## 1. Carbon Audit of Phases A–D.2 (What Works vs. Structural Friction)
Work Pipeline Phases A through D.2 established a strong operational foundation:
- **Phase A/B:** Noise suppression (Outlook ticket-mail deduplication, Chromebook batch deprioritization, Teams channel filtering) and Safe-Screen PII masking.
- **Phase C/C.2:** Privacy-first throughput metrics and OwnTracks webhook geofence campus pinning.
- **Phase D/D.2 (+ Corridor/SDS Upgrade):** 7:00 AM–4:00 PM timeline with flexible lunch/breaks, 5-intent Teams start classification, 3-Tier Outward Commute Corridor routing, Malware->`P0` Prime Drivers, Room-Done shorthand queue, and 3-signal Staged Hub/SDS Delivery correlation.

**Three structural gaps remain before refactoring the UI:**
1. **Static Tab Cognitive Load:** Even with 4 clean tabs (`Vehicle`, `On-Site`, `Desk`, `End of Day`), the technician still mentally reconciles *when* to leave a building, *whether* two quick P2 rooms are worth finishing before driving 14 minutes, and *which* verbal promises were made at that building last week.
2. **Ephemeral `daily_state.json` Wipe vs. Multi-Day Commitments:** The 7:00 PM auto-wipe (`auto_wipe_hour_local: 19`) protects daily snapshot hygiene, right now only `next_day_plan.json` survives overnight. Verbal hallway promises (*"I'll bring a spare dock next time I'm here"*), Teams micro-commitments without a ticket number, and multi-day waiting-on-user follow-up cadences vanish or get buried in raw helpdesk noise.
3. **No Quantitative Move-vs-Stay Transition Model:** `before_leave_alerts` warns that open Prime items exist at the current campus, without weighing local clear-time against drive time, outward feeder urgency, and hard meetup slack.

---

## 2. Four-Pillar Temporal Field Copilot Architecture

### Pillar 1 — Morning Launch (`Pre-Departure / 06:00–08:15`)
- **Single-Glance Launch Card:** Collapses the board at start-of-day into three verified decisions:
  1. **Verified Start Anchor:** Shows explicit anchor (`Manual`, `Self-Authored`, `Direct Assignment`, or `Group/Relayed Directive` with 1-tap `✓ Confirm` / `✕ Override`), falling back automatically to the **3-Tier Outward Commute Corridor** (`Tier 1 Gateway -> Tier 1B Extension -> Tier 2 Feeder`).
  2. **Trunk & Hub Staging Check:** Lists required gear + any correlated **Staged Hub/SDS Deliveries** (`Pick Up Today on Route` vs. `Teammate Grabbing`).
  3. **1-Tap Rollout:** `Confirm & Navigate Stop #1` locks today's baseline snapshot and opens turn-by-turn routing.

### Pillar 2 — On-Site Execution Cockpit (`Geofence Active`)
- **Building-Scoped Focus:** Triggered automatically on OwnTracks geofence entry (or `📍 I'm Here`), hiding off-campus noise while surfacing:
  - **Site Memory Recall:** Automatically surfaces any open **Commitments Ledger** promises tied to *this* campus (*"Promised front office spare USB-C adapter on next visit"*).
  - **Live Teammate Presence:** Displays `Teammate Site Coverage` pill if a zone peer is already on-site or inbound.
  - **Room-Clustered Walk Order & 1-Input Hallway Capture:** Groups rooms logically, keeps 1-tap `✓ Room Done` shorthand, and adds a zero-friction `+ Hallway Promise` bar (`<room/person note> [Today | Next Visit | Follow-Up]`) that writes directly to the persistent Commitments Ledger.

### Pillar 3 — Quantitative Move-vs-Stay Site Transition Planner
Whenever the last **Prime Driver** at the current campus is marked `Room Done` (or when ≥75% of planned stay duration elapses), a compact **Transition Advisor** computes:
- `stay_clear_mins`: estimated minutes to clear remaining non-deprioritized rooms on-site (avoiding ~12–18m future round-trip drive + check-in overhead).
- `anchor_slack_mins`: `next_hard_anchor_mins - (now_mins + stay_clear_mins + drive_to_anchor_mins)`.
- **Deterministic Decision States:**
  - **`🟢 STAY & CLEAR (~15m)`:** Zero P0/Security waiting elsewhere and `anchor_slack_mins >= 15` — finish remaining local P2 rooms now to eliminate a return trip.
  - **`🟡 FINISH 1 QUICK ROOM, THEN ROLL`:** Tight meetup window (`10 <= anchor_slack_mins < 20`) — highlights the single highest-yield local room/easy-close item.
  - **`🔴 ROLL NOW (Leave by HH:MM)`:** Hard calendar/Teams meetup buffer `< 10m` or an emerging `P0 / Security` alert landed at a feeder campus.

### Pillar 4 — First-Class Commitments & Follow-Ups Ledger (`commitments_ledger.json`)
A dedicated, gitignored profile-local ledger (`profiles/<org>/work_dispatch/commitments_ledger.json`) that **survives the 7:00 PM daily state wipe** with automatic 30-day completed-entry expiry and Safe-Screen redaction:
1. **Easy-Close Detector:** Auto-flags tickets with requester confirmation (*"working now"*, *"all set"*, *"thank you"*), completed SDS drop-offs, or logged `Room Done` drafts for 1-tap Desk sweep.
2. **Waiting-on-User Nudge Cadence:** Tracks `waiting_since` independently of noisy list scrapes — surfacing `Day 2 Gentle Ping` and `Day 5 Final Close Draft` cards in Desk Mode using the local voice profile.
3. **Ticket-Free Verbal & Chat Promises:** Tracks hallway asks and Teams commitments (`campus`, `room`, `summary`, `trigger: next_visit | date | desk_followup`) so nothing promised in person ever slips through the cracks.

---

## 3. UX & Storage Decision Gate (Choose Option A, B, or C Before UI Refactor)

| Option | UX Layout & State Store | Pros | Trade-Offs |
| :--- | :--- | :--- | :--- |
| **Option A (Recommended)** | **Temporal Adaptive Single-Surface + Override Mode Pills** backed by gitignored `commitments_ledger.json` | Automatically shifts hero layout across `Morning Launch -> On-Site Cockpit -> Move-vs-Stay Transition -> Desk Sweep -> Tomorrow Lock` based on time-of-day & geofence while keeping manual mode pills at top; zero new DB dependencies; survives 7 PM wipe cleanly. | Replaces current static Mode 1 hero layout with context-adaptive cards. |
| **Option B (Conservative)** | **Keep Existing 4 Tabs + Add 5th `Commitments` Tab** backed by profile-local SQLite `commitments.db` | Zero muscle-memory change to existing 4 tabs; SQLite supports long-term historical queries. | Adds a 5th tab on mobile screens and requires switching tabs to see site promises unless duplicated. |
| **Option C (Mobile-First Minimalist)** | **Collapsible 3-Card Mobile Stream + Signal `wd promise:` Command** backed by `commitments_ledger.json` | Fastest 1-thumb phone interaction while walking hallways + capture promises directly from Signal chat. | Less side-by-side density on wide desktop monitors unless paired with desktop 2-column CSS. |

**Recommendation:** Approve **Option A + Signal `wd promise:` fast-capture hook from Option C** — giving wide desktop 2-column density at your desk, automatic temporal/geofence card shifting in the field, and 1-line hallway promise capture from either the mobile browser or Signal.
