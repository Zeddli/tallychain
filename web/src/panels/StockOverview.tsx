/* Warehouse stock (right column): one row per SKU, live counts per rack,
   cartons riding trolleys, and missing cartons — so the whole warehouse is
   visible at a glance, not just the pick face. Counts that change flash
   briefly (1.2 s) so a carton moving "Rack A → On trolleys" is visible on
   stage; disabled under prefers-reduced-motion by the global motion rule. */

import { useEffect, useMemo, useRef, useState } from "react";
import { Truck } from "lucide-react";
import { fmtPlace } from "../format";
import type { Alert, Carton, Rack, Trolley } from "../types";

const FLASH_MS = 1200;

interface Props {
  cartons: Carton[];
  racks: Rack[];
  trolleys: Trolley[];
  alerts: Alert[];
  onOpenSku: (sku: string) => void;
}

/* Shortage / runout alerts are the backend's pick-face rule (main.py
   detect_shortage, forecast.runout_alerts); the sku is recoverable from the
   stable alert id "shortage-{sku}-{rack}" / "runout-{sku}-{rack}". */
function alertSku(a: Alert, rackId: string): string | null {
  for (const prefix of ["shortage-", "runout-"]) {
    if (a.id.startsWith(prefix) && a.id.endsWith(`-${rackId}`)) {
      return a.id.slice(prefix.length, a.id.length - rackId.length - 1);
    }
  }
  return null;
}

export default function StockOverview({ cartons, racks, trolleys, alerts, onOpenSku }: Props) {
  const rackIds = useMemo(() => racks.map((r) => r.id), [racks]);
  const trolleyIds = useMemo(() => new Set(trolleys.map((t) => t.id)), [trolleys]);
  const skus = useMemo(() => [...new Set(cartons.map((c) => c.sku))].sort(), [cartons]);

  // counts[`${sku}|${column}`] where column is a rack id, "TROLLEYS",
  // "MISSING" or "TOTAL" — total in the record so it flashes too
  const counts = useMemo(() => {
    const c: Record<string, number> = {};
    for (const sku of skus) {
      for (const rid of rackIds) c[`${sku}|${rid}`] = 0;
      c[`${sku}|TROLLEYS`] = 0;
      c[`${sku}|MISSING`] = 0;
    }
    // per-sku trolley breakdown for the hover tooltip
    const trolleyDetail: Record<string, string[]> = {};
    for (const sku of skus) trolleyDetail[sku] = [];
    for (const carton of cartons) {
      const sku = carton.sku;
      if (carton.missing) {
        c[`${sku}|MISSING`] += 1;
        continue;
      }
      const loc = carton.location;
      if (trolleyIds.has(loc)) {
        c[`${sku}|TROLLEYS`] += 1;
        trolleyDetail[sku].push(loc);
        continue;
      }
      if (rackIds.includes(loc)) {
        c[`${sku}|${loc}`] += 1;
      }
    }
    for (const sku of skus) {
      let row = c[`${sku}|MISSING`];
      for (const rid of rackIds) row += c[`${sku}|${rid}`];
      row += c[`${sku}|TROLLEYS`];
      c[`${sku}|TOTAL`] = row;
    }
    return { counts: c, trolleyDetail };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cartons, rackIds, trolleyIds, skus]);

  // cells whose count changed since the previous tick get a soft flash
  const prevCounts = useRef<Map<string, number>>(new Map());
  const firstRender = useRef(true);
  const [flash, setFlash] = useState<Set<string>>(new Set());
  const countsKey = JSON.stringify(counts.counts);
  useEffect(() => {
    const next = JSON.parse(countsKey) as Record<string, number>;
    const changed = new Set<string>();
    for (const [k, v] of Object.entries(next)) {
      if (prevCounts.current.get(k) !== v) changed.add(k);
    }
    prevCounts.current = new Map(Object.entries(next));
    if (firstRender.current || changed.size === 0) {
      firstRender.current = false;
      return;
    }
    setFlash(changed);
    const t = window.setTimeout(() => setFlash(new Set()), FLASH_MS);
    return () => window.clearTimeout(t);
  }, [countsKey]);

  // danger pick-face cells reuse the backend shortage/runout alerts
  const shortageBySkuRack = useMemo(() => {
    const set = new Set<string>();
    for (const a of alerts) {
      if (a.kind !== "shortage" && a.kind !== "runout") continue;
      for (const rid of rackIds) {
        const sku = alertSku(a, rid);
        if (sku !== null) set.add(`${sku}|${rid}`);
      }
    }
    return set;
  }, [alerts, rackIds]);

  const hasMissing = skus.some((sku) => counts.counts[`${sku}|MISSING`] > 0);

  const columnTotal = (col: string) =>
    skus.reduce((acc, sku) => acc + counts.counts[`${sku}|${col}`], 0);

  if (skus.length === 0) return null;

  function cellCls(key: string, extra?: string) {
    return [extra, flash.has(key) ? "stock-flash" : null].filter(Boolean).join(" ") || undefined;
  }

  return (
    <div className="card stock-overview" data-testid="stock-overview">
      <div className="headline t-body" style={{ fontWeight: 600 }}>
        Warehouse stock
      </div>
      <table className="stock-table">
        <thead>
          <tr>
            <th scope="col">SKU</th>
            {rackIds.map((rid) => (
              <th scope="col" key={rid}>
                {fmtPlace(rid)}
              </th>
            ))}
            <th scope="col">
              <span className="stock-col-label">
                <Truck size={12} aria-hidden="true" />
                On trolleys
              </span>
            </th>
            {hasMissing && <th scope="col">Missing</th>}
            <th scope="col">Total</th>
          </tr>
        </thead>
        <tbody>
          {skus.map((sku) => {
            const detail = counts.trolleyDetail[sku] ?? [];
            const tallyText = [...detail]
              .sort()
              .map((tid) => `${tid}: ${detail.filter((x) => x === tid).length}`)
              .join(", ");
            return (
              <tr
                key={sku}
                className="stock-row"
                title={`Find ${sku}`}
                onClick={() => onOpenSku(sku)}
              >
                <th scope="row">{sku}</th>
                {rackIds.map((rid) => {
                  const key = `${sku}|${rid}`;
                  const low = shortageBySkuRack.has(key);
                  return (
                    <td key={rid} className={cellCls(key, low ? "stock-low" : undefined)}>
                      {counts.counts[key] ?? 0}
                    </td>
                  );
                })}
                <td
                  className={cellCls(`${sku}|TROLLEYS`)}
                  title={tallyText || undefined}
                >
                  {counts.counts[`${sku}|TROLLEYS`] ?? 0}
                  {detail.length > 0 && (
                    <span className="visually-hidden"> ({tallyText})</span>
                  )}
                </td>
                {hasMissing && (
                  <td className={cellCls(`${sku}|MISSING`)}>{counts.counts[`${sku}|MISSING`]}</td>
                )}
                <td className={cellCls(`${sku}|TOTAL`)}>{counts.counts[`${sku}|TOTAL`]}</td>
              </tr>
            );
          })}
        </tbody>
        <tfoot>
          <tr>
            <th scope="row">Total</th>
            {rackIds.map((rid) => (
              <td key={rid}>{columnTotal(rid)}</td>
            ))}
            <td>{columnTotal("TROLLEYS")}</td>
            {hasMissing && <td>{columnTotal("MISSING")}</td>}
            <td>{skus.reduce((acc, sku) => acc + counts.counts[`${sku}|TOTAL`], 0)}</td>
          </tr>
        </tfoot>
      </table>
    </div>
  );
}
