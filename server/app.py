"""Entry point (Student A): routes, LAN discovery, startup.   Run:  cd server && python app.py"""
import logging, socket
from pathlib import Path
from aiohttp import web
from state import metrics
from accounts import register, login, rooms_get, rooms_post
from protocols.ws import ws_handler
from protocols.sse import send_http, sse_handler, ping_handler

CLIENT = Path(__file__).parent.parent / "client"


def page(name):
    async def h(request):
        return web.FileResponse(CLIENT / name)
    return h


async def metrics_handler(request):
    return web.json_response(metrics.snapshot())


def lan_ip():
    """UDP 'connect' sends no packet; it just makes the OS pick the outgoing LAN interface."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def make_app():
    app = web.Application()
    app.add_routes([
        web.get("/", page("index.html")), web.get("/dashboard", page("dashboard.html")),
        web.post("/api/register", register), web.post("/api/login", login),
        web.get("/api/rooms", rooms_get), web.post("/api/rooms", rooms_post),
        web.get("/ws", ws_handler),
        web.post("/api/send", send_http), web.get("/events", sse_handler), web.post("/api/ping", ping_handler),
        web.get("/metrics", metrics_handler)])
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    url = f"http://{lan_ip()}:8080"
    print(f"\nOpen on phones: {url}\nDashboard:      {url}/dashboard\n")
    try:
        import qrcode
        q = qrcode.QRCode(border=1)
        q.add_data(url)
        q.print_ascii(invert=True)
    except ImportError:
        pass
    web.run_app(make_app(), host="0.0.0.0", port=8080, print=None)
