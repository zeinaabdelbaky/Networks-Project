"""All persistence (Student B). SQLite gives ACID durability with zero setup.

Every SQL statement in the project lives in this file, so the networking code
never contains SQL and the database can be tested on its own (tests/test_db.py).
"""
import sqlite3, time, secrets

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
  salt TEXT NOT NULL, pw_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
CREATE TABLE IF NOT EXISTS rooms(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL);  -- 'dm' | 'group'
CREATE TABLE IF NOT EXISTS members(
  room_id INTEGER NOT NULL REFERENCES rooms(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  PRIMARY KEY(room_id, user_id));
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,          -- global total order
  room_id INTEGER NOT NULL, sender_id INTEGER NOT NULL,
  cid TEXT NOT NULL, body TEXT NOT NULL, ts REAL NOT NULL,
  UNIQUE(sender_id, cid));                       -- idempotency => no duplicates
"""


class DB:
    def __init__(self, path="chat.db"):
        # check_same_thread=False: we only touch it from the event-loop thread anyway.
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")      # readers don't block the writer
        self.c.execute("PRAGMA synchronous=NORMAL")
        self.c.executescript(SCHEMA)

    # ---- users / sessions ----
    def create_user(self, username, salt_hex, pw_hash):
        """Returns the new user id, or None if the username already exists."""
        try:
            cur = self.c.execute("INSERT INTO users(username,salt,pw_hash) VALUES(?,?,?)",
                                 (username, salt_hex, pw_hash))
            self.c.commit()
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def get_user(self, username):
        return self.c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()

    def new_session(self, uid):
        token = secrets.token_urlsafe(24)
        self.c.execute("INSERT INTO sessions VALUES(?,?)", (token, uid))
        self.c.commit()
        return token

    def user_by_token(self, token):
        r = self.c.execute("SELECT u.id,u.username FROM sessions s JOIN users u ON u.id=s.user_id "
                           "WHERE s.token=?", (token,)).fetchone()
        return dict(r) if r else None

    # ---- rooms ----
    def _room(self, rid):
        r = self.c.execute("SELECT id,name,kind FROM rooms WHERE id=?", (rid,)).fetchone()
        mem = [x["username"] for x in self.c.execute(
            "SELECT u.username FROM members m JOIN users u ON u.id=m.user_id WHERE m.room_id=?", (rid,))]
        return {"id": r["id"], "name": r["name"], "kind": r["kind"], "members": mem}

    def rooms_for(self, uid):
        ids = [r["room_id"] for r in self.c.execute("SELECT room_id FROM members WHERE user_id=?", (uid,))]
        return [self._room(i) for i in ids]

    def member_ids(self, rid):
        return [r["user_id"] for r in self.c.execute("SELECT user_id FROM members WHERE room_id=?", (rid,))]

    def is_member(self, uid, rid):
        return self.c.execute("SELECT 1 FROM members WHERE room_id=? AND user_id=?", (rid, uid)).fetchone() is not None

    def get_or_create_dm(self, uid, uname, other):
        """A DM is just a room of kind 'dm' with exactly two members."""
        o = self.get_user(other)
        if not o or o["id"] == uid:
            return None
        name = "dm:" + "|".join(sorted([uname, o["username"]]))   # sorted => same name for both sides
        row = self.c.execute("SELECT id FROM rooms WHERE name=? AND kind='dm'", (name,)).fetchone()
        if row:
            return self._room(row["id"])
        rid = self.c.execute("INSERT INTO rooms(name,kind) VALUES(?, 'dm')", (name,)).lastrowid
        self.c.executemany("INSERT INTO members VALUES(?,?)", [(rid, uid), (rid, o["id"])])
        self.c.commit()
        return self._room(rid)

    def create_group(self, uid, name, usernames):
        ids = {uid}
        for u in usernames:
            r = self.get_user(u)
            if not r:
                return None
            ids.add(r["id"])
        if not name or len(ids) < 2:
            return None
        rid = self.c.execute("INSERT INTO rooms(name,kind) VALUES(?, 'group')", (name,)).lastrowid
        self.c.executemany("INSERT INTO members VALUES(?,?)", [(rid, i) for i in ids])
        self.c.commit()
        return self._room(rid)

    # ---- messages ----
    def add_message(self, uid, rid, cid, text):
        """Returns (id, ts, is_new). A retry with the same cid returns the original row."""
        ts = time.time()
        try:
            cur = self.c.execute("INSERT INTO messages(room_id,sender_id,cid,body,ts) VALUES(?,?,?,?,?)",
                                 (rid, uid, cid, text, ts))
            self.c.commit()
            return cur.lastrowid, ts, True
        except sqlite3.IntegrityError:
            r = self.c.execute("SELECT id,ts FROM messages WHERE sender_id=? AND cid=?", (uid, cid)).fetchone()
            return r["id"], r["ts"], False

    def messages_since(self, uid, last_id):
        """Backlog: every message with id > last_id in rooms the user belongs to."""
        rows = self.c.execute(
            "SELECT m.id,m.room_id,u.username,m.body,m.ts,m.cid FROM messages m "
            "JOIN members mb ON mb.room_id=m.room_id AND mb.user_id=? "
            "JOIN users u ON u.id=m.sender_id WHERE m.id>? ORDER BY m.id", (uid, last_id)).fetchall()
        return [{"type": "msg", "id": r["id"], "room": r["room_id"], "from": r["username"],
                 "text": r["body"], "ts": r["ts"], "cid": r["cid"]} for r in rows]
