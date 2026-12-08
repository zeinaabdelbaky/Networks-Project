"""Protocol A (Student A): WebSocket carrying one JSON object per text frame."""
import json, logging
from aiohttp import web, WSMsgType
from state import metrics
from hub import hub, WSConn
from messaging import attach, do_send, to_int
from accounts import auth

log = logging.getLogger("chat.ws")


async def ws_handler(request):
    user = auth(request)
    # heartbeat=5: aiohttp pings every 5 s and closes if no pong within 2.5 s, so a phone that
    # vanished (airplane mode) is detected in about 7 s and the connection count drops.
    ws = web.WebSocketResponse(heartbeat=5)
    await ws.prepare(request)
    conn = WSConn(user["id"], ws)
    metrics.opened("ws")
    try:
        await attach(conn, to_int(request.query.get("last_id")))
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            metrics.bytes_in += len(msg.data)
            try:
                d = json.loads(msg.data)
            except ValueError:
                await conn.send({"type": "error", "reason": "bad_json"})
                continue
            if isinstance(d, dict) and d.get("type") == "send":
                await conn.send(await do_send(user, d))
    except Exception as e:
        log.info("ws closed: %r", e)
    finally:
        hub.remove(conn)
        metrics.closed("ws")
    return ws
