# TallyChain Front-End Design Spec

> **For the builder (human or AI):** this file decides how every screen looks and behaves. The build plan (`docs/superpowers/plans/2026-12-08-tallychain.md`) decides what data exists and which routes to call. Where they disagree about look, layout, colour, wording or flow, **this file wins**. Build Tasks 8, 9 and 9b from this file.

**Three principles, in priority order:**

1. **Simple, high colour contrast, light theme.** White and near-white surfaces, dark text, one blue for actions, and red/amber/green only for status. Every text colour pair below is measured at WCAG AA (4.5:1) or better.
2. **The user always knows where to start.** Every screen has one obvious next step. A supervisor who lands on the dashboard sees in 3 seconds: *is anything wrong, what should I do, where is it.* No toolbars and no rows of buttons. At most **one primary (blue, filled) button visible per screen region**.
3. **One system.** One font, one spacing scale, one radius, one button style, one card style, one icon set. Nothing is styled ad hoc.

> Note: the user asked for the "Impeccable" design skill. It is not installed in this environment; the installed `taste-skill` was loaded instead and only its rules that fit an internal operations app were used (one system, measured contrast, no violet, 44 px tap targets, restrained motion, reduced-motion support). Its marketing-page rules (heroes, photographs, scroll moments) do not apply to this app and are not used.

---

## 1. Who uses which screen

| Screen | Route | Device | User | Their one question |
|---|---|---|---|---|
| Live dashboard | `/dashboard` (also `/`) | Laptop / projector, 1366×768 to 1920×1080 | Supervisor (and the judges watching) | "What needs me right now?" |
| Simulate | `/simulate` | Laptop | Supervisor / planner | "What happens if demand jumps?" |
| Runner | `/runner` | Android phone, portrait | Runner pushing trolleys | "What do I do next?" |
| Picker | `/picker` | Phone, portrait | Picker at staging/dispatch | "Is this handover complete?" |

The laptop app has **two top-level destinations only**: **Live** and **Simulate**. Runner and Picker are separate phone pages, never shown in the laptop navigation. They are reached by QR codes on the `/connect` page, linked from a small text link in the dashboard footer.

---

## 2. Design tokens (copy into `web/src/styles/tokens.css`)

### 2.1 Colour (light theme only, no dark mode)

```css
:root {
  /* Surfaces */
  --bg:            #F8FAFC;  /* page background */
  --surface:       #FFFFFF;  /* cards, panels, map canvas */
  --surface-sunk:  #F1F5F9;  /* table header, input background, map floor */
  --border:        #CBD5E1;  /* 1px dividers (decorative only, never the only cue) */

  /* Text */
  --ink:           #0F172A;  /* main text        17.9:1 on white */
  --ink-muted:     #475569;  /* secondary text    7.6:1 on white */

  /* Action (the only blue used for interaction) */
  --primary:       #1D4ED8;  /* primary button fill, links; white text on it 6.7:1 */
  --primary-hover: #1E40AF;
  --primary-tint:  #EFF6FF;  /* selected row, highlighted search result */

  /* Status (used only to mean status, never for decoration) */
  --moving:        #2563EB;  /* trolley moving     5.2:1 on white */
  --idle:          #64748B;  /* trolley idle       4.8:1 on white */
  --warn:          #B45309;  /* last seen / late, text and icon   5.0:1 on white */
  --warn-fill:     #F59E0B;  /* amber fills: use --ink text on it (8.3:1), never white (2.2:1) */
  --warn-tint:     #FFFBEB;  /* amber card background; --warn text on it 4.8:1 */
  --danger:        #B91C1C;  /* missing / run-out text and icon  6.5:1 on white */
  --danger-fill:   #DC2626;  /* red fills: white text on it 4.8:1 */
  --danger-tint:   #FEF2F2;  /* red card background; --danger text on it 5.9:1 */
  --delay:         #C2410C;  /* stalled trolley ring, late task  5.2:1 on white */
  --ok:            #15803D;  /* done, all clear  5.0:1 on white */
  --ok-tint:       #F0FDF4;

  /* Map */
  --zone-fill:     #E2E8F0;  /* zone parallelograms; zone label #334155 on it 8.4:1 */
  --zone-label:    #334155;
  --rack:          #94A3B8;
}
```

**Rules**
- **Colour is never the only signal.** Every status also has an icon and a word: moving = arrow icon + "Moving", idle = pause icon + "Idle 45 s", last seen = eye-off icon + "Last seen 12 s ago", missing = alert-triangle + "Missing", run-out = clock + "Runs out in 4 min", stalled = orange ring + "Stalled 45 s".
- **No violet or purple anywhere.** (The build plan's old "idle purple" is replaced by `--idle` slate.)
- **The map is grey by default.** Colour appears only on things that need attention (manage by exception). A calm warehouse looks calm.
- Red is reserved for money or stock at risk. Amber means "we are not sure" (not seen, late). Orange means "delayed". Green appears only briefly after something is done, plus the "All clear" state.

### 2.2 Type

- One family: **Inter**, bundled locally with `@fontsource/inter` (weights 400, 500, 600, 700). **No Google Fonts or other CDN**: the venue Wi-Fi may be down. Fallback: `system-ui, "Segoe UI", Roboto, sans-serif`.
- All numbers use `font-variant-numeric: tabular-nums` so counts and timers do not jiggle.

| Token | Size / line-height | Weight | Use |
|---|---|---|---|
| `--t-display` | 32 / 40 | 700 | The one headline number on a screen (e.g. "RM 1,920 at risk") |
| `--t-title` | 22 / 28 | 600 | Page and panel titles |
| `--t-body` | 16 / 24 | 400 | Default text (never smaller on phones) |
| `--t-label` | 14 / 20 | 500 | Labels, table headers, map zone names |
| `--t-small` | 13 / 18 | 400 | Timestamps only; never for anything the user must act on |

Projector rule: the dashboard must be readable from 4 m on a 1080p projector. No text below 13 px; map trolley labels are 14 px, weight 600.

### 2.3 Spacing, radius, elevation

- Spacing scale (px): `4, 8, 12, 16, 24, 32, 48`. Nothing else.
- Radius: `--r: 8px` for cards, buttons and inputs; `--r-pill: 999px` for status chips only.
- Elevation: cards are `--surface` with a `1px solid var(--border)` border. Only one shadow exists, `0 8px 24px rgba(15, 23, 42, 0.12)`, used for the side drawer and toasts.

### 2.4 Icons

`lucide-react` only, 20 px in UI and 24 px on phones, `stroke-width: 2`, coloured with the status token they belong to. Icons used: `move-right` (moving), `pause` (idle), `eye-off` (last seen), `triangle-alert` (missing), `clock` (run-out / late), `octagon-pause` (stalled), `package` (carton), `shopping-cart` (trolley), `search`, `check` (done), `x` (close), `chevron-left` (back), `wifi-off` (disconnected), `play` (run simulation).

### 2.5 Motion

- Trolley position: `transform` transition 300 ms ease-out (matches the 10 Hz vision feed without jitter).
- A **new** attention card slides in from the top in 200 ms and its left edge flashes once. Nothing pulses forever. (This replaces "zones pulse red" in the build plan: a red zone gets a steady red outline plus **one** 600 ms pulse when the alert first appears.)
- Panel / drawer open: 200 ms slide. Toasts: 150 ms fade.
- `@media (prefers-reduced-motion: reduce)`: all transitions 0 ms, no pulse; trolleys jump to the new position.
- No parallax, no hover tilt, no auto-rotating content, no skeleton shimmer.

### 2.6 Buttons and controls (the only three button styles)

| Style | Look | When |
|---|---|---|
| **Primary** | `--primary` fill, white 16/600 text, 44 px tall (56 px on phones), `--r` | The one next step: "Apply plan", "Accept", "Done", "Run simulation". **Max one per region.** |
| **Secondary** | White fill, `--ink` text, `1px solid var(--border)` | A real alternative: "Dismiss", "Take photo again" |
| **Text** | No border, `--primary` text, underline on hover | Low-weight navigation: "View all", "Connect phones" |

All buttons: hover darkens 1 step, press scales to 0.98, focus shows a 2px `--primary` outline with 2px offset (`:focus-visible`). Every tap target is ≥ 44×44 px. Buttons always say **verb + object** ("Apply plan", "Accept task", "Run simulation"); never "OK", "Submit" or "Go".

---

## 3. Dashboard (`/dashboard`): the main screen

### 3.1 Layout (1440×900 reference; holds from 1366×768 to 1920×1080)

```
┌──────────────────────────────────────────────────────────────────────────────────────────┐
│ ■ TallyChain   Live · Simulate                [🔍 Find a product…        ]   ● Live 0.4s │  56 px top bar
├──────────────────────────────────────────────────────────────────────────────────────────┤
│  STATUS STRIP:  ⚠ 2 things need you  ·  RM 1,032 at risk  ·  3 trolleys  ·  148 cartons   │  48 px
├───────────────────────────────────────────────────────────┬──────────────────────────────┤
│                                                           │  NEEDS YOU NOW               │
│                                                           │ ┌──────────────────────────┐ │
│                 ISOMETRIC WAREHOUSE MAP                   │ │ ⏰ MILO-24 runs out in   │ │
│                 (≈ 65% width, full height)                │ │    4 min at FORWARD L2   │ │
│                                                           │ │ Fetch 8 from idle T3     │ │
│   RESERVE   FORWARD     AISLE        STAGING   DISPATCH   │ │ instead of reordering.   │ │
│                                                           │ │ RM 768 protected         │ │
│                                                           │ │ [  Apply plan  ]  Why?   │ │
│                                                           │ └──────────────────────────┘ │
│                                                           │ ┌──────────────────────────┐ │
│                                                           │ │ ⚠ 1 × MILO-24 missing    │ │
│                                                           │ │ between T2 and STAGING   │ │
│                                                           │ │ RM 96 · 18 s ago         │ │
│                                                           │ │ [ Send check ]           │ │ (secondary)
│                                                           │ └──────────────────────────┘ │
│  Legend: → Moving  ‖ Idle  ◌ Last seen  ▲ Problem         │  IN PROGRESS (1)        ▾    │
│                                                           │  DONE TODAY (4)         ▸    │
├───────────────────────────────────────────────────────────┴──────────────────────────────┤
│  Connect phones                                                    Demo data: Live camera │  32 px footer (text only)
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

- **Left: map** (flexible, min 840 px wide at 1440). **Right: "Needs you now" column**, fixed 400 px, scrolls on its own.
- Below 1280 px wide, the right column becomes a 360 px column; below 1024 px (not a target device), it stacks under the map.

### 3.2 What the user sees first (the reading order)

1. **Status strip** (one sentence): either `⚠ 2 things need you · RM 1,032 at risk` in `--danger` on `--danger-tint`, or `✓ All clear · 3 trolleys moving stock · 148 cartons tracked` in `--ok` on `--ok-tint`. This answers "is anything wrong?"
2. **Top card of "Needs you now"**: the single most important thing, with the **only primary button on the screen**. This answers "what should I do?"
3. **The map**, where the top card's subject is already highlighted (see 3.4). This answers "where is it?"

### 3.3 "Needs you now" column (merges the plan's AlertList and StrategyPanel)

This column is the user's to-do list. It is the **only** place with buttons on the dashboard.

**Sorting:** cards with a recommended action first, then by `rm_at_risk` descending, then newest first. Max 5 cards visible; then "View all (n)" text button.

**Card anatomy (one card style for every kind):**

```
┌ 4px left edge in the status colour
│ [icon] Headline: what is wrong, in plain words          (16/600, --ink)
│ Recommendation: what TallyChain suggests, one sentence  (16/400, --ink)
│ RM 768 protected · Level 2 · 12 s ago                  (14/400, --ink-muted)
│ [Primary or secondary button]   Why?  (text button → expands the explain text inline)
└
```

| Kind (from backend) | Edge / icon | Headline pattern | Recommendation | Button |
|---|---|---|---|---|
| `runout` with a strategy plan | red / `clock` | "MILO-24 runs out in 4 min at FORWARD" | From `StrategyPlan.reasons[0]`, e.g. "Fetch 8 from idle T3 instead of reordering." | **Apply plan** (primary, top card only; secondary on lower cards) |
| `missing` | red / `triangle-alert` | "1 × MILO-24 missing between T2 and STAGING" | "Ask the runner to check T2." | Send check (secondary) |
| `delay` stalled | orange / `octagon-pause` | "T2 stalled in AISLE for 45 s with 6 cartons" | "Send a check, or move T2 to STAGING." | Send check (secondary) |
| `delay` late task | orange / `clock` | "Fetch 8 × MILO-24 is 30 s late" | "Runner accepted 2 min ago." | none (info only) |
| `check` (picker mismatch) | amber / `eye-off` | "STAGING photo shows 5, camera shows 6" | "Recount at STAGING." | Send check (secondary) |

- **"Apply plan"** calls `POST /strategy/apply` once for the whole plan. The card then shows a green check and "Sent to runner", and after 1.5 s it moves to **In progress**. It never asks "Are you sure?", because a task can be cancelled from In progress.
- When `TALLY_AUTO_APPLY=1` (demo default), plan cards arrive already applied and appear directly under **In progress** with the label "Auto-sent to runner". The top card then shows the next un-actioned problem. If there is none, the column shows the empty state.
- **Why?** expands `explain` text and the before → after score row inline: `Stock-out risk 11 min → 0 min · RM at risk 576 → 0`. No modal.
- **In progress** (collapsed by default, count in header): one line per open/accepted task, `Fetch 8 × MILO-24 · T3 → FORWARD · Accepted 40 s ago`, with a text button "Cancel" only on open tasks.
- **Done today** (collapsed): one line per done task with a green check.
- **Empty state** (nothing needs the user): a green check icon, "All clear", and "TallyChain will put the next problem here." No illustration and no buttons.

### 3.4 The map

**Projection:** isometric, as in build plan Task 8 (`sx = (x − y)·0.866·s`, `sy = (x + y)·0.5·s`, `s` fitted to the panel). Implement the projection as one function `project(x, y)` in `map/projection.ts` so the map can switch to flat top-down by changing one line (`sx = x·s, sy = y·s`) if the team decides on that. Do **not** add a toggle button.

**Layers, bottom to top:**
1. Floor: `--surface-sunk`.
2. Zones: `--zone-fill` parallelograms, 1px `--border`, name in `--t-label` `--zone-label`, uppercase, letter-spacing 0.04em, placed at the zone's front-left corner.
3. Racks (RESERVE, FORWARD): `--rack` blocks with **3 thin level bars** stacked on the front face. Each bar's fill is `--idle` at full stock, then `--warn-fill` below 30 min cover, then `--danger-fill` below `RUNOUT_ALERT_MIN`. The level number (L1–L3) is in 13 px beside each bar.
4. Task arrows: dashed 2px `--primary` arrow from `src` to `dst` for each applied task, with a small label "8 × MILO".
5. Missing segment: solid 3px `--danger` line between src and dst with a `triangle-alert` icon at its midpoint.
6. Trolleys (see below).
7. Selection highlight: a 3px `--primary` ring on the selected trolley or rack, plus a `--primary-tint` glow on search hits.

**Trolley icon (48×48 px hit area, 32 px visual):**
- Rounded square in the status colour: moving `--moving`, idle `--idle`, last seen: white fill with a 2px dashed `--warn` border.
- Inside: the trolley id ("T1") in white 14/700 (in `--warn` for last seen).
- Badge at the top-right corner: carton count in a white pill with `--ink` text ("8").
- Under the icon, a one-line label in 13 px `--ink-muted`: "Idle 45 s" / "Moving" / "Last seen 12 s ago".
- Stalled: an extra 3px `--delay` ring around the icon, and the label "Stalled 45 s" in `--delay`.
- Hover: a tooltip with the first 3 SKU lines. Click: opens the trolley drawer.

**Linking card and map:** hovering or focusing a card in "Needs you now" highlights its trolley, rack or segment on the map. The **top card's subject is highlighted by default**, so the eye goes from the button to the place without any click.

**Legend:** bottom-left of the map, one row, 13 px. It is always visible and never collapsible.

### 3.5 Drawers (details on demand, one at a time)

Clicking a trolley, a rack or a search result opens a **drawer that slides over the right column** (400 px, same place), with a `chevron-left` "Back to Needs you now" at the top. Only one drawer is open at a time. `Esc` or Back closes it. The map stays fully visible, so the user never loses context.

**Trolley drawer**
```
‹ Back to Needs you now
T3 · Idle 2 min · RESERVE                      (title + status chip)
Contents                                       (table, 2 columns)
  MILO-24      8
  DETTOL-12    0   (rows with 0 hidden)
Current task   Fetch 8 × MILO-24 → FORWARD · Accepted 40 s ago
Last moves     −1 MILO-24 to FORWARD · 3 min ago   (max 5 lines)
```
No buttons in the trolley drawer. All actions live in the "Needs you now" cards.

**Rack drawer** (the plan's RackPanel): a front-view drawing of the rack, 3 shelves stacked top (L3) to bottom (L1). Each shelf shows its SKU chips with counts ("MILO-24 × 4") and its last movement in 13 px ("−1 MILO-24 to T1 · 12 s ago"). A shelf with a run-out alert gets a `--danger` left edge.

### 3.6 Search ("Find a product…")

- Lives in the top bar, always visible. Placeholder "Find a product, e.g. MILO". Keyboard shortcut `/` focuses it.
- Typing shows a dropdown of matching SKUs. Choosing one (Enter or click) opens a **search drawer** in the right column: `MILO-24 · 20 cartons in 4 places`, then rows like `T3 · Idle · 8` and `FORWARD · Level 2 · 4`, with trolleys first and idle before moving. Every match is highlighted on the map, and a dashed route goes from STAGING to the first result.
- Clicking a row opens that trolley's or rack's drawer.

### 3.7 Connection state

- The top-right indicator shows `● Live 0.4s` (green dot, last update age) while the WebSocket is open.
- If no message arrives for 3 s: an amber banner under the top bar reads `wifi-off  Live feed paused. Showing last known positions. Reconnecting…`, all trolleys render as "last seen", and the client retries every 2 s. The banner disappears on reconnect, followed by a 2 s toast "Live again".
- While loading the first snapshot: the map outline renders with zones, and the right column shows "Connecting to the warehouse…" text. No spinners on the map.

### 3.8 First visit hint (one time)

On the first load only (stored in `localStorage`), a single dismissible line sits above the top card: "Start here: the top card is the most urgent thing. Apply its plan, and the runner's phone gets the task." It has a text button "Got it". There is no multi-step tour.

---

## 4. Simulate (`/simulate`)

**Goal:** the user picks a future, presses one button and reads one sentence of result. It is built last; if Task 9b is not built, hide the "Simulate" link in the top bar.

```
┌ Top bar (same as dashboard, "Simulate" active) ──────────────────────────────────────────┐
│ What if…                                                                                 │
│ ┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐                           │
│ │ Raya promotion   │ │ Month-end rush   │ │ Trolley breakdown│   ← step 1: pick a card    │
│ │ MILO ×2, COKE ×1.5│ │ All ×1.3, wave   │ │ T3 out for 60 min│     (selected = blue ring) │
│ └──────────────────┘ └──────────────────┘ └──────────────────┘                           │
│ ▸ Adjust demand (collapsed: per-SKU sliders 0.5–3.0, horizon 60/120/240 min)             │
│                                         [  Run simulation  ]   ← step 2, the one primary │
├──────────────────────────────────────────────────────────────────────────────────────────┤
│ RESULT (appears after run)                                                               │
│ "TallyChain avoids 42 min of stock-outs and saves RM 1,920 in the next 2 hours."         │  --t-display
│ ┌ 42 min ┐ ┌ RM 1,920 ┐ ┌ 2 reorders ┐                                                 │  3 KPI tiles
│ │stock-out│ │  saved   │ │  avoided   │                                                 │
│ │ avoided │ └──────────┘ └────────────┘                                                 │
│ Chart: MILO-24 at FORWARD, stock over 120 min                                           │
│   grey line = no action, blue line = TallyChain, red band where stock = 0               │
│   SKU switcher: chips for each SKU with a difference (only those)                        │
│ TallyChain's plan in this future: 0:04 Fetch 8 from T3 · 0:09 Move 8 from RESERVE …      │
│                                          [ Use this plan now ]  (secondary)              │
└──────────────────────────────────────────────────────────────────────────────────────────┘
```

- Step 1 is pre-selected ("Raya promotion"), so a first-time user can press **Run simulation** immediately.
- The sliders hide under "Adjust demand" (collapsed), so the default screen has 3 cards and 1 button.
- Chart: inline SVG, two lines only. Grey `#94A3B8` 2px = no action, `--primary` 3px = TallyChain, `--danger-tint` band with a `--danger` top edge where stock is 0. Axis labels are 13 px `--ink-muted`; the y-axis is "Cartons" and the x-axis "Minutes from now". A direct label sits at the right end of each line ("No action", "TallyChain") instead of a legend box.
- The result sentence is generated from numbers: `TallyChain avoids {Δstockout} min of stock-outs and saves RM {rm_saved} in the next {h} hours.` If Δ = 0, show `Both strategies cope with this future. No stock-outs expected.`
- While running (< 1 s expected): the button shows "Running…" and is disabled. The previous result is dimmed to 40%, not removed.

---

## 5. Runner app (`/runner`): one task, full screen

**Principle:** the runner is walking with a trolley. They should never need to read more than one line or aim for a small button.

**Flow:**

```
[A] Start shift ──tap──▶ [B] Waiting ──new task──▶ [C] New task ──Accept──▶ [D] Doing ──Done / trolley button──▶ [E] Done ✓ (1.5 s) ──▶ [B]
```

**[A] Start shift** (first open): a full-screen white page with "TallyChain Runner", a name field ("Your name", optional) and one primary 56 px button **Start shift**. The tap unlocks sound and vibration.

**[B] Waiting:** a centred `check` icon in `--ok`, "No tasks right now", and "Your phone will buzz when there is one." in `--ink-muted`. No buttons.

**[C] New task** (phone vibrates 300 ms and beeps):
```
┌────────────────────────────┐
│ NEW TASK            0:12   │  (age, 13px)
│                            │
│ Fetch 8 × MILO-24          │  --t-display, 32px
│ from  T3  (RESERVE)        │  22px
│ to    FORWARD              │  22px
│                            │
│ [ mini-map: route T3 → FWD]│  top-down mini map, 40% height
│                            │
│ ┌────────────────────────┐ │
│ │      Accept task       │ │  primary, 56px, full width, thumb zone
│ └────────────────────────┘ │
└────────────────────────────┘
```

**[D] Doing:** same layout. The header changes to "IN PROGRESS · 0:40" and the primary button becomes **Mark as done**. Below it, a text line reads: "Or press the button on T3." If the task is late (`> TASK_ETA_S`), the timer turns `--warn` with a `clock` icon. There is no scolding text.

**[E] Done:** a full-screen `--ok-tint` page with a large green check and "Done. Nice." for 1.5 s, then back to [B] or the next task.

**Rules:**
- Only the newest open task is shown. If more are queued, a small line under the header reads "+2 more after this".
- 16 px minimum text. Every button is full width, 56 px tall and sits in the bottom 40% of the screen.
- Portrait only, no navigation bar, no settings.
- If the connection is lost: an amber strip at the top reads "Offline. Reconnecting…", and the task stays visible.

---

## 6. Picker app (`/picker`): count a handover with one photo

**Flow:** `[A] Choose place ─▶ [B] Take photo ─▶ [C] Result`

- **[A]** has two large tiles, **STAGING** and **DISPATCH** (each a full-width 96 px card). Tapping one goes to B.
- **[B]** shows "Take a photo of everything on the STAGING table" and one primary **Take photo** button (opens the camera via `capture="environment"`). After the shot, the photo appears as a preview with **Count cartons** (primary) and **Take again** (secondary).
- **[C]** shows one of two results:
  - Match: a green check, "6 cartons. Matches the camera.", and the button **Next handover** (primary).
  - Mismatch: an amber `eye-off` icon, "Photo shows 5, camera shows 6.", and the line "Supervisor has been told." The button is again **Next handover**.
- A footnote in 13 px reads: "Photo stays on the warehouse laptop. Only a fingerprint is stored."

---

## 7. `/connect` (phone setup, reached from the dashboard footer)

This page shows two QR codes side by side: **Runner** and **Picker**. Each encodes `http://<laptop-LAN-IP>:5173/runner` or `/picker`, and the URL is printed underneath. Under them, three numbered steps: "1. Join the same Wi-Fi. 2. Scan. 3. Tap ⋮ → Add to Home screen." Use the `qrcode` npm package, rendered locally (no online QR service). The page has no buttons other than "Back to Live".

---

## 8. Words (UI copy rules)

- Plain words a warehouse supervisor uses: "runs out", "missing", "stalled", "fetch", "move", "reorder". Never "anomaly", "inference", "optimise", "AI-powered" in the UI. (The pitch can say AI; the screen says what to do.)
- Numbers always carry a unit: "4 min", "RM 768", "8 cartons", "45 s".
- Money uses the format `RM 1,032` (space after RM, thousands comma, no decimals on the dashboard).
- Time uses relative format under 1 hour ("12 s ago", "3 min ago"), else clock time `14:05`.
- Location uses the format `FORWARD · Level 2` (zone uppercase, as on the floor plan; level in words).
- Button labels follow the verb + object pattern: Apply plan, Send check, Accept task, Mark as done, Run simulation, Take photo, Count cartons, Next handover, Start shift, Use this plan now.
- Error text says what happened and what the app is doing about it ("Live feed paused. Showing last known positions. Reconnecting…"), never "Error 500".

---

## 9. Accessibility and quality bar (check before calling Task 8/9/9b done)

- [ ] Every text/background pair is one of the token pairs listed in 2.1 (all ≥ 4.5:1). No new colours without measuring.
- [ ] Every status is shown with colour **and** icon **and** word.
- [ ] Exactly one primary button per region: dashboard right column top card; Simulate "Run simulation"; one per phone screen.
- [ ] Keyboard: Tab reaches search, each card's button, "Why?", and each trolley on the map (trolleys are `<g role="button" tabindex="0" aria-label="T3, idle 2 minutes, 8 cartons">`). Enter opens the drawer. Esc closes it. `:focus-visible` ring always shows.
- [ ] Every tap target is ≥ 44×44 px (56 px for phone primaries).
- [ ] Reduced motion disables every animation.
- [ ] Fonts and QR are bundled locally; the app works with the internet unplugged (LAN only).
- [ ] At 1366×768, the dashboard shows the status strip, the full map and the top card without scrolling.
- [ ] With the simulator demo running, a person who has never seen the app can say within 5 seconds what the most urgent problem is and which button to press. Test this on a teammate.

---

## 10. Mapping to the build plan

| Build plan item | This spec |
|---|---|
| Task 8 `FloorMap.tsx`, `Trolley.tsx`, `Route.tsx` | Section 3.4 (+ `map/projection.ts`) |
| Task 8 `AlertList.tsx` + `StrategyPanel.tsx` | Merged into "Needs you now", section 3.3 (files may stay separate: `AlertList` renders cards, `StrategyPanel` renders the plan card and "Why?") |
| Task 8 `TrolleyPanel.tsx`, `RackPanel.tsx` | Drawers, section 3.5 |
| Task 8 `SearchBar.tsx` | Section 3.6 |
| Task 8 colours "moving blue, idle purple, last_seen amber" | **Replaced** by tokens in 2.1 (idle = slate `--idle`) |
| Task 8 "zones pulse red" | **Replaced**: steady red outline + one pulse on first appearance (2.5) |
| Task 9 Runner / Picker | Sections 5 and 6 |
| Task 9b `/simulate` | Section 4 |
| New: `web/src/styles/tokens.css`, `web/src/pages/Connect.tsx`, `web/src/map/projection.ts` | Sections 2, 7, 3.4 |
| New deps | `@fontsource/inter`, `lucide-react`, `qrcode` |
