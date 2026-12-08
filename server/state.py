"""Shared singletons (Student A): ONE database handle and ONE metrics object for the whole server.
Every other module imports them from here, so there is a single source of truth."""
from pathlib import Path
from db import DB
from metrics import Metrics

db = DB(str(Path(__file__).parent / "chat.db"))   # same file no matter where the server is started
metrics = Metrics()
