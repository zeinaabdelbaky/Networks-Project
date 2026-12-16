# LAN Chat: Real-Time Client-Server Messaging (CSEN 503)

A real-time chat. One laptop runs the server; each team member's phone is a client using a mobile web page served by the laptop. Two application-layer protocols are implemented (WebSocket+JSON and HTTP POST+SSE), plus user accounts with persistent history and group chat.

Team: _name Dana, Zeina, Rawan, Mariam_ · Python 3.10+ · aiohttp · SQLite

## 1. How to run
```
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cd server
python app.py                      # prints the URL and a QR code
```
- Connect the laptop and phones to the **same hotspot**, then open the printed URL (or scan the QR code) on each phone. Live metrics: `<url>/dashboard`.
- Allow Python through the OS firewall when asked (TCP port 8080).
- Load test (second terminal, server running): `cd tools && python loadtest.py --n 20 --mode ws`

## 2. Repository layout
| Folder / file | Responsibility |
|---|---|
| `server/app.py` | Entry point, URL routes, LAN IP discovery |
| `server/protocols/ws.py`, `sse.py` | Protocol A and Protocol B handlers |
| `server/hub.py` | Live connections and fan-out to room members |
| `server/messaging.py` | Backlog sync and send pipeline shared by both protocols |
| `server/accounts.py` | Register, login, password hashing, rooms |
| `server/db.py` | All SQL (SQLite) |
| `server/metrics.py` | Monitoring counters |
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
- asyncio: one task per connection, one thread owns the connection table, so there are no locks and a slow phone cannot block others (each send has a 3 s timeout).
- Dead-peer detection: WebSocket ping every 5 s (closed after ~7.5 s without a pong). SSE cannot detect a vanished phone by itself, so the client POSTs `/api/ping` every 3 s and the server closes the stream after 7 s of silence. The active-connection count therefore drops within about 10 s.

## 4. Application-layer protocols
Both protocols carry the **same JSON messages**. Phones using different protocols chat together.

**Fields**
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

**Message types**
| Dir | Example | Meaning |
|---|---|---|
| C→S | `{"type":"send","room":1,"cid":"k3j","text":"hi"}` | Send a message |
| S→C | `{"type":"msg","id":57,"room":1,"from":"alice","text":"hi","ts":1763370000.1,"cid":"k3j"}` | A delivered message (also echoed to the sender) |
| S→C | `{"type":"ack","cid":"k3j","id":57,"dup":false}` | Stored in the database |
| S→C | `{"type":"room","id":2,"name":"dm:a\|b","kind":"dm","members":["a","b"]}` | A room you belong to |
| S→C | `{"type":"sync_done"}` | Backlog finished |
| S→C | `{"type":"error","cid":"k3j","reason":"bad_request"}` | Rejected |

**Protocol A: WebSocket + JSON (custom message protocol)**
- Connect: `GET /ws?token=<t>&last_id=<n>` with an Upgrade handshake, then one persistent two-way connection.
- Rules: after connecting the server sends `room` events, then every `msg` with `id > last_id`, then `sync_done`. The client sends `send`; the server replies `ack` (or `error`) on the same socket and broadcasts `msg` to all room members.
- One JSON object per text frame. Ping/pong control frames every 5 s.

**Protocol B: HTTP POST + Server-Sent Events**
- Downlink: `GET /events?token=<t>&last_id=<n>` returns `text/event-stream`. Each event is `id: <n>` (messages only) and `data: <json>` followed by a blank line. The browser resends `Last-Event-ID` on its own after a drop.
- Uplink: `POST /api/send` with the same `send` JSON; the HTTP response body is the `ack` or `error`.
- Liveness: `POST /api/ping` every 3 s; a `: keepalive` comment is written every 10 s.

**How they differ**
| | A: WebSocket | B: HTTP + SSE |
|---|---|---|
| Connections | 1, full duplex | 2 channels: a one-way stream down, separate requests up |
| Framing | WebSocket frame (2-14 byte header) | Text lines (`id:`/`data:`) down; full HTTP request and headers per send |
| Acks | On the same socket | In the HTTP response of each POST |
| Reconnect | Custom `last_id` parameter | Built-in `Last-Event-ID` (we also accept `last_id`) |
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
- *What:* a user creates a group of 3 or more people; every member receives its messages, including missed ones after being offline. Groups and DMs have separate logs.
- *How:* **main design decision:** a DM is a room with 2 members and a group is a room with N members, in one `rooms/members` model. Sending, fan-out, history and offline sync are therefore the same code for both, and each message belongs to exactly one room.
- *Limits:* membership is fixed at creation (no add, leave or rename); one DM per pair of users.

## 7. Monitoring
- `/dashboard` refreshes every second from `/metrics`: active connections (WS / SSE), messages total, messages per second, bytes in/out (total and per second), duplicates rejected, server processing p50/p95.
- A closed socket is handled in `try/finally` and `Hub.push()` drops failed or stuck connections, so other clients are never disturbed.

## 8. Performance evaluation
**Setup:** server and load test run on the same laptop (HP, Intel Core i7-8550U, 12 GB RAM, HDD, Windows 64-bit), so sender and receiver share one clock and latency is exact. Message size ~18 bytes (a timestamp string). Exp 1: 20 clients x 10 rounds = 200 messages per protocol. Exp 2: 5 rounds per client count. Exp 3 is measured on phones over a phone hotspot (iPhone 17) by C.

| Exp | Metric | Method |
|---|---|---|
| 1 | Protocol comparison: one-way latency, WS vs SSE+POST | `loadtest.py --n 20 --mode ws` / `sse`, 10 rounds each (200 messages) |
| 2 | Scalability, which also compares group fan-out size | N = 5, 10, 25, 50, 100, 200 clients in one group, p50/p95 latency and loss |
| 3 | Network conditions: distance from the access point | Header round-trip time on a phone, 20 readings near vs far |

| Results (TODO) | clients | p50 ms | p95 ms | loss % |
|---|---|---|---|---|
| WS | 20 | | | |
| SSE | 20 | | | |

- **Explanation:**
  - WS is faster because each message is one small frame (2-14 byte header) on an open connection; SSE+POST sends a full HTTP request with headers for every message.
  - Latency grows with N because each message is delivered to N clients, so one round of N senders causes N x N deliveries.
  - The time is spent in the single event loop, JSON encoding and the SQLite commit per message.
  - Exp 1-2 run on localhost, so they exclude Wi-Fi effects. Exp 3 covers distance: a weak signal causes retransmissions, which raise latency.
## 9. Limitations and future work
- No TLS or end-to-end encryption; token in the URL; single server process; unpaginated history.

## 10. Team contributions
| Member | Owned |
|---|---|
| A | `server/app.py`, `hub.py`, `messaging.py`, `protocols/`, network setup |
| B | `server/db.py`, `server/accounts.py`, security and persistence |
| C | `client/index.html`, UI, reconnect and outbox logic, Exp 3 |
| D | `server/metrics.py`, `client/dashboard.html`, `tools/`, Exp 1-2, PDF |
