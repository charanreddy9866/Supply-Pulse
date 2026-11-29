import { useCallback, useEffect, useState } from "react";
import { api, type Need } from "./api";
import { useLive } from "./useLive";

const URGENCY_LABEL: Record<number, string> = {
  3: "Urgently needed",
  2: "Running low",
  1: "Needed soon",
  0: "Welcome",
};

/** Public page for donors: updates itself as stock changes. */
export default function Needs() {
  const [needs, setNeeds] = useState<Need[] | null>(null);
  const load = useCallback(() => void api.needs().then(setNeeds), []);
  useEffect(load, [load]);
  useLive((e) => {
    if (e.type === "inventory.updated" || e.type === "forecast.updated") load();
  });

  return (
    <div className="page needs">
      <header>
        <div>
          <h1>What we need right now</h1>
          <p className="muted">This list updates live as donations arrive and supplies go out.</p>
        </div>
      </header>
      {needs === null && <p className="muted">Loading…</p>}
      {needs?.length === 0 && <p>Our shelves are full right now. Thank you!</p>}
      <div className="need-grid">
        {needs?.map((n) => (
          <div key={n.id} className={`need u${n.urgency}`}>
            <div className="need-label small">{URGENCY_LABEL[n.urgency]}</div>
            <h3>{n.name}</h3>
            {n.needed > 0 && (
              <div className="muted">
                {n.needed} {n.unit} needed
              </div>
            )}
          </div>
        ))}
      </div>
      <p className="muted small footer">Drop off donations at the front desk, 8 am – 6 pm daily.</p>
    </div>
  );
}
