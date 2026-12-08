"""Entry point (Student A): routes, LAN discovery, startup.   Run:  cd server && python app.py"""
import logging, socket
from aiohttp import web
from protocols.ws import ws_handler
from protocols.sse import send_http, sse_handler, ping_handler


async def hello(request):
    return web.Response(text="Chat server is running")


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
        web.get("/", hello), web.get("/ws", ws_handler),
        web.post("/api/send", send_http), web.get("/events", sse_handler), web.post("/api/ping", ping_handler)])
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
