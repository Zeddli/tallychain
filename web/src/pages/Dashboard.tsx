/* /dashboard — the main screen (design section 3).
   Reading order: status strip → top card of "Needs you now" → the map, where
   the top card's subject is already highlighted. */

import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronLeft, TriangleAlert, WifiOff, Map as MapIcon } from "lucide-react";
/* the three.js chunk (three + react-three-fiber + drei) loads on demand */
const Map3D = lazy(() => import("../map/Map3D"));
import { apiGet, apiPost } from "../api";
import AlertList from "../panels/AlertList";
import RackPanel from "../panels/RackPanel";
import SearchBar from "../panels/SearchBar";
import StockOverview from "../panels/StockOverview";
import StrategyPanel from "../panels/StrategyPanel";
import TrolleyPanel from "../panels/TrolleyPanel";
import { fmtPlace, fmtRM } from "../format";
import { store, useTally, type MoveEntry } from "../state";
import type { Alert, SearchRow } from "../types";

type Drawer =
  | { kind: "trolley"; id: string }
  | { kind: "rack"; name: string }
  | { kind: "search"; sku: string };

const HINT_KEY = "tallychain-hint-seen";

function alertSubject(a: Alert, rackIds: Set<string>): string | null {
  const trolley = a.text.match(/\bT\d\b/);
  if (trolley) return trolley[0];
  if (a.location && rackIds.has(a.location)) return a.location;
  return null;
}

export default function Dashboard() {
  const tally = useTally();
  const [nowMs, setNowMs] = useState(Date.now());
  const [drawer, setDrawer] = useState<Drawer | null>(null);
  const [hoverAlert, setHoverAlert] = useState<Alert | null>(null);
  const [searchRows, setSearchRows] = useState<SearchRow[] | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [hintSeen, setHintSeen] = useState(() => window.localStorage.getItem(HINT_KEY) === "1");
  // first-run hint until racks are calibrated in /setup
  const [needsSetup, setNeedsSetup] = useState(false);
  const prevStatus = useRef(tally.status);

  useEffect(() => {
    store.connect();
    const i = window.setInterval(() => setNowMs(Date.now()), 200);
    apiGet<{ racks: unknown[] }>("/calibration/racks")
      .then(() => setNeedsSetup(false))
      .catch(() => setNeedsSetup(false));
    return () => window.clearInterval(i);
  }, []);

  // "Live again" toast after a paused period reconnects (design 3.7).
  useEffect(() => {
    if (prevStatus.current === "paused" && tally.status === "live") {
      setToast("Live again");
      const t = window.setTimeout(() => setToast(null), 2000);
      prevStatus.current = tally.status;
      return () => window.clearTimeout(t);
    }
    prevStatus.current = tally.status;
  }, [tally.status]);

  // Esc closes the drawer (design 3.5) and clears the search highlight.
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") closeDrawer();
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const data = tally.data;
  const trolleys = data?.trolleys ?? [];
  const cartons = data?.cartons ?? [];
  const alerts = data?.alerts ?? [];
  const tasks = data?.tasks ?? [];
  const racks = data?.racks ?? [];
  const floor = data?.floor ?? null;
  const rackIds = useMemo(() => new Set(racks.map((r) => r.id)), [racks]);

  const problemCount = alerts.length;
  const rmAtRisk = alerts.reduce((acc, a) => acc + a.rm_at_risk, 0);
  const cartonsTracked = cartons.filter((c) => !c.missing).length;

  // "Needs you now" sort (top card first) — same sort as AlertList.
  const sortedAlerts = useMemo(
    () => [...alerts].sort((a, b) => b.rm_at_risk - a.rm_at_risk || b.ts - a.ts),
    [alerts]
  );
  const topAlert = sortedAlerts[0] ?? null;
  const focusAlert = hoverAlert ?? topAlert;
  const focusSubject = focusAlert ? alertSubject(focusAlert, rackIds) : null;

  // Search results come from GET /search (backend search.where): trolleys
  // first, idle before moving; rack rows carry the shelf level.
  const searchRowsByKind = useMemo(() => {
    if (searchRows === null) return null;
    return {
      trolleyRows: searchRows.filter((r) => r.kind === "trolley"),
      rackRows: searchRows.filter((r) => r.kind === "rack"),
    };
  }, [searchRows]);

  const highlightIds = useMemo(() => {
    const ids = new Set<string>();
    if (searchRows !== null) {
      for (const r of searchRows) ids.add(r.location);
    }
    if (focusSubject) ids.add(focusSubject);
    return ids;
  }, [searchRows, focusSubject]);

  const skus = useMemo(
    () => [...new Set(cartons.map((c) => c.sku))].sort(),
    [cartons]
  );

  // Rack-bar colours come from the 1 Hz forecast: rate per rack (sum of the
  // SKUs draining it) decides warn/danger per level bar.
  const forecastByRack = useMemo(() => {
    const byRack: Record<string, number> = {};
    for (const f of tally.forecast) {
      byRack[f.location] = (byRack[f.location] ?? 0) + f.rate_per_min;
    }
    return byRack;
  }, [tally.forecast]);

  // Dashed route from the floor centre to the first search result (design 3.6),
  // in floor cm (the 3D map does its own projection).
  const searchRoute = useMemo(() => {
    if (searchRows === null || searchRows.length === 0) return null;
    const first = searchRows[0];
    return {
      from: { x: (floor?.w ?? 120) / 2, y: (floor?.h ?? 75) / 2 },
      to: { x: first.x, y: first.y },
    };
  }, [searchRows, floor]);

  function openSearch(sku: string) {
    setDrawer({ kind: "search", sku });
    setSearchRows(null);
    apiGet<{ sku: string; results: SearchRow[] }>(
      `/search?sku=${encodeURIComponent(sku)}`
    )
      .then((res) => setSearchRows(res.results))
      .catch(() => setSearchRows([]));
  }

  // Closing any drawer clears the search highlight (no stuck pale circles).
  function closeDrawer() {
    setDrawer(null);
    setSearchRows(null);
  }

  // Rebuild the floor plan (POST /floor/regenerate switches to the next
  // layout). Show a short "Scanning floor…" state while the camera pass
  // runs, then apply the result; the 3D map follows the WS updates.
  const [scanningFloor, setScanningFloor] = useState(false);
  function regenerateFloor() {
    if (scanningFloor) return;
    setScanningFloor(true);
    window.setTimeout(() => {
      apiPost<{ floor: { w: number; h: number } }>("/floor/regenerate")
        .then((res) =>
          setToast(
            `Floor plan rebuilt: ${Math.round(res.floor.w)} × ${Math.round(res.floor.h)} cm`
          )
        )
        .catch(() => setToast("Could not rebuild the floor plan"))
        .finally(() => {
          setScanningFloor(false);
          window.setTimeout(() => setToast(null), 2500);
        });
    }, 1500);
  }

  const paused = tally.status === "paused";
  const connecting = tally.status !== "live";

  // Camera feed health (backend {"type": "feed"} per tick): no observation
  // for > LAST_SEEN_AMBER_S (10 s) means the camera stopped, not the socket.
  const feedPaused =
    tally.status === "live" &&
    tally.feed !== null &&
    (tally.feed.cctv_age_s === null || tally.feed.cctv_age_s > 10);

  return (
    <div className="dashboard">
      <header className="topbar">
        <div className="topbar-brand">
          <MapIcon size={20} color="var(--primary)" />
          TallyChain
        </div>
        <nav className="topbar-nav" aria-label="Main">
          <a className="active" href="/dashboard">
            Live
          </a>
          <a href="/whatif">What-if</a>
        </nav>
        <SearchBar skus={skus} onSelectSku={openSearch} />
        <div className="topbar-conn">
          {tally.status === "live" && tally.lastUpdateMs !== null && feedPaused && (
            <>
              <span className="conn-dot paused" aria-hidden="true" />
              Camera feed paused
            </>
          )}
          {tally.status === "live" && tally.lastUpdateMs !== null && !feedPaused && (
            <>
              <span className="conn-dot" aria-hidden="true" />
              Live {((nowMs - tally.lastUpdateMs) / 1000).toFixed(1)}s
            </>
          )}
          {tally.status === "connecting" && <>Connecting…</>}
          {paused && (
            <>
              <span className="conn-dot paused" aria-hidden="true" />
              Reconnecting…
            </>
          )}
        </div>
      </header>

      {/* status strip: one sentence, is anything wrong */}
      <div className={`status-strip ${problemCount > 0 ? "problem" : "ok"}`}>
        {problemCount > 0 ? (
          <>
            <TriangleAlert size={20} />
            {problemCount} {problemCount === 1 ? "thing needs" : "things need"} you ·{" "}
            {fmtRM(rmAtRisk)} at risk
          </>
        ) : tally.status === "connecting" ? (
          <>Connecting to the warehouse…</>
        ) : (
          <>
            <Check size={20} />
            All clear · {trolleys.length} {trolleys.length === 1 ? "trolley" : "trolleys"} ready · {cartonsTracked} cartons tracked
          </>
        )}
      </div>

      {paused && (
        <div className="banner-warn">
          <WifiOff size={20} />
          Live feed paused. Showing last known positions. Reconnecting…
        </div>
      )}

      <div className="main">
        <div className="map-wrap">
          <div className="map-area">
            <Suspense fallback={<div className="map-loading">Loading 3D map…</div>}>
              <Map3D
                trolleys={trolleys}
                cartons={cartons}
                alerts={alerts}
                tasks={tasks}
                racks={racks}
                paused={paused}
                nowMs={nowMs}
                forecastByRack={forecastByRack}
                floor={floor}
                selectedTrolleyId={drawer?.kind === "trolley" ? drawer.id : null}
                highlightIds={highlightIds}
                extraRoute={searchRoute}
                onSelectTrolley={(id) => setDrawer({ kind: "trolley", id })}
                onSelectRack={(name) => setDrawer({ kind: "rack", name })}
                onRegenerateFloor={regenerateFloor}
                floorScanning={scanningFloor}
              />
            </Suspense>
          </div>
        </div>

        <aside className="right-col" aria-label="Needs you now">
          {drawer === null ? (
            <>
              {needsSetup && (
                <div className="hint-line">
                  <span>
                    No racks set up yet. Open <strong>Set up racks</strong> (in
                    the footer) to draw them on the table camera.
                  </span>
                  <a className="btn btn-text" href="/setup">
                    Set up racks
                  </a>
                </div>
              )}
              {!hintSeen && (
                <div className="hint-line">
                  <span>
                    Start here: the top card is the most urgent thing. Apply its
                    plan, and the runner's phone gets the task.
                  </span>
                  <button
                    type="button"
                    className="btn btn-text"
                    onClick={() => {
                      window.localStorage.setItem(HINT_KEY, "1");
                      setHintSeen(true);
                    }}
                  >
                    Got it
                  </button>
                </div>
              )}
              {data !== null && (
                <StockOverview
                  cartons={cartons}
                  racks={racks}
                  trolleys={trolleys}
                  alerts={alerts}
                  onOpenSku={openSearch}
                />
              )}
              <h2>Needs you now</h2>
              <StrategyPanel planState={tally.planState} />
              {connecting && data === null ? (
                <div className="card">
                  <div className="t-body" style={{ color: "var(--ink-muted)" }}>
                    Connecting to the warehouse…
                  </div>
                </div>
              ) : alerts.length === 0 && tasks.length === 0 && tally.status === "connecting" ? (
                <div className="card empty-state">
                  <Check size={32} />
                  <span className="t-title">All clear</span>
                  <span className="t-body">TallyChain will put the next problem here.</span>
                </div>
              ) : (
                <AlertList alerts={alerts} tasks={tasks} nowMs={nowMs} onHoverCard={setHoverAlert} />
              )}
            </>
          ) : drawer.kind === "trolley" ? (
            <>
              <button type="button" className="btn btn-text drawer-back" onClick={closeDrawer}>
                <ChevronLeft size={20} /> Back to Needs you now
              </button>
              {(() => {
                const t = trolleys.find((t) => t.id === drawer.id);
                if (!t)
                  return (
                    <div className="card">
                      <div className="t-body" style={{ color: "var(--ink-muted)" }}>
                        This trolley has not been seen yet.
                      </div>
                    </div>
                  );
                return (
                  <TrolleyPanel
                    trolley={t}
                    tasks={tasks}
                    moves={tally.moves as MoveEntry[]}
                    nowMs={nowMs}
                  />
                );
              })()}
            </>
          ) : drawer.kind === "rack" ? (
            <>
              <button type="button" className="btn btn-text drawer-back" onClick={closeDrawer}>
                <ChevronLeft size={20} /> Back to Needs you now
              </button>
              <RackPanel
                name={drawer.name}
                cartons={cartons}
                alerts={alerts}
                moves={tally.moves as MoveEntry[]}
                nowMs={nowMs}
              />
            </>
          ) : (
            <>
              <button type="button" className="btn btn-text drawer-back" onClick={closeDrawer}>
                <ChevronLeft size={20} /> Back to Needs you now
              </button>
              <SearchDrawer sku={drawer.sku} rows={searchRowsByKind} onOpenTrolley={(id) => setDrawer({ kind: "trolley", id })} onOpenRack={(name) => setDrawer({ kind: "rack", name })} />
            </>
          )}
        </aside>
      </div>

      <footer className="footer">
        {/* /connect: QR codes for the runner and picker phones */}
        <a className="btn btn-text" href="/connect">
          Connect phones
        </a>
        <a className="btn btn-text" href="/setup">
          Set up racks
        </a>
        <span>Live camera · every carton tracked</span>
      </footer>

      {toast && <div className="toast">{toast}</div>}
    </div>
  );
}

function SearchDrawer({
  sku,
  rows,
  onOpenTrolley,
  onOpenRack,
}: {
  sku: string;
  rows: {
    trolleyRows: SearchRow[];
    rackRows: SearchRow[];
  } | null;
  onOpenTrolley: (id: string) => void;
  onOpenRack: (name: string) => void;
}) {
  if (rows === null) {
    return (
      <div className="drawer">
        <div className="drawer-title">
          <span className="t-title">{sku}</span>
        </div>
        <div className="t-body" style={{ color: "var(--ink-muted)" }}>
          Searching…
        </div>
      </div>
    );
  }
  const places = rows.trolleyRows.length + rows.rackRows.length;
  const total = [...rows.trolleyRows, ...rows.rackRows].reduce((a, r) => a + r.qty, 0);
  const STATUS_WORD: Record<string, string> = { moving: "Moving", idle: "Idle", last_seen: "Last seen" };
  return (
    <div className="drawer">
      <div className="drawer-title">
        <span className="t-title">{sku}</span>
        <span className="t-body" style={{ color: "var(--ink-muted)" }}>
          {total} cartons in {places} {places === 1 ? "place" : "places"}
        </span>
      </div>
      {places === 0 && (
        <div className="t-body" style={{ color: "var(--ink-muted)" }}>
          None found right now.
        </div>
      )}
      {rows.trolleyRows.map((r) => (
        <button
          type="button"
          key={r.location}
          className="search-row"
          onClick={() => onOpenTrolley(r.location)}
        >
          <strong>{r.location}</strong>
          <span className="t-small">{STATUS_WORD[r.status ?? ""] ?? ""}</span>
          <span>{r.qty}</span>
        </button>
      ))}
      {rows.rackRows.map((r) => (
        <button
          type="button"
          key={`${r.location}-${r.level}`}
          className="search-row"
          onClick={() => onOpenRack(r.location)}
        >
          <strong>{fmtPlace(r.location)}</strong>
          {r.level != null && <span className="t-small">Level {r.level}</span>}
          <span>{r.qty}</span>
        </button>
      ))}
    </div>
  );
}
