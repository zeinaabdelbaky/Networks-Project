"""In-process monitoring counters (Student D); exposed at /metrics as JSON."""
import time
from collections import deque


class Metrics:
    def __init__(self):
        self.start = time.time()
        self.msgs = 0
        self.dups = 0
        self.bytes_in = 0
        self.bytes_out = 0
        self.active = {"ws": 0, "sse": 0}
        self.opened_total = {"ws": 0, "sse": 0}
        self.recent = deque()                 # timestamps of recent messages
        self.proc_ms = deque(maxlen=2000)     # server processing time per send

    def opened(self, kind): self.active[kind] += 1; self.opened_total[kind] += 1
    def closed(self, kind): self.active[kind] = max(0, self.active[kind] - 1)
    def on_message(self): self.msgs += 1; self.recent.append(time.time())

    def snapshot(self):
        now = time.time()
        while self.recent and self.recent[0] < now - 10:
            self.recent.popleft()
        p = sorted(self.proc_ms)
        return {
            "uptime_s": round(now - self.start, 1),
            "active_connections": dict(self.active),
            "active_total": sum(self.active.values()),
            "connections_opened_total": dict(self.opened_total),
            "messages_total": self.msgs,
            "duplicates_rejected": self.dups,
            "msgs_per_sec_10s": round(len(self.recent) / 10, 2),
            "bytes_in": self.bytes_in, "bytes_out": self.bytes_out,
            "server_proc_ms_p50": round(p[len(p) // 2], 3) if p else 0,
            "server_proc_ms_p95": round(p[int(len(p) * .95)], 3) if p else 0,
        }
