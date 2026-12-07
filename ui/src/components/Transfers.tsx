import { useCallback, useState } from "react";
import { formatBytes, type AgentEvent, type Meta } from "../lib/api";

type T = { id: string; label: string; done: number; total: number; state: "active" | "done" | "failed" };

/** Live file-transfer progress, fed by agent events (sending / receiving / progress / delivered / dropped / failed). */
export function useTransfers(): [T[], (e: AgentEvent) => void] {
  const [items, setItems] = useState<Record<string, T>>({});
  const onEvent = useCallback((e: AgentEvent) => {
    const id = e.offer_id as string | undefined;
    if (!id) return;
    const meta = e.meta as Meta | undefined;
    const finish = (state: T["state"]) => {
      setItems((m) => (m[id] ? { ...m, [id]: { ...m[id], state, done: state === "done" ? m[id].total : m[id].done } } : m));
      window.setTimeout(() => setItems((m) => { const n = { ...m }; delete n[id]; return n; }), state === "failed" ? 6000 : 2500);
    };
    switch (e.type) {
      case "sending":
        if (((e.to as string[]) ?? []).length && meta && meta.kind === "files")
          setItems((m) => ({ ...m, [id]: { id, label: `Sending ${meta.summary} to ${(e.to as string[])[0]}`, done: 0, total: Number(e.total) || meta.size, state: "active" } }));
        break;
      case "receiving":
        if (meta && meta.kind === "files")
          setItems((m) => ({ ...m, [id]: { id, label: `Receiving ${meta.summary} from ${e.source}`, done: 0, total: Number(e.total) || meta.size, state: "active" } }));
        break;
      case "progress":
        setItems((m) => (m[id] ? { ...m, [id]: { ...m[id], done: Number(e.done), total: Number(e.total) || m[id].total } } : m));
        break;
      case "delivered":
      case "dropped":
        finish("done");
        break;
      case "transfer_failed":
        finish("failed");
        break;
    }
  }, []);
  return [Object.values(items), onEvent];
}

export function Transfers({ items }: { items: T[] }) {
  if (!items.length) return null;
  return (
    <div className="transfers" aria-live="polite" aria-label="File transfers">
      {items.map((t) => {
        const pct = t.total ? Math.min(100, Math.round((t.done / t.total) * 100)) : 0;
        return (
          <div key={t.id} className={`transfer transfer--${t.state}`}>
            <p className="transfer__label">{t.state === "failed" ? `${t.label}: failed` : t.state === "done" ? t.label.replace(/^Sending/, "Sent").replace(/^Receiving/, "Received") : t.label}</p>
            <div className="transfer__track" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
              <div className="transfer__bar" style={{ width: `${t.state === "done" ? 100 : pct}%` }} />
            </div>
            <p className="transfer__sub">{t.state === "active" ? `${formatBytes(t.done)} of ${formatBytes(t.total)}` : `${formatBytes(t.total)}`}</p>
          </div>
        );
      })}
    </div>
  );
}
