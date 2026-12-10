import json, os, sqlite3
from contextlib import contextmanager

@contextmanager
def db():
    c = sqlite3.connect(os.getenv("DB_PATH","supplyguard.db"), timeout=10)
    c.execute("CREATE TABLE IF NOT EXISTS incidents(id TEXT PRIMARY KEY, idem TEXT UNIQUE, hash TEXT, state TEXT)")
    try:
        with c: yield c
    finally: c.close()

def reserve(iid, idem, h):
    """Atomically claim an idempotency key. Returns None if new, else (hash, state)."""
    with db() as c:
        if c.execute("INSERT OR IGNORE INTO incidents VALUES(?,?,?,NULL)",(iid,idem,h)).rowcount: return None
        return c.execute("SELECT hash,state FROM incidents WHERE idem=?",(idem,)).fetchone()

def save(iid, state):
    with db() as c: c.execute("UPDATE incidents SET state=? WHERE id=?",(json.dumps(state,default=str),iid))

def release(iid):
    with db() as c: c.execute("DELETE FROM incidents WHERE id=?",(iid,))

def load(iid):
    with db() as c: row = c.execute("SELECT state FROM incidents WHERE id=?",(iid,)).fetchone()
    return json.loads(row[0]) if row and row[0] else None
