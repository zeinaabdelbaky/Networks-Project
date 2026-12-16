"""Accounts, authentication and rooms (Student B): the plain-HTTP/REST endpoints."""
import asyncio, hashlib, hmac, os
from aiohttp import web
from state import db
from hub import hub

# Turn a password into a hash; the salt makes equal passwords look different
def pbkdf2(pw, salt):
    """PBKDF2-HMAC-SHA256, 100k iterations: slow on purpose so brute force is expensive."""
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 100_000).hex()

# Check who is making the request, using their token.
def auth(request):
    """Token from 'Authorization: Bearer ...' or ?token= (browsers cannot set headers on
    WebSocket/EventSource). Raises 401 for unknown tokens."""
    h = request.headers.get("Authorization", "")
    token = h[7:] if h.startswith("Bearer ") else request.query.get("token", "")
    user = db.user_by_token(token)
    if not user:
        raise web.HTTPUnauthorized()
    return user

# Send an error reply with an HTTP status code.
def err(msg, status=400):
    return web.json_response({"error": msg}, status=status)


# Create an account: validate, salt, hash, store, then log the user in.
# Status 409 means the username is taken.
async def register(request):
    d = await request.json()
    u, p = str(d.get("username", "")).strip().lower(), str(d.get("password", ""))
    if not (3 <= len(u) <= 20 and u.isalnum() and len(p) >= 4):
        return err("invalid username/password")
    salt = os.urandom(16)
    uid = db.create_user(u, salt.hex(), await asyncio.to_thread(pbkdf2, p, salt))   # hash off the event loop
    if uid is None:
        return err("username taken", 409)
    return web.json_response({"token": db.new_session(uid), "username": u})


# Hash the typed password with the stored salt and compare.
# Status 401 means wrong username or password.
async def login(request):
    d = await request.json()
    u, p = str(d.get("username", "")).strip().lower(), str(d.get("password", ""))
    row = db.get_user(u)
    if not row:
        return err("bad credentials", 401)
    h = await asyncio.to_thread(pbkdf2, p, bytes.fromhex(row["salt"]))
    if not hmac.compare_digest(h, row["pw_hash"]):    # constant-time compare
        return err("bad credentials", 401)
    return web.json_response({"token": db.new_session(row["id"]), "username": u})


# List my chats.
async def rooms_get(request):
    return web.json_response(db.rooms_for(auth(request)["id"]))

# Create a DM or groups then tell online members so it appears live.
async def rooms_post(request):
    user = auth(request)
    d = await request.json()
    if d.get("kind") == "dm":
        room = db.get_or_create_dm(user["id"], user["username"], str(d.get("with", "")).lower())
    else:
        room = db.create_group(user["id"], str(d.get("name", "")).strip()[:30],
                               [str(x).lower() for x in d.get("members", [])])
    if not room:
        return err("could not create room")
    await hub.push(db.member_ids(room["id"]), {"type": "room", **room})   # their room list updates live
    return web.json_response(room)
