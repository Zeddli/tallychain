/* /dashboard — the main screen (design section 3).
   Reading order: status strip → top card of "Needs you now" → the map, where
   the top card's subject is already highlighted. */

import { useEffect, useMemo, useRef, useState } from "react";
import { Check, ChevronLeft, TriangleAlert, WifiOff, Map as MapIcon } from "lucide-react";
import FloorMap from "../map/FloorMap";
import { project, zoneCentreX } from "../map/projection";
import AlertList from "../panels/AlertList";
import RackPanel from "../panels/RackPanel";
import SearchBar from "../panels/SearchBar";
import StrategyPanel from "../panels/StrategyPanel";
import TrolleyPanel from "../panels/TrolleyPanel";
import { fmtRM } from "../format";
import { store, useTally, type MoveEntry } from "../state";
import type { Alert } from "../types";

type Drawer =
  | { kind: "trolley"; id: string }
  | { kind: "rack"; name: string }
  | { kind: "search"; sku: string };

const HINT_KEY = "tallychain-hint-seen";

function alertSubject(a: Alert): string | null {
  const trolley = a.text.match(/\bT\d\b/);
  if (trolley) return trolley[0];
  if (a.location && a.location in KNOWN_ZONES_PLACEHOLDER) return a.location;
  return null;
}
const KNOWN_ZONES_PLACEHOLDER: Record<string, true> = {
  RESERVE: true,
  FORWARD: true,
  AISLE: true,
  STAGING: true,
  DISPATCH: true,
};

export default function Dashboard() {
  const tally = useTally();
  const [nowMs, setNowMs] = useState(Date.now());
  const [drawer, setDrawer] = useState<Drawer | null>(null);
  const [hoverAlert, setHoverAlert] = useState<Alert | null>(null);
  const [searchSku, setSearchSku] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [hintSeen, setHintSeen] = useState(() => window.localStorage.getItem(HINT_KEY) === "1");
  const prevStatus = useRef(tally.status);

  useEffect(() => {
    store.connect();
    const i = window.setInterval(() => setNowMs(Date.now()), 200);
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

  // Esc closes the drawer (design 3.5).
  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === "Escape") setDrawer(null);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const data = tally.data;
  const trolleys = data?.trolleys ?? [];
  const cartons = data?.cartons ?? [];
  const alerts = data?.alerts ?? [];
  const tasks = data?.tasks ?? [];
  const zones = data?.zones ?? {};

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
  const focusSubject = focusAlert ? alertSubject(focusAlert) : null;

  // Search results for the drawer + map highlights.
  const searchRows = useMemo(() => {
    if (searchSku === null) return null;
    const trolleyRows = trolleys
      .filter((t) => (t.contents[searchSku] ?? 0) > 0)
      .sort((a, b) => (a.status === "idle" ? -1 : 1) - (b.status === "idle" ? -1 : 1))
      .map((t) => ({
        kind: "trolley" as const,
        id: t.id,
        status: t.status,
        qty: t.contents[searchSku],
      }));
    const zoneCounts = new Map<string, Map<number | null, number>>();
    for (const c of cartons) {
      if (c.missing || c.sku !== searchSku) continue;
      if (trolleys.some((t) => t.id === c.location)) continue;
      const byLevel = zoneCounts.get(c.location) ?? new Map<number | null, number>();
      byLevel.set(c.level ?? null, (byLevel.get(c.level ?? null) ?? 0) + 1);
      zoneCounts.set(c.location, byLevel);
    }
    const zoneRows = [...zoneCounts.entries()].flatMap(([zone, byLevel]) =>
      [...byLevel.entries()].map(([level, qty]) => ({ kind: "zone" as const, zone, level, qty }))
    );
    return { trolleyRows, zoneRows };
  }, [searchSku, trolleys, cartons]);

  const highlightIds = useMemo(() => {
    const ids = new Set<string>();
    if (searchSku !== null) {
      for (const t of trolleys) if ((t.contents[searchSku] ?? 0) > 0) ids.add(t.id);
      for (const c of cartons) if (!c.missing && c.sku === searchSku) ids.add(c.location);
      const zoneNames = ["RESERVE", "FORWARD", "AISLE", "STAGING", "DISPATCH"];
      for (const c of cartons) {
        if (!c.missing && c.sku === searchSku && !trolleys.some((t) => t.id === c.location)) {
          const z = c.location.split("/")[0];
          if (zoneNames.includes(z)) ids.add(z);
        }
      }
    }
    if (focusSubject) ids.add(focusSubject);
    return ids;
  }, [searchSku, trolleys, cartons, focusSubject]);

  const skus = useMemo(
    () => [...new Set(cartons.map((c) => c.sku))].sort(),
    [cartons]
  );

  // Dashed route from STAGING to the first search result (design 3.6).
  const searchRoute = useMemo(() => {
    if (searchSku === null || searchRows === null) return null;
    const firstTrolley = searchRows.trolleyRows[0];
    const firstZone = firstTrolley === undefined ? searchRows.zoneRows[0] : undefined;
    if (firstTrolley === undefined && firstZone === undefined) return null;
    const from = project(zoneCentreX(zones, "STAGING"), 37.5, 1);
    let to;
    if (firstTrolley !== undefined) {
      const t = trolleys.find((x) => x.id === firstTrolley.id);
      if (!t) return null;
      to = project(t.x, t.y, 1);
    } else if (firstZone !== undefined) {
      to = project(zoneCentreX(zones, firstZone.zone), 37.5, 1);
    } else {
      return null;
    }
    return { from, to };
  }, [searchSku, searchRows, trolleys, zones]);

  function openSearch(sku: string) {
    setSearchSku(sku);
    setDrawer({ kind: "search", sku });
  }

  const paused = tally.status === "paused";
  const connecting = tally.status !== "live";

  return (
    <div className="dashboard">
      <header className="topbar">
        <div className="topbar-brand">
          <MapIcon size={20} color="var(--primary)" />
          TallyChain
        </div>
        <nav className="topbar-nav" aria-label="Main">
          {/* /simulate arrives with Task 9b; the link stays hidden until then */}
          <a className="active" href="/dashboard">
            Live
          </a>
        </nav>
        <SearchBar skus={skus} onSelectSku={openSearch} />
        <div className="topbar-conn">
          {tally.status === "live" && tally.lastUpdateMs !== null && (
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
            All clear · {trolleys.length} trolleys moving stock · {cartonsTracked} cartons tracked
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
          <FloorMap
            trolleys={trolleys}
            cartons={cartons}
            alerts={alerts}
            tasks={tasks}
            zones={zones}
            paused={paused}
            nowMs={nowMs}
            selectedTrolleyId={drawer?.kind === "trolley" ? drawer.id : null}
            highlightIds={highlightIds}
            extraRoute={searchRoute}
            onSelectTrolley={(id) => setDrawer({ kind: "trolley", id })}
            onSelectRack={(name) => setDrawer({ kind: "rack", name })}
          />
        </div>

        <aside className="right-col" aria-label="Needs you now">
          {drawer === null ? (
            <>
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
              <button type="button" className="btn btn-text drawer-back" onClick={() => setDrawer(null)}>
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
              <button type="button" className="btn btn-text drawer-back" onClick={() => setDrawer(null)}>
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
              <button type="button" className="btn btn-text drawer-back" onClick={() => setDrawer(null)}>
                <ChevronLeft size={20} /> Back to Needs you now
              </button>
              <SearchDrawer sku={drawer.sku} rows={searchRows} onOpenTrolley={(id) => setDrawer({ kind: "trolley", id })} onOpenRack={(name) => setDrawer({ kind: "rack", name })} />
            </>
          )}
        </aside>
      </div>

      <footer className="footer">
        {/* /connect (QR codes) arrives with Task 9 */}
        <span>Connect phones</span>
        <span>Demo data: Live camera</span>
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
    trolleyRows: { kind: "trolley"; id: string; status: string; qty: number }[];
    zoneRows: { kind: "zone"; zone: string; level: number | null; qty: number }[];
  } | null;
  onOpenTrolley: (id: string) => void;
  onOpenRack: (name: string) => void;
}) {
  if (rows === null) return null;
  const places = rows.trolleyRows.length + rows.zoneRows.length;
  const total = [...rows.trolleyRows, ...rows.zoneRows].reduce((a, r) => a + r.qty, 0);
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
          key={r.id}
          className="search-row"
          onClick={() => onOpenTrolley(r.id)}
        >
          <strong>{r.id}</strong>
          <span className="t-small">{STATUS_WORD[r.status] ?? r.status}</span>
          <span>{r.qty}</span>
        </button>
      ))}
      {rows.zoneRows.map((r) => (
        <button
          type="button"
          key={`${r.zone}-${r.level}`}
          className="search-row"
          onClick={() => onOpenRack(r.zone)}
        >
          <strong>{r.zone}</strong>
          {r.level !== null && <span className="t-small">Level {r.level}</span>}
          <span>{r.qty}</span>
        </button>
      ))}
    </div>
  );
}
