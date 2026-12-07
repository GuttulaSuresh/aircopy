import type { AgentEvent, Meta } from "./api";

export type Toast = { id: number; text: string; tone: "info" | "ok" | "warn" | "error" };

const s = (m: unknown) => (m as Meta | undefined)?.summary ?? "item";

/** Turn agent events into short, user-facing messages (or null to stay quiet). */
export function toastFor(e: AgentEvent): Omit<Toast, "id"> | null {
  switch (e.type) {
    case "grabbed": {
      const reached = (e.reached as string[]) ?? [];
      return reached.length
        ? { text: `Holding “${s(e.meta)}”. Open your hand over ${reached.length === 1 ? reached[0] : "another screen"} to drop it.`, tone: "info" }
        : { text: "Grabbed, but no paired device is online to receive it.", tone: "warn" };
    }
    case "offer_received":
      return { text: `${e.source} sent “${s(e.meta)}”. Close your hand, then open it here to drop.`, tone: "info" };
    case "delivered":
      return { text: `Sent to ${e.to}.`, tone: "ok" };
    case "sending": {
      const to = (e.to as string[]) ?? [];
      const failed = (e.failed as { name: string }[]) ?? [];
      return to.length
        ? { text: `Sending “${s(e.meta)}” to ${to[0]}.`, tone: "info" }
        : { text: `${failed[0]?.name ?? "That device"} isn't reachable. Check that AirCopy is running there.`, tone: "error" };
    }
    case "clipboard_synced":
      return { text: `Clipboard updated from ${e.source}.`, tone: "info" };
    case "sync_skipped":
      return { text: String(e.message), tone: "warn" };
    case "dropped":
      if (e.push)
        return (e.paths as string[])?.length
          ? { text: `Received “${s(e.meta)}” from ${e.source}. Saved in Downloads/AirCopy and on your clipboard.`, tone: "ok" }
          : { text: `Received “${s(e.meta)}” from ${e.source}. It's on your clipboard.`, tone: "ok" };
      return e.auto_pasted
        ? { text: `Pasted “${s(e.meta)}” from ${e.source}.`, tone: "ok" }
        : { text: `Copied “${s(e.meta)}” from ${e.source}. Press Ctrl+V (⌘V) to paste.`, tone: "ok" };
    case "returned":
    case "nothing_to_copy":
    case "nothing_to_drop":
    case "expired":
      return { text: String(e.message), tone: "info" };
    case "ignored":
      return { text: String(e.reason), tone: "info" };
    case "transfer_failed":
    case "error":
    case "pairing_failed":
      return { text: String(e.message), tone: "error" };
    case "paired": {
      const d = e.device as { name: string; safety_number: string };
      return { text: `Paired with ${d.name}. Check that both screens show ${d.safety_number}.`, tone: "ok" };
    }
    case "confirm_required":
      return { text: `This looks like a ${(e.kinds as string[]).join(" and ")}. Confirm before it leaves this computer.`, tone: "warn" };
    default:
      return null;
  }
}
