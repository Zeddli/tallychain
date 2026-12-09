/* React store fed by the WebSocket (design 3.7).
   Live while messages arrive; if nothing arrives for 3 s the feed is paused
   and the client retries every 2 s. Components read fields off the store and
   re-render via a version counter (useSyncExternalStore). */

import { useSyncExternalStore } from "react";
import { WS_URL } from "./api";
import type {
  Alert,
  Carton,
  FeedState,
  ForecastEntry,
  Rack,
  Snapshot,
  StrategyPlan,
  Task,
  Trolley,
  WsMessage,
} from "./types";

export type ConnStatus = "connecting" | "live" | "paused";

export interface MoveEntry {
  tsMs: number;
  sku: string;
  srcLabel: string; // "RACK-A/L2" style when the carton had a level
  dst: string;
  markerId: number;
}

export interface PlanState {
  plan: StrategyPlan;
  applied: boolean;
}

class TallyStore {
  version = 0;
  data: Snapshot | null = null;
  status: ConnStatus = "connecting";
  lastUpdateMs: number | null = null;
  planState: PlanState | null = null;
  forecast: ForecastEntry[] = [];
  moves: MoveEntry[] = [];
  // camera feed health from the 1 Hz {"type": "feed"} message
  feed: FeedState | null = null;

  private listeners = new Set<() => void>();
  private ws: WebSocket | null = null;
  private prevCartons = new Map<number, Carton>();
  private watchdog: number | null = null;
  private reconnectTimer: number | null = null;

  subscribe = (fn: () => void): (() => void) => {
    this.listeners.add(fn);
    return () => {
      this.listeners.delete(fn);
    };
  };

  getVersion = (): number => this.version;

  private bump(): void {
    this.version += 1;
    for (const fn of this.listeners) fn();
  }

  connect(): void {
    if (
      this.ws &&
      (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING)
    ) {
      return;
    }
    if (this.status !== "paused") {
      this.status = "connecting";
      this.bump();
    }
    const ws = new WebSocket(WS_URL);
    this.ws = ws;
    ws.onmessage = (ev) => this.onMessage(JSON.parse(ev.data as string) as WsMessage);
    ws.onclose = () => {
      if (this.ws === ws) this.enterPaused();
    };
    ws.onerror = () => ws.close();
    if (this.watchdog === null) {
      this.watchdog = window.setInterval(() => this.checkWatchdog(), 1000);
    }
  }

  private checkWatchdog(): void {
    if (
      this.status === "live" &&
      this.lastUpdateMs !== null &&
      Date.now() - this.lastUpdateMs > 3000
    ) {
      this.enterPaused();
    }
  }

  private enterPaused(): void {
    if (this.status !== "paused") {
      this.status = "paused";
      this.bump();
    }
    if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
    if (this.reconnectTimer === null) {
      this.reconnectTimer = window.setTimeout(() => {
        this.reconnectTimer = null;
        this.connect();
      }, 2000);
    }
  }

  private onMessage(msg: WsMessage): void {
    this.lastUpdateMs = Date.now();
    if (msg.type === "snapshot") {
      this.data = {
        floor: msg.floor,
        racks: msg.racks,
        trolleys: msg.trolleys,
        cartons: msg.cartons,
        alerts: msg.alerts,
        tasks: msg.tasks,
      };
      this.prevCartons = new Map(msg.cartons.map((c) => [c.marker_id, c]));
      const wasPaused = this.status === "paused";
      this.status = "live";
      if (wasPaused) this.bump();
      this.bump();
      return;
    }
    if (this.data === null) return;
    switch (msg.type) {
      case "floor":
        this.data = { ...this.data, floor: msg.data };
        break;
      case "rack":
        this.data = {
          ...this.data,
          racks: upsertById(this.data.racks, msg.data, (r) => r.id),
        };
        break;
      case "trolley":
        this.data = {
          ...this.data,
          trolleys: upsertById(this.data.trolleys, msg.data, (t) => t.id),
        };
        break;
      case "carton":
        this.recordMove(msg.data);
        this.data = {
          ...this.data,
          cartons: upsertById(this.data.cartons, msg.data, (c) => c.marker_id),
        };
        break;
      case "alert":
        // upsert by id: runout/delay alerts update in place as they age
        this.data = {
          ...this.data,
          alerts: upsertById(this.data.alerts, msg.data, (a) => a.id),
        };
        break;
      case "alert_clear":
        this.data = {
          ...this.data,
          alerts: this.data.alerts.filter((a) => a.id !== msg.id),
        };
        break;
      case "forecast":
        this.forecast = msg.data;
        break;
      case "feed":
        this.feed = msg.data;
        break;
      case "task":
        this.data = {
          ...this.data,
          tasks: upsertById(this.data.tasks, msg.data, (t) => t.id),
        };
        break;
      case "strategy":
        this.planState = { plan: msg.data, applied: msg.data.auto_applied === true };
        break;
    }
    this.bump();
  }

  private recordMove(c: Carton): void {
    const prev = this.prevCartons.get(c.marker_id);
    this.prevCartons.set(c.marker_id, c);
    if (!prev || prev.location === c.location) return;
    const srcLabel =
      prev.level !== null && prev.level !== undefined ? `${prev.location}/L${prev.level}` : prev.location;
    this.moves.unshift({ tsMs: Date.now(), sku: c.sku, srcLabel, dst: c.location, markerId: c.marker_id });
    if (this.moves.length > 100) this.moves.pop();
  }

  markPlanApplied(): void {
    if (this.planState) {
      this.planState = { ...this.planState, applied: true };
      this.bump();
    }
  }
}

function upsertById<T>(list: T[], item: T, key: (item: T) => string | number): T[] {
  const k = key(item);
  const i = list.findIndex((x) => key(x) === k);
  if (i === -1) return [...list, item];
  const copy = [...list];
  copy[i] = item;
  return copy;
}

export const store = new TallyStore();

export function useTally(): TallyStore {
  useSyncExternalStore(store.subscribe, store.getVersion);
  return store;
}

export type { Alert, Carton, ForecastEntry, Rack, Snapshot, Task, Trolley };
