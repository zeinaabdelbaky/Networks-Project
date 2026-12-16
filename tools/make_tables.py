"""Turn docs/results.csv into the Markdown tables used in README section 8 (Student D).
Usage (from the repo root): python tools/make_tables.py docs/results.csv
Only the standard library is needed. Paste the printed tables into README.md section 8."""
import csv, sys

rows = list(csv.DictReader(open(sys.argv[1] if len(sys.argv) > 1 else "docs/results.csv")))
last = {}                      # if an experiment was run twice, the newest row wins
for r in rows:
    last[(r["label"], r["mode"], int(r["clients"]))] = r

print("**Exp 1: WS vs SSE+POST** (20 clients x 10 rounds = 200 messages, 4000 deliveries each)\n")
print("| Protocol | p50 ms | p95 ms | mean ms | loss % |\n|---|---|---|---|---|")
for mode, name in (("ws", "A: WebSocket"), ("sse", "B: HTTP+SSE")):
    r = last.get(("exp1-protocol", mode, 20))
    if r:
        print(f"| {name} | {r['oneway_p50_ms']} | {r['oneway_p95_ms']} | {r['oneway_mean_ms']} | {r['loss_pct']} |")

print("\n**Exp 2: scalability** (WebSocket, 5 rounds, every client sends once per round)\n")
print("| Clients N | Deliveries per round (N x N) | p50 ms | p95 ms | loss % |\n|---|---|---|---|---|")
for n in sorted(k[2] for k in last if k[0] == "exp2-scalability"):
    r = last[("exp2-scalability", "ws", n)]
    print(f"| {n} | {n*n} | {r['oneway_p50_ms']} | {r['oneway_p95_ms']} | {r['loss_pct']} |")
