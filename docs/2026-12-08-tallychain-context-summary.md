# TallyChain: Context Summary (read this first)

> **For a new conversation or another AI (e.g. Tencent CodeBuddy).** This file summarises a long planning conversation held on 7–8 Dec 2026, so you do not need it. Read the three files in this order:
> 1. **This file**: why we are building it, what was decided, and what is still open.
> 2. `docs/superpowers/plans/2026-12-08-tallychain.md`: **the build plan** (what to build, task by task, with tests). It wins on data, routes and logic.
> 3. `docs/design/2026-12-08-tallychain-frontend-design.md`: **the front-end design** (look, layout, colours, wording, user flow). It wins on anything visual.
>
> If they disagree with anything older (the PRD/TRD pages on claude.ai, earlier sketches, Telegram/WhatsApp ideas), these three files win. The PRD/TRD links in the plan are private and out of date; you do not need them.
>
> The plan's first line mentions "superpowers" skills. Those exist only in Claude Code. Any other AI should ignore that line and simply follow the tasks in order, writing each task's tests first.

---

## 1. The competition

- **Event:** AI NXT 2026, **Challenge 03: Real-Time Goods and Inventory Tracking** (https://krackeddevs.com/ainxt/challenges/goods-tracking).
- **Organisers / sponsors:** U Mobile EIP, KrackedDevs, Tencent Cloud. The sponsor-provided coding AI is **Tencent CodeBuddy**.
- **Organiser theme (paraphrased; exact wording not verified):** *Malaysia doesn't have an AI ideas problem, it has an AI deployment problem.* So the judges reward something that **works live on real hardware** and could be **deployed** by a real company, not a slideshow.
- **Build time:** about **1.5 days**. Hardware can only be collected **9 Dec 2026, 10:00** (MakerHub was closed on 8 Dec). Everything that does not need hardware is built on the night of 8 Dec using phone cameras and a simulator.

## 2. The team

| Person | Background | Role |
|---|---|---|
| **The user (you)** | AI / software | Builds the full spec: vision, backend, web app, firmware |
| Teammate A | Business | FMCG customer interview (one quote, three numbers), problem + business slides, answer for "why not just use the WMS?", presenter |
| Teammate B | Business | Prints markers and floor plan, labels cartons, writes the demo script, collects hardware at 10:00, plays the runner in the demo |

## 3. The problem (who has it, and why)

- **Customer:** large Malaysian companies that run their **own FMCG warehouses** (fast-moving consumer goods: Milo, Dettol, Maggi, Coke, Pampers). **Not** e-commerce sellers (Shopee/TikTok). That target was explicitly rejected.
- **Why FMCG:** stock moves constantly (every few seconds) between reserve racks, forward pick faces, trolleys, staging and dispatch. A WMS records where stock *should* be. Between scans nobody knows where it *really* is.
- **What goes wrong today:**
  - Cartons sit forgotten on idle trolleys (hidden stock), while the pick face runs empty and someone reorders stock the warehouse already has.
  - Trolleys stall in aisles, and nobody notices until an order is late.
  - Cartons go missing between a trolley and staging, and nobody can say where.
- **Positioning:** TallyChain is a **layer on top of the existing WMS**, not a replacement. It is the "eyes" that see real-time movement and the "brain" that suggests the fix.
- The user insisted we **solve a real problem, not invent one**. Teammate A's interview with an FMCG warehouse person is meant to prove the problem with a real quote and numbers.

## 4. The product: TallyChain

**One sentence:** An AI camera watches every trolley and carton in the warehouse, a live map shows where each trolley is, whether it is moving or idle and what is on it, and TallyChain spots shortages and delays early and tells a runner exactly what to fetch, before anyone reorders.

**Features (all in the build plan):**
1. **Live map**, tilted (isometric) by default, of the whole warehouse: zones RESERVE → FORWARD → AISLE → STAGING → DISPATCH, racks with 3 shelf levels, trolleys T1–T3.
2. **Trolley tracking:** location, moving / idle / last-seen, and contents (SKU × qty).
3. **Carton tracking:** which zone, which trolley, and **which shelf level** it came from (a second camera faces the racks; markers sit on each shelf edge).
4. **Shortage detection:** forecast of when a pick face runs out, which ignores planned pick waves.
5. **Delay detection:** stalled trolley in the aisle, task running late, trolley waiting too long in staging.
6. **Missing carton alerts** with RM value at risk.
7. **Strategy (rebalance + replenish):** the "fetch → move → reorder" ladder. First take stock from an idle trolley, then from the reserve rack (never below a safety floor), and only then reorder. It also moves idle empty trolleys to where they are needed. It shows a before → after score.
8. **Runner phone app:** one task at a time, full screen, vibrates, Accept / Done; or the runner presses a physical button on the smart trolley.
9. **Picker phone app:** photo of a handover → carton count → mismatch alert.
10. **What-if simulator (模拟):** "what if Raya promotion doubles Milo demand?" It compares no action vs the TallyChain strategy. **Optional, built last** (see section 7).

**What "AI" means here:** computer vision (ArUco marker detection + camera geometry) plus forecasting and rule-based optimisation in Python. **An LLM never computes a number.** It may only turn an already-computed plan into a plain-language explanation.

## 5. Hardware and setup

- **Demo board:** 120 × 75 cm foam board laid out as a mini warehouse. About 40 small identical boxes act as FMCG cartons, each with an ArUco marker **on top and on the front**. 3 trays or toy carts are trolleys. 2 mini Daiso shelves with **3 levels** each are the RESERVE and FORWARD racks.
- **Cameras:**
  - **Overhead camera** (USB webcam about 110–120 cm above the board) for trolley and carton positions.
  - **Rack camera** (second webcam or a phone on a stand, about 50 cm in front of the racks) for the shelf level.
  - Tonight both cameras are phones (DroidCam / IP Webcam).
- **Smart trolley (ESP32):** button + RGB LED. Blue = task waiting, green = done.
- **Smart pick face (ESP32 + 5 kg load cell + HX711):** sits under the stacked cartons at FORWARD. Pitch line: *"cameras see the top, weight sees the whole stack."* Each box gets about 100 g of rice so the weight steps clearly.
- **Laptop** runs everything (vision, backend, web app). **Images never leave the laptop.** Only counts, IDs, positions and photo hashes are sent anywhere (PDPA).
- **Cloud (optional, last):** Tencent Cloud Lighthouse (Malaysia region) mirrors the dashboard over a **U Mobile 5G** hotspot. This shows the sponsors' stack.
- **Shopping list:** `TallyChain shopping list.pdf` (MakerHub for electronics, a mall for webcam, shelves, boxes and board). Rough budget is RM 200–400, and prices are unverified.

## 6. Tech stack (summary; details in the plan)

Python 3.11, OpenCV `cv2.aruco` (`DICT_4X4_250`), FastAPI + Uvicorn, SQLite event log, WebSocket, pytest · React 18 + Vite + TypeScript, SVG isometric map, phone pages as a simple web app (Add to Home screen) · ESP32 Arduino (HX711, button, LED) · optional Tencent Cloud Lighthouse.

## 7. Decisions made in the conversation (final unless the user changes them)

| # | Decision |
|---|---|
| 1 | Target = **large companies with their own FMCG warehouses**, not e-commerce sellers. |
| 2 | **No Telegram or WhatsApp.** Every alert and task goes through the TallyChain app itself (dashboard + runner/picker phone pages). |
| 3 | The team builds the **full spec, including hardware** (ESP32 trolley, load cell, cameras). Judges value working hardware. |
| 4 | **Shelf levels are tracked** with a front-facing rack camera + level markers on each shelf (IDs 20–31). |
| 5 | **What-if simulator = optional, built LAST.** Build it only after everything else passes a full run, and only when the user decides to. Nothing depends on it. |
| 6 | **Map view = tilted (isometric) for now.** The user decides on Day 2, during hardware work, whether to switch to flat top-down (a one-line change in `map/projection.ts`). |
| 7 | **Front-end principles:** (a) simple, high colour contrast, **light theme**; (b) a clear UX flow: the user always knows where to start, with no wall of buttons and one main button per area; (c) follow a proper design system. The "Impeccable" design skill was requested but is not installed, so the design file follows equivalent rules. |
| 8 | Deterministic Python does all stock maths; an LLM only explains. |
| 9 | Code freeze at hour 20 of the build. Then rehearse and record a backup video. |
| 10 | If time runs short, cut in this order: cloud (Task 12) → what-if (Task 9b) → picker photo → load cell. |

## 8. Build order and timing (from the plan)

| When | Tasks | Goal |
|---|---|---|
| Night of 8 Dec | 1 setup + markers · 2, 2b vision (phones) · 3, 4 trolley + carton brain · 7 API + simulator · 8 live map | **Map shows trolleys moving with contents.** First full run, then sleep. |
| 9 Dec before 10:00 | 5 forecast · 6 ladder · 6b delays + strategy · 9 runner/picker apps | Alerts, strategy and phone apps working on simulator data |
| 9 Dec from 10:00 | 10 webcam + board · 11 ESP32 firmware | Real hardware in |
| 9 Dec if time | 12 cloud · 9b what-if (only if the user says so) | Extras |
| Hour 20+ | 13 freeze, backup video, rehearse 10 times | Demo ready |

## 9. The demo story (what the judges should see)

1. Normal flow: a trolley picks Milo from FORWARD and rolls to STAGING. The map follows it live.
2. A judge takes a carton from **FORWARD level 2**. The rack panel shows "−1 MILO-24 from L2".
3. A judge hides a carton from a trolley. A red "missing" line appears with RM at risk.
4. A judge grabs several cartons from FORWARD. TallyChain shows "runs out in 4 min" and "fetch 8 from idle T3 instead of reordering". The runner's phone buzzes, the T3 LED turns blue, the runner moves it and presses the button, and the map turns green.
5. A judge covers a trolley marker. It turns amber ("last seen 12 s ago"), not lost.
6. T2 stops in the aisle. An orange "stalled" ring appears and a check task shows up.
7. (Only if built) Simulate "Raya promotion" to show stock-outs avoided and RM saved.

Backup: `python -m sim.simulator --scenario demo` replays the story without cameras. Rehearse switching to it in under 10 seconds.

## 10. Research behind the idea (short)

From a deep-research pass on similar projects and a GS1 IoT hackathon casebook, the winning patterns we copied:
- the judge can interact with the live demo
- real customer validation (an interview quote and numbers)
- an RM value attached to every error
- manage by exception: the screen is calm until something is wrong
- cheap state signals such as a physical button instead of expensive sensors

## 11. Open items (not done yet)

- **No code has been written yet.** The next step is Task 1 (repo, config, markers), so Teammate B can print marker sheets.
- **Map view** decision: Day 2 (see decision 6).
- **What-if simulator**: decide after everything else passes (see decision 5).
- The **demo simulator script** is only described in one sentence in Task 7. Whoever builds it should write a timed scenario (what happens at each second) and keep the Task 7/8 verify steps consistent with it.
- PRD/TRD on claude.ai are **out of date** (they mention Telegram/WhatsApp). Ignore them, or update them later for the slides.
- Shop prices are rough and unverified; call shops before going.
- Teammate A's FMCG interview is not done yet. The pitch needs its quote and numbers.

## 12. Other files from the conversation

| File | What it is |
|---|---|
| `TallyChain shopping list.pdf` | What to buy at MakerHub and the mall, with a checkbox per item |
| `tallychain_prototype_v2.svg` | Isometric sketch of the demo board with labelled hardware (for teammates) |
| `research_notes/…`, `reports/Stock on wheels similar projects.md` | Background research on similar products and papers |
