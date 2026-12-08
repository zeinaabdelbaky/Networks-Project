"""Protocol B (Student A): HTTP POST for uplink + Server-Sent Events for downlink."""
import asyncio, logging, time
from aiohttp import web
from state import metrics
from hub import hub, SSEConn
from messaging import attach, do_send, to_int
from accounts import auth, err

log = logging.getLogger("chat.sse")
SSE_TIMEOUT = 7          # seconds without a client ping => treat the phone as gone


async def send_http(request):
    """Uplink: the body is the same 'send' JSON as Protocol A; the response body is the ack."""
    user = auth(request)
    try:
        d = await request.json()
    except ValueError:
        return err("bad json")
    metrics.bytes_in += request.content_length or 0
    return web.json_response(await do_send(user, d if isinstance(d, dict) else {}))


async def ping_handler(request):
    """The client calls this every 3 s. An SSE stream gives the server no way to notice a phone
    that silently vanished, so liveness is proved by these pings instead."""
    user = auth(request)
    for c in list(hub.conns.get(user["id"], ())):
        if isinstance(c, SSEConn):
            c.last_seen = time.time()
    return web.json_response({"ok": True})


async def sse_handler(request):
    user = auth(request)
    last = max(to_int(request.headers.get("Last-Event-ID")), to_int(request.query.get("last_id")))
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache"})
    await resp.prepare(request)
    conn = SSEConn(user["id"], resp)
    metrics.opened("sse")
    try:
        await attach(conn, last)
        ticks = 0
        while not conn.dead and time.time() - conn.last_seen <= SSE_TIMEOUT:
            await asyncio.sleep(2)
            ticks += 1
            if ticks % 5 == 0:                         # keep-alive comment every 10 s
                await resp.write(b": keepalive\n\n")
    except Exception as e:
        log.info("sse closed: %r", e)
    finally:
        hub.remove(conn)
        metrics.closed("sse")
    return resp
