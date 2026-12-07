"""The coordinator turns gestures into cross-device clipboard actions.

Interaction model ("grab here, drop there"):

1. GRAB (pinch/fist on device A). A captures the selection (optionally by
   sending Ctrl/Cmd+C), then sends a lightweight, encrypted *offer* to every
   paired online device. Small items ride inside the offer; large ones stay
   on A until a device asks for them.
2. CARRY. The user moves the closed hand to device B. B sees a pinch/fist too,
   but because B holds a fresh incoming offer it treats that as "carrying",
   not as a new grab.
3. DROP (open palm on device B, armed by the closed hand it just saw). B pulls
   the content if needed, writes its clipboard, optionally presses
   Ctrl/Cmd+V, and tells A the item was consumed. A withdraws the offer from
   every other device.
4. Opening the hand back over A, a swipe-left (cancel), or the offer TTL
   expiring ends the transfer without pasting anywhere.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import platform
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from ..clipboard.item import ClipItem, FileEntry, safe_rel_path
from ..gestures.types import Gesture, GestureEvent
from ..security import sensitive
from ..transfer.channel import ChannelError, SecureChannel
from ..transfer.peer_client import open_channel

log = logging.getLogger("aircopy.core")
ONLINE_WINDOW_S = 25.0
GESTURE_TRIGGERS = {"pinch", "fist", "open_palm", "swipe_left", "swipe_right"}
PROGRESS_EVERY_S = 0.25
SYNC_ECHO_GUARD_S = 1.5


def sync_key(item: ClipItem) -> str:
    """What makes two clipboards 'the same' for loop prevention. Robust to the OS
    re-encoding formats on write (CRLF line ends, HTML wrappers)."""
    if item.kind == "image" and item.image_png:
        return "i:" + hashlib.sha256(item.image_png).hexdigest()[:20]
    if item.kind == "files":
        return "f:" + item.digest()
    text = (item.text or "").replace("\r\n", "\n").strip()
    return "t:" + hashlib.sha256(text.encode()).hexdigest()[:20]
PING_INTERVAL_S = 10.0


@dataclass
class Outgoing:
    item: ClipItem
    sensitive: list[str]
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created: float = field(default_factory=time.time)
    expires: float = 0.0
    only_device: str | None = None
    auto_drop: bool = False


@dataclass
class Incoming:
    id: str
    source_id: str
    source_name: str
    meta: dict
    files: list[dict]
    inline: dict | None
    image: bytes | None
    expires: float
    received: float = field(default_factory=time.time)
    sensitive: bool = False


class Coordinator:
    def __init__(self, cfg, identity, trust, clipboard, keys, bus, history, overlay=None, relay_url: str = ""):
        self.cfg = cfg
        self.identity = identity
        self.trust = trust
        self.clipboard = clipboard
        self.keys = keys
        self.bus = bus
        self.history = history
        self.overlay = overlay
        self.relay_url = relay_url
        self.outgoing: Outgoing | None = None
        self.pending_confirm: Outgoing | None = None
        self.incoming: dict[str, Incoming] = {}
        self.pushes: dict[str, Outgoing] = {}  # edge/shortcut sends: addressed to one device, delivered at once
        self.last_applied_key: str = ""  # clipboard we wrote ourselves (never re-shared)
        self.last_applied_at: float = 0.0
        self.online: dict[str, float] = {}
        self.loop: asyncio.AbstractEventLoop | None = None
        self._busy = asyncio.Lock()
        self._tasks: list[asyncio.Task] = []

    # ---- lifecycle -------------------------------------------------------
    async def start(self) -> None:
        self.loop = asyncio.get_running_loop()
        self._tasks = [asyncio.create_task(self._housekeeping()), asyncio.create_task(self._ping_loop())]

    async def stop(self) -> None:
        for t in self._tasks:
            t.cancel()

    @property
    def hello(self) -> dict:
        return {"name": self.cfg.device_name, "port": self.cfg.peer_port, "platform": platform.system()}

    def _overlay(self, text: str | None, tone: str = "info") -> None:
        if self.overlay:
            try:
                self.overlay.show(text, tone) if text else self.overlay.hide()
            except Exception:
                log.debug("overlay failed", exc_info=True)

    # ---- gesture entry point (called from the camera thread) -------------
    def on_gesture(self, ev: GestureEvent) -> None:
        self.bus.emit("gesture", **ev.to_dict())
        if self.loop:
            asyncio.run_coroutine_threadsafe(self.handle_gesture(ev), self.loop)

    async def handle_gesture(self, ev: GestureEvent) -> None:
        action = self.cfg.gestures.bindings.get(ev.gesture.value, "none")
        if action == "copy":
            await self.grab(trigger=ev.gesture.value)
        elif action == "paste":
            if (
                ev.gesture == Gesture.OPEN_PALM
                and self.cfg.gestures.release_requires_closed_first
                and not ev.after_closed
            ):
                self.bus.emit("ignored", reason="Open hand without a grab first; close your hand, then open it to drop.")
                return
            await self.drop(trigger=ev.gesture.value)
        elif action == "cancel":
            await self.cancel(reason=ev.gesture.value)

    # ---- helpers -----------------------------------------------------------
    def fresh_incoming(self) -> Incoming | None:
        now = time.time()
        live = [i for i in self.incoming.values() if i.expires > now]
        return max(live, key=lambda i: i.received) if live else None

    def is_online(self, device_id: str) -> bool:
        return time.time() - self.online.get(device_id, 0) < ONLINE_WINDOW_S

    async def _channel(self, peer) -> SecureChannel:
        ch, reply = await open_channel(self.identity, self.trust, peer, self.hello, self.relay_url)
        self.online[peer.device_id] = time.time()
        self.trust.touch(peer.device_id, name=reply.get("name"))
        return ch

    async def _request(self, peer, header: dict, body: bytes = b"", timeout: float = 10.0) -> dict:
        ch = await self._channel(peer)
        try:
            await ch.send(header, body)
            reply, _ = await ch.recv(timeout)
            return reply
        finally:
            await ch.close()

    # ---- GRAB ------------------------------------------------------------
    def _capture(self) -> ClipItem | None:
        t = self.cfg.transfer
        if t.auto_copy_selection and self.keys.available:
            before = self.clipboard.change_token()
            if self.keys.copy():
                self.clipboard.wait_for_change(before, timeout_s=0.45)
        return self.clipboard.read()

    async def grab(self, trigger: str = "manual", item: ClipItem | None = None, only_device: str | None = None, auto_drop: bool = False) -> dict:
        async with self._busy:
            gesture_triggered = trigger in GESTURE_TRIGGERS
            if gesture_triggered and self.fresh_incoming():
                inc = self.fresh_incoming()
                self.bus.emit("carrying", source=inc.source_name, meta=inc.meta)
                self._overlay(f"Carrying “{inc.meta.get('summary', '')}” from {inc.source_name} — open your hand to drop", "carry")
                return {"ok": False, "reason": "carrying"}
            if gesture_triggered and self.outgoing and self.outgoing.expires > time.time():
                return {"ok": False, "reason": "already holding"}
            try:
                item = item or await asyncio.to_thread(self._capture)
            except Exception as exc:
                self.bus.emit("error", message=f"Could not read the clipboard: {exc}")
                return {"ok": False, "reason": str(exc)}
            if item is None or item.size == 0:
                self.bus.emit("nothing_to_copy", message="Nothing selected or on the clipboard.")
                self._overlay("Nothing to copy — select something first", "warn")
                return {"ok": False, "reason": "empty"}
            limit = self.cfg.transfer.max_transfer_mb * 1024 * 1024
            if item.size > limit:
                self.bus.emit("error", message=f"Selection is larger than the {self.cfg.transfer.max_transfer_mb} MB limit.")
                return {"ok": False, "reason": "too large"}

            found = sensitive.detect("\n".join(x for x in (item.text, item.html) if x))
            out = Outgoing(item=item, sensitive=found, only_device=only_device, auto_drop=auto_drop)
            if found and self.cfg.privacy.confirm_sensitive:
                self.pending_confirm = out
                self.bus.emit("confirm_required", kinds=found, meta=item.to_meta() | {"summary": "(hidden)"})
                self._overlay(f"Looks sensitive ({', '.join(found)}) — confirm in AirCopy", "warn")
                return {"ok": False, "reason": "confirm_required", "kinds": found}
            return await self._publish(out)

    async def confirm(self, accept: bool) -> dict:
        out, self.pending_confirm = self.pending_confirm, None
        if not out:
            return {"ok": False, "reason": "nothing pending"}
        if not accept:
            self.bus.emit("cancelled", reason="sensitive content not sent")
            self._overlay(None)
            return {"ok": True, "sent": False}
        async with self._busy:
            return await self._publish(out)

    def _inline(self, item: ClipItem) -> tuple[dict, bytes]:
        return {"text": item.text, "html": item.html, "rtf": item.rtf, "has_image": item.image_png is not None}, item.image_png or b""

    async def _publish(self, out: Outgoing) -> dict:
        t = self.cfg.transfer
        # a push is pulled at once by its one target; allow for slow, large transfers
        out.expires = time.time() + (600 if out.auto_drop else t.offer_ttl_s)
        item = out.item
        meta = item.to_meta()
        header = {
            "type": "offer",
            "offer_id": out.id,
            "meta": meta,
            "files": [f.to_meta() for f in item.files],
            "ttl": t.offer_ttl_s,
            "source_name": self.cfg.device_name,
            "sensitive": bool(out.sensitive),
            "auto_drop": out.auto_drop,
        }
        body = b""
        if item.kind != "files" and item.size <= t.inline_limit_bytes:
            header["inline"], body = self._inline(item)
        peers = [p for p in self.trust.all() if not out.only_device or p.device_id == out.only_device]
        if out.auto_drop:
            self.pushes[out.id] = out  # several edge sends can be in flight at once
        else:
            self.outgoing = out

        async def send(peer):
            try:
                r = await self._request(peer, header, body, timeout=8)
                return peer, r.get("type") == "ack", None
            except Exception as exc:
                return peer, False, str(exc)

        results = await asyncio.gather(*(send(p) for p in peers))
        reached = [p.name for p, ok, _ in results if ok]
        failed = [{"name": p.name, "error": e} for p, ok, e in results if not ok]
        shown = meta | ({"summary": "(hidden)"} if out.sensitive else {})
        if out.auto_drop:
            if not reached:
                self.pushes.pop(out.id, None)
                self.history.add("failed", meta, ", ".join(f["name"] for f in failed), status="device unreachable", sensitive=bool(out.sensitive))
            self.bus.emit("sending", offer_id=out.id, meta=shown, to=reached, failed=failed, total=item.size)
            self._overlay(f"Sending “{shown['summary']}” to {reached[0]}" if reached else f"{failed[0]['name'] if failed else 'Device'} is not reachable", "hold" if reached else "warn")
            return {"ok": bool(reached), "offer_id": out.id, "reached": reached, "failed": failed, "meta": meta}
        self.bus.emit("grabbed", offer_id=out.id, meta=shown, reached=reached, failed=failed, ttl=t.offer_ttl_s)
        if reached:
            self._overlay(f"Holding “{meta['summary'] if not out.sensitive else 'sensitive item'}” — move to another screen and open your hand", "hold")
        else:
            self._overlay("Grabbed, but no paired device is reachable", "warn")
        return {"ok": True, "offer_id": out.id, "reached": reached, "failed": failed, "meta": meta}

    # ---- DROP ------------------------------------------------------------
    async def drop(self, trigger: str = "manual", offer_id: str | None = None, auto_paste: bool | None = None) -> dict:
        async with self._busy:
            inc = self.incoming.get(offer_id) if offer_id else self.fresh_incoming()
            if not inc or inc.expires <= time.time():
                if self.outgoing and trigger not in ("manual", "api"):
                    # Hand opened over the device it grabbed from: put it back.
                    await self._end_outgoing("returned")
                    self.bus.emit("returned", message="Released over the source device; nothing was sent.")
                    self._overlay("Released here — transfer cancelled", "info")
                    return {"ok": False, "reason": "returned"}
                self.bus.emit("nothing_to_drop", message="No content is waiting to be dropped here.")
                return {"ok": False, "reason": "nothing to drop"}
            self.incoming.pop(inc.id, None)
            self.bus.emit("dropping", offer_id=inc.id, meta=inc.meta, source=inc.source_name)
            try:
                item, paths = await self._materialize(inc)
                await self._apply_clipboard(item, paths)
                do_paste = self.cfg.transfer.auto_paste if auto_paste is None else auto_paste
                pasted = bool(do_paste and await asyncio.to_thread(self.keys.paste))
            except Exception as exc:
                log.exception("drop failed")
                self.history.add("failed", inc.meta, inc.source_name, status=str(exc), sensitive=inc.sensitive)
                self.bus.emit("transfer_failed", message=f"Transfer from {inc.source_name} failed: {exc}")
                self._overlay("Transfer failed", "warn")
                return {"ok": False, "reason": str(exc)}
            self.history.add("received", inc.meta, inc.source_name, sensitive=inc.sensitive)
            self.bus.emit("dropped", offer_id=inc.id, meta=inc.meta, source=inc.source_name, auto_pasted=pasted, paths=paths)
            self._overlay(("Pasted" if pasted else "Copied to clipboard") + f" from {inc.source_name}", "ok")
            asyncio.create_task(self._notify_consumed(inc))
            return {"ok": True, "auto_pasted": pasted, "paths": paths, "meta": inc.meta}

    async def _apply_clipboard(self, item: ClipItem, paths: list[str] | None = None) -> None:
        self.last_applied_key, self.last_applied_at = sync_key(item), time.time()
        await asyncio.to_thread(self.clipboard.write, item, paths or [])

    async def _receive_push(self, inc: Incoming) -> None:
        """An edge/shortcut send addressed to this device: save it and put it on the clipboard."""
        self.bus.emit("receiving", offer_id=inc.id, meta=inc.meta, source=inc.source_name, total=int(inc.meta.get("size", 0)))
        try:
            item, paths = await self._materialize(inc)
            await self._apply_clipboard(item, paths)
        except Exception as exc:
            log.exception("receive failed")
            self.history.add("failed", inc.meta, inc.source_name, status=str(exc), sensitive=inc.sensitive)
            self.bus.emit("transfer_failed", offer_id=inc.id, message=f"Transfer from {inc.source_name} failed: {exc}")
            self._overlay("Transfer failed", "warn")
            return
        self.history.add("received", inc.meta, inc.source_name, sensitive=inc.sensitive)
        self.bus.emit("dropped", offer_id=inc.id, meta=inc.meta, source=inc.source_name, auto_pasted=False, paths=paths, push=True)
        where = f"saved to {Path(paths[0]).parent.name}" if paths else "on your clipboard"
        self._overlay(f"“{inc.meta.get('summary', '')}” from {inc.source_name}: {where}", "ok")
        await self._notify_consumed(inc)

    # ---- clipboard sharing ------------------------------------------------
    async def sync_out(self, item: ClipItem) -> list[str]:
        """Share a fresh local copy with every online paired device (inline items only)."""
        meta = item.to_meta()
        inline, body = self._inline(item)
        header = {"type": "offer", "sync": True, "offer_id": uuid.uuid4().hex, "meta": meta, "inline": inline, "files": [], "ttl": 10, "source_name": self.cfg.device_name}
        peers = [p for p in self.trust.all() if self.is_online(p.device_id)]

        async def one(p):
            try:
                return (await self._request(p, header, body, timeout=5)).get("type") == "ack" and p.name
            except Exception:
                return None

        reached = [n for n in await asyncio.gather(*(one(p) for p in peers)) if n]
        if reached:
            self.bus.emit("clipboard_shared", meta=meta, to=reached)
        return reached

    async def _notify_consumed(self, inc: Incoming) -> None:
        peer = self.trust.get(inc.source_id)
        if not peer:
            return
        try:
            await self._request(peer, {"type": "consumed", "offer_id": inc.id})
        except Exception as exc:
            log.debug("consumed notification failed: %s", exc)

    async def _materialize(self, inc: Incoming) -> tuple[ClipItem, list[str]]:
        if inc.inline is not None and not inc.files:
            return self._item_from(inc.meta, inc.inline, inc.image), []
        peer = self.trust.get(inc.source_id)
        if not peer:
            raise ChannelError("source device is no longer paired")
        ch = await self._channel(peer)
        try:
            await ch.send({"type": "pull", "offer_id": inc.id})
            head, body = await ch.recv(15)
            if head.get("type") != "pull_begin":
                raise ChannelError(head.get("error", "source refused the transfer"))
            if inc.meta.get("kind") != "files":
                return self._item_from(inc.meta, head.get("content", {}), body or None), []
            paths = await self._receive_files(ch, inc)
            item = ClipItem(kind="files", files=[FileEntry(f["rel_path"], f["size"]) for f in inc.files])
            return item, paths
        finally:
            await ch.close()

    @staticmethod
    def _item_from(meta: dict, content: dict, image: bytes | None) -> ClipItem:
        kind = meta.get("kind", "text")
        if kind == "image":
            return ClipItem(kind="image", image_png=image)
        return ClipItem(kind=kind, text=content.get("text"), html=content.get("html"), rtf=content.get("rtf"))

    def _unique_top(self, root: Path, top: str, taken: dict[str, str]) -> str:
        if top in taken:
            return taken[top]
        stem, suffix = Path(top).stem, Path(top).suffix
        cand, n = top, 1
        while (root / cand).exists():
            cand = f"{stem} ({n}){suffix}"
            n += 1
        taken[top] = cand
        return cand

    async def _receive_files(self, ch: SecureChannel, inc: Incoming) -> list[str]:
        root = Path(self.cfg.transfer.receive_dir).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        limit = self.cfg.transfer.max_transfer_mb * 1024 * 1024
        declared = {f["rel_path"]: int(f["size"]) for f in inc.files}
        if sum(declared.values()) > limit:
            raise ChannelError("transfer exceeds the size limit")
        renamed: dict[str, str] = {}
        tops: list[str] = []
        fh = None
        part: Path | None = None
        final: Path | None = None
        h = None
        written = 0
        expected_size = 0
        got, total, last = 0, sum(declared.values()), 0.0
        try:
            while True:
                head, body = await ch.recv(30)
                t = head.get("type")
                if t == "file_begin":
                    rel = safe_rel_path(head["rel_path"])
                    if head["rel_path"] not in declared:
                        raise ChannelError("unexpected file from source")
                    top = self._unique_top(root, rel.parts[0], renamed)
                    final = root.joinpath(top, *rel.parts[1:])
                    if root.resolve() not in final.resolve().parents:
                        raise ChannelError("unsafe destination path")
                    final.parent.mkdir(parents=True, exist_ok=True)
                    part = final.with_name(final.name + ".aircopy-part")
                    fh = open(part, "wb")
                    h, written, expected_size = hashlib.sha256(), 0, declared[head["rel_path"]]
                    if str(root / top) not in tops:
                        tops.append(str(root / top))
                elif t == "chunk" and fh is not None and h is not None:
                    written += len(body)
                    if written > expected_size:
                        raise ChannelError("file larger than declared")
                    await asyncio.to_thread(fh.write, body)
                    h.update(body)
                    got += len(body)
                    if time.monotonic() - last >= PROGRESS_EVERY_S:
                        last = time.monotonic()
                        self.bus.emit("progress", offer_id=inc.id, direction="receive", peer=inc.source_name, done=got, total=total)
                elif t == "file_end" and fh is not None and h is not None and part and final:
                    fh.close()
                    fh = None
                    if head.get("sha256") != h.hexdigest():
                        part.unlink(missing_ok=True)
                        raise ChannelError(f"checksum mismatch for {final.name}")
                    part.replace(final)
                    self.bus.emit("progress", offer_id=inc.id, direction="receive", peer=inc.source_name, done=got, total=total, file=final.name)
                elif t == "pull_end":
                    return tops
                elif t == "error":
                    raise ChannelError(head.get("error", "source error"))
                else:
                    raise ChannelError(f"unexpected message {t}")
        finally:
            if fh is not None:
                fh.close()
                if part:
                    part.unlink(missing_ok=True)

    # ---- CANCEL ----------------------------------------------------------
    async def cancel(self, reason: str = "cancelled") -> dict:
        had = bool(self.outgoing or self.incoming or self.pending_confirm)
        self.pending_confirm = None
        self.incoming.clear()
        await self._end_outgoing("cancelled")
        self.bus.emit("cancelled", reason=reason)
        if had:
            self._overlay("Cancelled", "info")
        return {"ok": True, "had_transfer": had}

    async def _end_outgoing(self, why: str) -> None:
        out, self.outgoing = self.outgoing, None
        if not out:
            return
        if why != "consumed":
            self.history.add(why, out.item.to_meta(), sensitive=bool(out.sensitive))
        peers = [p for p in self.trust.all() if not out.only_device or p.device_id == out.only_device]
        asyncio.create_task(self._broadcast({"type": "withdraw", "offer_id": out.id}, peers))

    async def _broadcast(self, header: dict, peers) -> None:
        async def one(p):
            try:
                await self._request(p, header, timeout=5)
            except Exception:
                pass

        await asyncio.gather(*(one(p) for p in peers))

    async def send_fx(self, device_id: str, what: str) -> None:
        """Best effort: ask the peer to play an effect (e.g. the connect glow) now."""
        peer = self.trust.get(device_id)
        if not peer:
            return
        try:
            await self._request(peer, {"type": "fx", "what": what}, timeout=3)
        except Exception:
            pass

    # ---- inbound peer channel (server side) -------------------------------
    async def handle_channel(self, ch: SecureChannel, auth: dict, remote_host: str) -> None:
        peer_id = ch.peer_id
        self.online[peer_id] = time.time()
        self.trust.touch(peer_id, host=remote_host if remote_host not in ("", "relay") else None, port=int(auth.get("port") or 0) or None, name=auth.get("name"))
        while True:
            try:
                head, body = await ch.recv(timeout=60)
            except (ChannelError, asyncio.TimeoutError):
                return
            t = head.get("type")
            if t == "ping":
                await ch.send({"type": "pong"})
            elif t == "offer":
                await self._on_offer(peer_id, head, body)
                await ch.send({"type": "ack"})
            elif t == "withdraw":
                if self.incoming.pop(head.get("offer_id", ""), None):
                    self.bus.emit("offer_withdrawn", offer_id=head.get("offer_id"))
                    if not self.fresh_incoming():
                        self._overlay(None)
                await ch.send({"type": "ack"})
            elif t == "fx":
                # the peer saw us come online: play the connect glow on the same beat
                self.bus.emit("peer_fx", what=str(head.get("what", ""))[:32], device_id=peer_id)
                await ch.send({"type": "ack"})
            elif t == "consumed":
                await self._on_consumed(peer_id, head.get("offer_id", ""))
                await ch.send({"type": "ack"})
            elif t == "pull":
                await self._serve_pull(ch, head.get("offer_id", ""), peer_id)
            else:
                await ch.send({"type": "error", "error": f"unknown message {t}"})

    async def _on_offer(self, peer_id: str, head: dict, body: bytes) -> None:
        peer = self.trust.get(peer_id)
        ttl = min(float(head.get("ttl", 30)), 300.0)
        inline = head.get("inline")
        inc = Incoming(
            id=str(head["offer_id"]),
            source_id=peer_id,
            source_name=head.get("source_name") or (peer.name if peer else peer_id),
            meta=dict(head.get("meta", {})),
            files=list(head.get("files", [])),
            inline=inline,
            image=body if inline and inline.get("has_image") else None,
            expires=time.time() + ttl,
            sensitive=bool(head.get("sensitive")),
        )
        if head.get("sync"):
            if not self.cfg.edge.clipboard_sync or inline is None:
                return  # this device has clipboard sharing off: ignore quietly
            item = self._item_from(inc.meta, inline, inc.image)
            await self._apply_clipboard(item)
            self.bus.emit("clipboard_synced", meta=inc.meta, source=inc.source_name)
            return
        if head.get("auto_drop"):
            asyncio.create_task(self._receive_push(inc))
            return
        # a new grab from the same source replaces its previous offer
        for k in [k for k, v in self.incoming.items() if v.source_id == peer_id]:
            self.incoming.pop(k)
        self.incoming[inc.id] = inc
        shown = inc.meta | ({"summary": "(sensitive)"} if inc.sensitive else {})
        self.bus.emit("offer_received", offer_id=inc.id, meta=shown, source=inc.source_name, ttl=ttl)
        self._overlay(f"“{shown.get('summary', '')}” from {inc.source_name} — open your hand to drop", "carry")

    async def _on_consumed(self, peer_id: str, offer_id: str) -> None:
        push = self.pushes.pop(offer_id, None)
        if push:
            peer = self.trust.get(peer_id)
            name = peer.name if peer else peer_id
            self.history.add("sent", push.item.to_meta(), name, sensitive=bool(push.sensitive))
            self.bus.emit("delivered", offer_id=offer_id, to=name, meta=push.item.to_meta() | ({"summary": "(hidden)"} if push.sensitive else {}))
            self._overlay(f"Sent to {name}", "ok")
            return
        out = self.outgoing
        if not out or out.id != offer_id:
            return
        peer = self.trust.get(peer_id)
        name = peer.name if peer else peer_id
        self.history.add("sent", out.item.to_meta(), name, sensitive=bool(out.sensitive))
        self.outgoing = None
        others = [p for p in self.trust.all() if p.device_id != peer_id]
        asyncio.create_task(self._broadcast({"type": "withdraw", "offer_id": out.id}, others))
        self.bus.emit("delivered", offer_id=offer_id, to=name, meta=out.item.to_meta() | ({"summary": "(hidden)"} if out.sensitive else {}))
        self._overlay(f"Delivered to {name}", "ok")

    async def _serve_pull(self, ch: SecureChannel, offer_id: str, peer_id: str) -> None:
        out = self.outgoing if self.outgoing and self.outgoing.id == offer_id else self.pushes.get(offer_id)
        if not out or out.id != offer_id or out.expires <= time.time():
            await ch.send({"type": "error", "error": "offer is no longer available"})
            return
        if out.only_device and out.only_device != peer_id:
            await ch.send({"type": "error", "error": "offer was not addressed to you"})
            return
        item = out.item
        if item.kind != "files":
            content, body = self._inline(item)
            await ch.send({"type": "pull_begin", "content": content}, body)
            return
        await ch.send({"type": "pull_begin", "count": len(item.files)})
        chunk = self.cfg.transfer.chunk_bytes
        total, sent, last = item.size, 0, 0.0
        peer = self.trust.get(peer_id)
        for f in item.files:
            if not f.src_path:
                continue
            await ch.send({"type": "file_begin", "rel_path": f.rel_path, "size": f.size})
            h = hashlib.sha256()
            with open(f.src_path, "rb") as fh:
                while True:
                    data = await asyncio.to_thread(fh.read, chunk)
                    if not data:
                        break
                    h.update(data)
                    await ch.send({"type": "chunk", "rel_path": f.rel_path}, data)
                    sent += len(data)
                    if time.monotonic() - last >= PROGRESS_EVERY_S:
                        last = time.monotonic()
                        self.bus.emit("progress", offer_id=offer_id, direction="send", peer=peer.name if peer else "", done=sent, total=total)
            await ch.send({"type": "file_end", "sha256": h.hexdigest()})
        await ch.send({"type": "pull_end"})
        self.bus.emit("progress", offer_id=offer_id, direction="send", peer=peer.name if peer else "", done=total, total=total)

    # ---- background ------------------------------------------------------
    async def _housekeeping(self) -> None:
        while True:
            await asyncio.sleep(1.0)
            now = time.time()
            for k in [k for k, v in self.incoming.items() if v.expires <= now]:
                self.incoming.pop(k)
                self.bus.emit("offer_expired", offer_id=k)
                if not self.fresh_incoming():
                    self._overlay(None)
            for k in [k for k, v in self.pushes.items() if v.expires <= now]:
                self.pushes.pop(k)
            if self.outgoing and self.outgoing.expires <= now:
                await self._end_outgoing("expired")
                self.bus.emit("expired", message="Nothing was dropped in time; the grab expired.")
                self._overlay(None)
            self.history.purge()

    async def _ping_loop(self) -> None:
        while True:
            await self.ping_all()
            await asyncio.sleep(PING_INTERVAL_S)

    async def ping_all(self) -> None:
        async def one(p):
            try:
                r = await self._request(p, {"type": "ping"}, timeout=4)
                return r.get("type") == "pong"
            except Exception:
                return False

        peers = self.trust.all()
        before = {p.device_id: self.is_online(p.device_id) for p in peers}
        await asyncio.gather(*(one(p) for p in peers))
        if any(self.is_online(p.device_id) != before[p.device_id] for p in peers):
            self.bus.emit("devices_changed")

    # ---- status for the dashboard ----------------------------------------
    def status(self) -> dict:
        inc = self.fresh_incoming()
        out = self.outgoing
        return {
            "holding": None
            if not out
            else {"offer_id": out.id, "meta": out.item.to_meta() | ({"summary": "(hidden)"} if out.sensitive else {}), "expires_in": max(0, out.expires - time.time())},
            "incoming": None
            if not inc
            else {"offer_id": inc.id, "meta": inc.meta | ({"summary": "(sensitive)"} if inc.sensitive else {}), "source": inc.source_name, "expires_in": max(0, inc.expires - time.time())},
            "pending_confirm": None if not self.pending_confirm else {"kinds": self.pending_confirm.sensitive, "meta": self.pending_confirm.item.to_meta() | {"summary": "(hidden)"}},
        }
