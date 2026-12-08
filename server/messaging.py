"""Message pipeline shared by BOTH protocols (Student A): backlog sync and send."""
import time
from state import db, metrics
from hub import hub

MAX_LEN = 2000


def to_int(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


async def attach(conn, last_id):
    """Register + read backlog with NO await between => no message can fall in a gap.
    (The event loop cannot switch tasks between these synchronous lines.)"""
    hub.add(conn)
    rooms = db.rooms_for(conn.uid)
    backlog = db.messages_since(conn.uid, last_id)
    for r in rooms:
        await conn.send({"type": "room", **r})
    for m in backlog:
        await conn.send(m)
    await conn.send({"type": "sync_done"})


async def do_send(user, d):
    """Validate -> store (idempotent) -> fan out -> ack. The text is stored EXACTLY as typed."""
    t0 = time.perf_counter()
    rid, cid = d.get("room"), str(d.get("cid", ""))[:64]
    text = d.get("text")
    valid = (isinstance(rid, int) and cid and isinstance(text, str)
             and text.strip() != "" and len(text) <= MAX_LEN)
    if not valid or not db.is_member(user["id"], rid):
        return {"type": "error", "cid": cid, "reason": "bad_request"}
    mid, ts, new = db.add_message(user["id"], rid, cid, text)
    if new:
        metrics.on_message()
        await hub.push(db.member_ids(rid), {"type": "msg", "id": mid, "room": rid,
                                            "from": user["username"], "text": text, "ts": ts, "cid": cid})
    else:
        metrics.dups += 1
    metrics.proc_ms.append((time.perf_counter() - t0) * 1000)
    return {"type": "ack", "cid": cid, "id": mid, "dup": not new}
