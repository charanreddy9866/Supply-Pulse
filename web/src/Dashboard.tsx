import { useCallback, useEffect, useRef, useState } from "react";
import { api, relTime, STATUS_LABEL, type Alert, type Item, type LiveEvent } from "./api";
import { useLive } from "./useLive";

interface FeedRow {
  key: string;
  ts: string;
  text: string;
  kind: string;
}

function describe(e: LiveEvent): string | null {
  const p = e.payload as Record<string, any>;
  switch (e.type) {
    case "inventory.updated":
      return `${p.name}: ${p.delta > 0 ? "+" : ""}${p.delta} → ${p.qty} (${p.source})`;
    case "alert.created":
      return p.message;
    case "alert.resolved":
      return `${p.item_name ?? `Item ${p.item_id}`}: ${String(p.type).replace(/_/g, " ").toLowerCase()} cleared`;
    default:
      return null;
  }
}

export default function Dashboard() {
  const [items, setItems] = useState<Item[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [feed, setFeed] = useState<FeedRow[]>([]);
  const [flash, setFlash] = useState<Record<number, number>>({});
  const [report, setReport] = useState<{ text: string; generated_by: string } | null>(null);
  const [appeal, setAppeal] = useState<{ text: string; generated_by: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const refreshTimer = useRef<number>();

  const refresh = useCallback(() => {
    Promise.all([api.items(), api.alerts()]).then(([i, a]) => {
      setItems(i);
      setAlerts(a);
    });
  }, []);

  useEffect(refresh, [refresh]);
  const [demo, setDemo] = useState(false);
  useEffect(() => {
    fetch("/health").then((r) => r.json()).then((h) => setDemo(Boolean(h.demo))).catch(() => {});
  }, []);

  const connected = useLive((e) => {
    if (e.type === "snapshot") {
      setItems(e.payload as unknown as Item[]);
      return;
    }
    const text = describe(e);
    if (text) {
      setFeed((f) => [{ key: `${e.ts}-${f.length}`, ts: e.ts, text, kind: e.type }, ...f].slice(0, 30));
    }
    const id = (e.payload as { item_id?: number }).item_id;
    if (e.type === "inventory.updated" && id) setFlash((f) => ({ ...f, [id]: Date.now() }));
    // coalesce bursts of events (inventory -> forecast -> alerts) into one refetch
    window.clearTimeout(refreshTimer.current);
    refreshTimer.current = window.setTimeout(refresh, 150);
  });

  const adjust = async (item: Item, delta: number) => {
    await api.adjust(item.id, delta, delta > 0 ? "check-in" : "check-out");
  };

  const counts = {
    out: items.filter((i) => i.status === "out").length,
    low: items.filter((i) => i.status === "low").length,
    soon: items.filter((i) => i.status === "runout_soon").length,
  };

  return (
    <div className="page">
      <header>
        <div>
          <h1>SupplyPulse</h1>
          <p className="muted">Live supply levels, runout forecasts and alerts</p>
        </div>
        <div className="header-right">
          <a href="/needs" target="_blank" rel="noreferrer">Public needs page ↗</a>
          <span className={`live ${connected ? "on" : "off"}`}>{connected ? "Live" : "Reconnecting…"}</span>
        </div>
      </header>

      {demo && (
        <div className="demo-banner">
          Live demo: smart-bin readings and staff activity are simulated. Try the check-out buttons, then
          watch the forecast, alerts and the <a href="/needs" target="_blank" rel="noreferrer">donor page</a> react.{" "}
          <a href="https://github.com/charanreddy9866/Supply-Pulse" target="_blank" rel="noreferrer">Source on GitHub ↗</a>
        </div>
      )}

      <section className="stats">
        <Stat label="Items tracked" value={items.length} />
        <Stat label="Out of stock" value={counts.out} tone="out" />
        <Stat label="Low" value={counts.low} tone="low" />
        <Stat label="Run out within 48 h" value={counts.soon} tone="runout_soon" />
      </section>

      <div className="grid">
        <section className="card">
          <h2>Inventory</h2>
          <table>
            <thead>
              <tr>
                <th>Item</th>
                <th>Stock</th>
                <th>Status</th>
                <th title="Exponentially weighted daily usage">Use / day</th>
                <th>Runs out in</th>
                <th>Check out / in</th>
              </tr>
            </thead>
            <tbody>
              {items.map((it) => (
                <tr key={it.id} className={flash[it.id] && Date.now() - flash[it.id] < 1500 ? "flash" : ""}>
                  <td>
                    <strong>{it.name}</strong>
                    <div className="muted small">{it.category}</div>
                  </td>
                  <td className="stock">
                    <div className="bar">
                      <div
                        className={`fill ${it.status}`}
                        style={{ width: `${Math.min(100, (it.qty / Math.max(it.target_qty, 1)) * 100)}%` }}
                      />
                      <div className="threshold" style={{ left: `${(it.min_threshold / Math.max(it.target_qty, 1)) * 100}%` }} />
                    </div>
                    <span className="small">
                      {it.qty} / {it.target_qty} {it.unit}
                    </span>
                  </td>
                  <td>
                    <span className={`pill ${it.status}`}>{STATUS_LABEL[it.status]}</span>
                  </td>
                  <td>{it.burn_rate_per_day != null ? it.burn_rate_per_day.toFixed(1) : "—"}</td>
                  <td>
                    {it.qty === 0 ? "—" : relTime(it.predicted_runout_at)}
                    {it.forecast_confidence != null && it.forecast_confidence < 0.3 && it.qty > 0 && (
                      <div className="muted small">low confidence</div>
                    )}
                  </td>
                  <td className="actions">
                    <button onClick={() => adjust(it, -5)} disabled={it.qty === 0}>−5</button>
                    <button onClick={() => adjust(it, -1)} disabled={it.qty === 0}>−1</button>
                    <button onClick={() => adjust(it, +1)}>+1</button>
                    <button onClick={() => adjust(it, +10)}>+10</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <aside>
          <section className="card">
            <h2>Active alerts</h2>
            {alerts.length === 0 && <p className="muted">Nothing needs attention.</p>}
            <ul className="alerts">
              {alerts.map((a) => (
                <li key={a.id} className={a.type}>
                  <span className="small muted">{new Date(a.created_at).toLocaleString()}</span>
                  <div>{a.message}</div>
                </li>
              ))}
            </ul>
          </section>

          <section className="card">
            <h2>AI insights</h2>
            <div className="row">
              <button
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    setReport(await api.weekly());
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Weekly report
              </button>
              <button
                disabled={busy}
                onClick={async () => {
                  setBusy(true);
                  try {
                    setAppeal(await api.appeal());
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                Donor appeal
              </button>
            </div>
            {report && <Insight title="Weekly report" {...report} />}
            {appeal && <Insight title="Donor appeal" {...appeal} />}
          </section>

          <section className="card">
            <h2>Live activity</h2>
            {feed.length === 0 && <p className="muted">Waiting for events…</p>}
            <ul className="feed">
              {feed.map((f) => (
                <li key={f.key} className={f.kind}>
                  <span className="small muted">{new Date(f.ts).toLocaleTimeString()}</span> {f.text}
                </li>
              ))}
            </ul>
          </section>
        </aside>
      </div>
    </div>
  );
}

function Stat({ label, value, tone }: { label: string; value: number; tone?: string }) {
  return (
    <div className={`stat ${tone && value > 0 ? tone : ""}`}>
      <div className="stat-value">{value}</div>
      <div className="muted small">{label}</div>
    </div>
  );
}

function Insight({ title, text, generated_by }: { title: string; text: string; generated_by: string }) {
  return (
    <div className="insight">
      <div className="small muted">
        {title} · {generated_by === "llm" ? "AI-written" : "template"}
      </div>
      <pre>{text}</pre>
    </div>
  );
}
