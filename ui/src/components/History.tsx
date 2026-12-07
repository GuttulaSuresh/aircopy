import { api, formatBytes, KIND_LABEL, type HistoryEntry, type State } from "../lib/api";
import { StatCard } from "./StatCard";

// Splits the history window into equal slices and counts transfers in each, oldest first.
function buckets(items: HistoryEntry[], dir: string, windowS: number, n = 8): number[] {
  const now = Date.now() / 1000;
  const size = Math.max(windowS, 60) / n;
  const out = new Array(n).fill(0);
  for (const h of items) {
    if (h.direction !== dir || h.status !== "ok") continue;
    const i = n - 1 - Math.floor((now - h.ts) / size);
    if (i >= 0 && i < n) out[i] += 1;
  }
  return out;
}

const VERB: Record<string, string> = {
  sent: "Sent to",
  received: "Received from",
  returned: "Put back",
  cancelled: "Cancelled",
  expired: "Expired",
  failed: "Failed for",
};

export function History({ state }: { state: State }) {
  const p = state.settings.privacy;
  const items = state.history;
  const ok = items.filter((h) => h.status === "ok");
  const sent = ok.filter((h) => h.direction === "sent");
  const received = ok.filter((h) => h.direction === "received");
  const bytes = [...sent, ...received].reduce((sum, h) => sum + h.size, 0);
  const minutes = Math.round(p.history_ttl_s / 60);
  return (
    <section className="history">
      <div className="section-head">
        <h2>Recent transfers</h2>
        {items.length > 0 && (
          <button className="btn btn--small btn--quiet" onClick={() => api.clearHistory()}>
            Clear history
          </button>
        )}
      </div>
      <p className="note">
        {p.keep_history
          ? `Kept in memory only and erased after ${Math.round(p.history_ttl_s / 60)} minutes. Nothing is written to disk.`
          : "History is off. Turn it on under Privacy."}
      </p>
      {p.keep_history && (
        <div className="stats">
          <StatCard label="Sent" value={sent.length} sub={`Last ${minutes} min`} tone="saffron"
            trend={buckets(items, "sent", p.history_ttl_s)} />
          <StatCard label="Received" value={received.length} sub={`Last ${minutes} min`} tone="air"
            trend={buckets(items, "received", p.history_ttl_s)} />
          <StatCard label="Data moved" value={bytes} sub="Sent and received" tone="moss"
            format={(n) => formatBytes(Math.round(n))} />
        </div>
      )}
      {items.length === 0 ? (
        <p className="empty">Nothing yet. Transfers you make will appear here.</p>
      ) : (
        <ol className="history__list">
          {items.map((h) => (
            <li key={h.id} className={`history__row history__row--${h.direction}`}>
              <time dateTime={new Date(h.ts * 1000).toISOString()}>
                {new Date(h.ts * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}
              </time>
              <div>
                <p className="history__summary">{h.summary || KIND_LABEL[h.kind]}</p>
                <p className="history__sub">
                  {VERB[h.direction] ?? h.direction}
                  {h.peer ? ` ${h.peer}` : ""}. {KIND_LABEL[h.kind] ?? h.kind}, {formatBytes(h.size)}
                  {h.status !== "ok" ? `. ${h.status}` : ""}
                </p>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
