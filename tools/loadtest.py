"""Simulate N clients in one group room; report latency and loss (Student D).

Usage: python loadtest.py --n 50 --mode ws|sse|mix --rounds 5 --interval 1.0 \
           [--host http://127.0.0.1:8080] [--csv ../docs/results.csv] [--label note]
Runs on one machine => sender and receiver share ONE clock, so one-way latency is exact.
"""
import argparse, asyncio, csv, json, os, statistics, time, uuid
import aiohttp

pingers = []   # background /api/ping tasks of simulated SSE clients


def pct(xs, q):
    return sorted(xs)[min(len(xs) - 1, int(len(xs) * q))]


def stats(xs):
    if not xs:
        return "n/a"
    return (f"mean={statistics.mean(xs):.1f} p50={pct(xs, .5):.1f} "
            f"p95={pct(xs, .95):.1f} max={max(xs):.1f} ms")


async def token_for(s, host, name):
    body = {"username": name, "password": "pw12345"}
    r = await s.post(f"{host}/api/register", json=body)
    if r.status == 409:
        r = await s.post(f"{host}/api/login", json=body)
    return (await r.json())["token"]


async def open_ws(s, host, tok):
    ws = await s.ws_connect(f"{host}/ws?token={tok}&last_id=999999999")   # huge last_id => skip backlog

    async def send(o):
        await ws.send_str(json.dumps(o))

    async def gen():
        async for m in ws:
            if m.type == aiohttp.WSMsgType.TEXT:
                yield json.loads(m.data)
    return send, gen()


async def open_sse(s, host, tok):
    resp = await s.get(f"{host}/events?token={tok}&last_id=999999999")

    async def keepalive():
        # The server closes an SSE stream after 7 s without POST /api/ping, so (like the real
        # phone page) every simulated SSE client pings every 3 s.
        while True:
            await asyncio.sleep(3)
            async with s.post(f"{host}/api/ping", headers={"Authorization": "Bearer " + tok}) as r:
                await r.read()
    pingers.append(asyncio.create_task(keepalive()))

    async def send(o):
        async with s.post(f"{host}/api/send", json=o, headers={"Authorization": "Bearer " + tok}) as r:
            await r.read()

    async def gen():
        async for line in resp.content:
            line = line.decode().strip()
            if line.startswith("data: "):
                yield json.loads(line[6:])
    return send, gen()


async def main(a):
    oneway, rtt = [], []
    conn = aiohttp.TCPConnector(limit=0)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=None), connector=conn) as s:
        toks = [await token_for(s, a.host, f"lt{i}") for i in range(a.n)]
        # lt0 creates a group containing everyone; every message is then delivered to all N members
        r = await s.post(f"{a.host}/api/rooms", headers={"Authorization": "Bearer " + toks[0]},
                         json={"kind": "group", "name": "load", "members": [f"lt{i}" for i in range(1, a.n)]})
        room = (await r.json())["id"]
        senders, readers = [], []
        for i, tok in enumerate(toks):
            mode = a.mode if a.mode != "mix" else ("ws" if i % 2 == 0 else "sse")
            send, gen = await (open_ws if mode == "ws" else open_sse)(s, a.host, tok)

            async def reader(gen=gen, me=f"lt{i}"):
                async for ev in gen:
                    if ev["type"] == "msg":
                        d = (time.time() - float(ev["text"])) * 1000   # text carries the send timestamp
                        (rtt if ev["from"] == me else oneway).append(d)
            senders.append(send)
            readers.append(asyncio.create_task(reader()))
        t0 = time.time()
        for _ in range(a.rounds):
            await asyncio.gather(*(snd({"type": "send", "room": room, "cid": uuid.uuid4().hex,
                                        "text": str(time.time())}) for snd in senders))
            await asyncio.sleep(a.interval)
        for _ in range(600):                         # drain: wait for all deliveries, at most 60 s
            if len(oneway) + len(rtt) >= a.rounds * a.n * a.n:
                break
            await asyncio.sleep(0.1)
        for r in readers + pingers:
            r.cancel()
        expected = a.rounds * a.n * a.n              # every msg goes to every member incl. sender
        got = len(oneway) + len(rtt)
        loss = 100 * (expected - got) / expected
        dur = time.time() - t0
        print(f"clients={a.n} mode={a.mode} sent={a.rounds*a.n} deliveries expected={expected} got={got} "
              f"loss={loss:.2f}% duration={dur:.1f}s")
        print("one-way latency (sender->other clients):", stats(oneway))
        print("sender echo RTT (sender->server->sender):", stats(rtt))
        if a.csv:
            new = not os.path.exists(a.csv)
            with open(a.csv, "a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["label", "mode", "clients", "rounds", "loss_pct",
                                "oneway_mean_ms", "oneway_p50_ms", "oneway_p95_ms"])
                if oneway:
                    w.writerow([a.label, a.mode, a.n, a.rounds, f"{loss:.2f}",
                                f"{statistics.mean(oneway):.1f}", f"{pct(oneway, .5):.1f}", f"{pct(oneway, .95):.1f}"])


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--n", type=int, default=10, help="number of clients (at least 2)")
    p.add_argument("--mode", default="ws", choices=["ws", "sse", "mix"])
    p.add_argument("--rounds", type=int, default=5)
    p.add_argument("--interval", type=float, default=1.0)
    p.add_argument("--host", default="http://127.0.0.1:8080")
    p.add_argument("--csv", default="")
    p.add_argument("--label", default="")
    asyncio.run(main(p.parse_args()))
