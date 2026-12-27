"""Persistent local ledger for logical TMS actions."""
from __future__ import annotations
import hashlib, json, sqlite3
from pathlib import Path
from typing import Any, Mapping

class ActionLedger:
    def __init__(self, path: str = "data/tms_actions.sqlite3"):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True)
        with self._db() as db:
            db.execute("""CREATE TABLE IF NOT EXISTS actions(action_id TEXT PRIMARY KEY,awb TEXT NOT NULL,action TEXT NOT NULL,payload_hash TEXT NOT NULL,idempotency_key TEXT NOT NULL,status TEXT NOT NULL,response_json TEXT,created_at TEXT DEFAULT CURRENT_TIMESTAMP,updated_at TEXT DEFAULT CURRENT_TIMESTAMP)""")
    def _db(self):
        c=sqlite3.connect(self.path,timeout=15); c.row_factory=sqlite3.Row; return c
    @staticmethod
    def payload_hash(payload: Mapping[str,Any]):
        raw=json.dumps(payload,sort_keys=True,separators=(",",":"),ensure_ascii=False)
        return hashlib.sha256(raw.encode()).hexdigest()
    def begin(self, *, action_id: str, awb: str, action: str, payload: Mapping[str,Any], idempotency_key: str):
        digest=self.payload_hash(payload)
        with self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM actions WHERE action_id=?",(action_id,)).fetchone()
            if row:
                if row['payload_hash']!=digest or row['awb']!=awb or row['action']!=action: raise ValueError("action_id reused with different payload")
                return dict(row)
            db.execute("INSERT INTO actions(action_id,awb,action,payload_hash,idempotency_key,status) VALUES(?,?,?,?,?,'pending')",(action_id,awb,action,digest,idempotency_key))
            return dict(db.execute("SELECT * FROM actions WHERE action_id=?",(action_id,)).fetchone())
    def complete(self, action_id: str, response: Any):
        with self._db() as db: db.execute("UPDATE actions SET status='completed',response_json=?,updated_at=CURRENT_TIMESTAMP WHERE action_id=?",(json.dumps(response,ensure_ascii=False,default=str),action_id))
    def get(self, action_id: str):
        with self._db() as db:
            row=db.execute("SELECT * FROM actions WHERE action_id=?",(action_id,)).fetchone(); return dict(row) if row else None
