# LAN Chat: Real-Time Client-Server Messaging (CSEN 503)

A real-time chat. One laptop runs the server; each team member's phone is a client using a mobile web page served by the laptop. Two application-layer protocols are implemented (WebSocket+JSON and HTTP POST+SSE), plus user accounts with persistent history and group chat.

Team: Dana, Zeina, Rawan, Mariam · Python 3.10+ · aiohttp · SQLite

## 1. How to run
Windows (Command Prompt):
```
py -m venv .venv
.venv\Scripts\activate.bat
python -m pip install -r requirements.txt
cd server
python app.py
```
- Connect the laptop and phones to the **same hotspot**, then open the printed URL (or scan the QR code) on each phone. Live metrics: `<url>/dashboard`.
- Load test (second terminal, server running): `cd tools && python loadtest.py --n 20 --mode ws`

## 2. Repository layout
| Folder / file | Responsibility |
|---|---|
| `server/app.py` | Entry point, URL routes, LAN IP discovery |
| `server/protocols/ws.py`, `sse.py` | Protocol A and Protocol B handlers |
| `server/hub.py` | Live connections and fan-out to room members |
| `server/messaging.py` | Backlog sync and send pipeline shared by both protocols |
| `server/accounts.py`, `db.py` | Register, login, password hashing, rooms; all SQL (SQLite) |
| `server/state.py`, `metrics.py` | Shared objects and monitoring counters |
| `client/` | Phone web app (`index.html`) and metrics dashboard (`dashboard.html`) |
| `tools/` | Load-test and experiment scripts |
| `docs/` | Design PDF and raw results |

## 3. Design decisions per layer
**Link layer**
- All devices join one Wi-Fi hotspot. University Wi-Fi often has *client isolation* (devices cannot reach each other), so we use a hotspot.

**Network layer**
- IPv4 on a private LAN. The server binds `0.0.0.0` (all interfaces), because `127.0.0.1` would refuse phones.
- The server prints its LAN IP as a URL and QR code, so nobody edits code or config on a phone.

**Transport layer**
- **TCP** only. Browsers cannot open raw TCP/UDP sockets, and TCP's reliable ordered delivery supports no loss and no duplication.
- **asyncio:** one task per connection, one thread owns the connection table, so there are no locks and a slow phone cannot block others (each send has a 3 s timeout).
- **Dead-peer detection:** WebSocket ping every 5 s (closed after ~7.5 s without a pong). SSE cannot detect a vanished phone by itself, so the client POSTs `/api/ping` every 3 s and the server closes the stream after 7 s of silence. The active-connection count therefore drops within about 10 s.

## 4. Application-layer protocols
Both protocols carry the **same JSON messages**. Phones using different protocols chat together.

| Field | Meaning |
|---|---|
| `type` | Message kind: `send`, `msg`, `ack`, `room`, `sync_done`, `error` |
| `room` | Integer id of the chat room (a DM or a group) |
| `cid` | Client-generated unique id of one message; makes retries safe |
| `text` | Message body, stored and delivered exactly as typed (1-2000 chars) |
| `id` | Server-assigned, increasing message id (the global order) |
| `from` | Sender's username |
| `ts` | Server timestamp (seconds since epoch) |
| `dup` | In an `ack`: true if this `cid` had already been stored |
| `name`, `kind`, `members` | In `room`: display name, `dm` or `group`, member usernames |
| `reason` | In `error`: `bad_request` or `bad_json` |

Up = client to server, Down = server to client.

| Dir | Example | Meaning |
|---|---|---|
| Up | `{"type":"send","room":1,"cid":"k3j","text":"hi"}` | Send a message |
| Down | `{"type":"msg","id":57,"room":1,"from":"alice","text":"hi","ts":1763370000.1,"cid":"k3j"}` | A delivered message (also echoed to the sender) |
| Down | `{"type":"ack","cid":"k3j","id":57,"dup":false}` | Stored in the database |
| Down | `{"type":"room","id":2,"name":"team","kind":"group","members":["a","b","c"]}` | A room you belong to |
| Down | `{"type":"sync_done"}` | Backlog finished |
| Down | `{"type":"error","cid":"k3j","reason":"bad_request"}` | Rejected |

**Protocol A: WebSocket + JSON (custom message protocol)**
- Connect: `GET /ws?token=<t>&last_id=<n>` with an Upgrade handshake, then one persistent two-way connection.
- Rules: after connecting the server sends `room` events, then every `msg` with `id > last_id`, then `sync_done`. The client sends `send`; the server replies `ack` (or `error`) on the same socket and broadcasts `msg` to all room members.
- One JSON object per text frame. Ping/pong control frames every 5 s.

**Protocol B: HTTP POST + Server-Sent Events**
- Downlink: `GET /events?token=<t>&last_id=<n>` returns `text/event-stream`. Each event is `id: <n>` (messages only) and `data: <json>` followed by a blank line. The server also honours `Last-Event-ID` (sent by browsers that auto-reconnect); our client reconnects explicitly with `last_id`.
- Uplink: `POST /api/send` with the same `send` JSON; the HTTP response body is the `ack` or `error`.
- Liveness: `POST /api/ping` every 3 s; a `: keepalive` comment is written every 10 s.

**How they differ**
| | A: WebSocket | B: HTTP + SSE |
|---|---|---|
| Connections | 1, full duplex | 2 channels: a one-way stream down, separate requests up |
| Framing | WebSocket frame (2-14 byte header) | Text lines (`id:`/`data:`) down; full HTTP request and headers per send |
| Acks | On the same socket | In the HTTP response of each POST |
| Reconnect | Custom `last_id` parameter | `Last-Event-ID` supported by the server; our client sends `last_id` |
| Dead-peer detection | Protocol ping/pong | Application-level `/api/ping` |
| Cost | Lowest per-message overhead | Highest (headers on every message) |

Plain HTTP/REST is also used for the web page, `/api/register`, `/api/login` and `/api/rooms`; it is not counted as a protocol above.

## 5. Reliability: no loss, no duplication, instant sync
- Server-assigned `id` (SQLite AUTOINCREMENT) gives one total order; client clocks cannot be trusted.
- **No loss:** the client keeps unconfirmed messages in an outbox and resends them after reconnecting; the server commits to SQLite before acking or broadcasting.
- **No duplication:** `UNIQUE(sender_id, cid)` makes a retry return the original `id` with `dup:true`; the client also ignores any `id` it already holds.
- **Reconnect sync:** the client sends `last_id`; the server registers the connection and reads the backlog with no `await` between, so every message arrives either live or in the backlog, never in a gap.

## 6. Additional features
**Registration and persistent storage**
- *What:* users register and log in; every message is saved in SQLite, so logging in on any device shows the full history, and nothing accepted is lost when the server restarts.
- *How:* tables `users, sessions, rooms, members, messages`. Passwords are stored as PBKDF2-HMAC-SHA256 hashes (100k iterations, random 16-byte salt), never in plain text. **Main design decision:** history is a database query, not client state, so any device gets it. Messages are committed before they are acknowledged.
- *Limits:* no TLS, so the token travels in clear text on the LAN; the token is in the URL because browser WebSocket/EventSource cannot set headers; sessions never expire; the whole history is sent on login (no pagination); SQLite allows one writer.

**Group chat**
- *What:* a user creates a named group with other users (tested with 3-4 members); every member receives its messages, including missed ones after being offline. Groups and DMs have separate logs.
- *How:* **main design decision:** a DM is a room with 2 members and a group is a room with N members, in one `rooms/members` model. Sending, fan-out, history and offline sync are therefore the same code for both, and each message belongs to exactly one room.
- *Limits:* membership is fixed at creation (no add, leave or rename); one DM per pair of users.

## 7. Monitoring
- `/dashboard` refreshes every second from `/metrics`: active connections (WS / SSE), messages total, messages per second, bytes in/out (total and per second), duplicates rejected, server processing p50/p95.
- A closed socket is handled in `try/finally` and `Hub.push()` drops failed or stuck connections, so other clients are never disturbed.

## 8. Performance evaluation
**Setup**
- Exp 1-2: server and load test on one laptop (HP, Intel Core i7-8550U, 12 GB RAM, HDD, Windows 64-bit) over localhost, so both timestamps come from one clock. Each row is one run.
- Message: a ~18-byte timestamp string. SSE test clients send the same 3 s `/api/ping` as the phone web client.
- **How latency is measured:** the message text is the sender's `time.time()`. When a message arrives, the receiving test client subtracts that value from its own `time.time()`. Sender and receivers run in one process on one laptop, so they share one clock and the result is exact one-way latency (not RTT/2). The sender's own echo is excluded.
- **Rounds and statistics:** in each round every client sends one message, then all wait 1 s; each message is delivered to all N members. p50 is the median delivery time and p95 the value that 95% of deliveries stay under. Loss % = (expected - received deliveries) / expected, with expected = rounds x N x N.

**Exp 1: protocol comparison** (20 clients x 10 rounds = 200 messages per protocol)

- Method: `loadtest.py --n 20 --rounds 10` with `--mode ws`, then `--mode sse`; only the protocol changes. SSE clients send with `POST /api/send` and receive on `/events`.

| Protocol | p50 ms | p95 ms | mean ms | loss % |
|---|---|---|---|---|
| A: WebSocket | 28.7 | 41.2 | 27.4 | 0.00 |
| B: HTTP+SSE | 40.5 | 166.0 | 49.3 | 0.00 |

- WebSocket was faster (p95 about 4x lower). WebSocket sends one small frame on an open connection; SSE+POST sends a full HTTP request with headers for every message.

**Exp 2: scalability and group size** (WebSocket, one group, 5 rounds; N = 2 is the size of a DM)

- Method: `loadtest.py --n N --mode ws --rounds 5` with N users in one group; only N changes.

| Clients N | Messages sent | Deliveries per round | p50 ms | p95 ms | loss % |
|---|---|---|---|---|---|
| 2 | 10 | 4 | 1.7 | 1.9 | 0.00 |
| 5 | 25 | 25 | 4.2 | 5.1 | 0.00 |
| 10 | 50 | 100 | 12.2 | 20.1 | 0.00 |
| 25 | 125 | 625 | 40.0 | 263.9 | 0.00 |
| 50 | 250 | 2500 | 154.6 | 445.8 | 0.00 |
| 100 | 500 | 10000 | 628.5 | 922.9 | 0.00 |
| 200 | 1000 | 40000 | 5272.2 | 8605.8 | 0.00 |

- Latency grows with N: each message goes to all N members, so one round causes N x N deliveries, which queue on the single event loop.
- The work per message is JSON encoding, the sends and one SQLite commit.
- p95 shows the slow tail that an average hides.
- At N = 200 all 200,000 deliveries arrived when the test waited for them (up to 60 s); a first run that stopped after 2 s counted 40% as lost. The test clients also share the laptop's CPU.

**Exp 3: distance from the access point** (2 clients, WebSocket, iPhone 17, round-trip time from the app header, 20 readings per position, short text message)

- Method: the page records the time when Send is pressed and when the server's echo of that message arrives; the header shows the difference (one Wi-Fi round trip plus server processing). At each position 20 messages were sent one at a time and the 20 readings were noted. Laptop and phone were on the same Wi-Fi; near = about 1 m from the router, far = another room.

| Position | median ms | mean ms | min ms | max ms |
|---|---|---|---|---|
| Near (about 1 m) | 34.5 | 298 | 15 | 2196 |
| Far (other room) | 626.5 | 1352 | 9 | 8049 |

- Exp 1-2 exclude Wi-Fi effects. With distance the signal weakens, so frames are retransmitted and sent at lower rates, which raises latency.
- Spikes also occurred near the router (likely Wi-Fi delays such as phone power saving), so compare the medians.

## 9. Limitations and future work
- No TLS or end-to-end encryption; token in the URL; single server process; unpaginated history; group membership fixed at creation.

## 10. Team contributions
| Member | Owned |
|---|---|
| Dana | `server/app.py`, `hub.py`, `messaging.py`, `state.py`, `protocols/`, network setup |
| Zeina | `server/db.py`, `server/accounts.py`, security and persistence |
| Rawan | `client/index.html`: UI, reconnect and outbox logic |
| Mariam | `server/metrics.py`, `client/dashboard.html`, `tools/`, Exp 1-3, report |
