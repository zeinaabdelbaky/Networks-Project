"""Live connections (Student A). The Hub does not care which protocol a client uses:
both WSConn and SSEConn expose the same send() method."""
import asyncio, json, time
from state import metrics

SEND_TIMEOUT = 3        # seconds: a stuck phone must never delay anyone else's messages


class Conn:
    def __init__(self, uid):
        self.uid = uid


class WSConn(Conn):
    """Protocol A connection: one JSON text frame per message."""
    kind = "ws"

    def __init__(self, uid, ws):
        super().__init__(uid)
        self.ws = ws

    async def send(self, obj):
        data = json.dumps(obj, separators=(",", ":"))
        await self.ws.send_str(data)
        metrics.bytes_out += len(data)

    def kill(self):
        asyncio.ensure_future(self.ws.close())      # client sees a close, reconnects and re-syncs


class SSEConn(Conn):
    """Protocol B downlink: text/event-stream frames (id:/data: lines, blank line terminates)."""
    kind = "sse"

    def __init__(self, uid, resp):
        super().__init__(uid)
        self.resp = resp
        self.last_seen = time.time()    # refreshed by the client's POST /api/ping
        self.dead = False

    async def send(self, obj):
        head = f"id: {obj['id']}\n" if obj["type"] == "msg" else ""   # id: enables Last-Event-ID resume
        frame = (head + f"data: {json.dumps(obj, separators=(',', ':'))}\n\n").encode()
        await self.resp.write(frame)
        metrics.bytes_out += len(frame)

    def kill(self):
        self.dead = True                # the SSE handler loop notices and ends the stream


class Hub:
    """uid -> set of live connections (a user can have several devices)."""

    def __init__(self):
        self.conns = {}

    def add(self, c):
        self.conns.setdefault(c.uid, set()).add(c)

    def remove(self, c):
        s = self.conns.get(c.uid)
        if s:
            s.discard(c)
            if not s:
                del self.conns[c.uid]

    async def _send(self, c, obj):
        await asyncio.wait_for(c.send(obj), SEND_TIMEOUT)

    async def push(self, uids, obj):
        """Send obj to every connection of every user in uids, concurrently.
        A failing or stuck connection is dropped and closed; all others are unaffected."""
        targets = [c for u in uids for c in list(self.conns.get(u, ()))]
        results = await asyncio.gather(*(self._send(c, obj) for c in targets), return_exceptions=True)
        for c, r in zip(targets, results):
            if isinstance(r, Exception):
                self.remove(c)
                c.kill()


hub = Hub()
