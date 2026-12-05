"""Persistent event attempts and atomic completion, separate from domain rules."""

from dataclasses import dataclass
import json
from uuid import uuid4

from .common import SQLiteService


@dataclass(frozen=True)
class EventState:
    id: str
    note_id: str
    status: str
    attempts: int
    correlation_id: str | None
    error_code: str | None


class EventStore(SQLiteService):
    def __init__(self, database, *, configuration="AGENT", **options):
        self.configuration = configuration
        super().__init__(database, **options)
        with self.transaction():
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS agent_state ("
                "event_id TEXT PRIMARY KEY REFERENCES events(id), attempts INTEGER NOT NULL, "
                "correlation_id TEXT NOT NULL, error_code TEXT)"
            )
            self._connection.execute(
                "CREATE TABLE IF NOT EXISTS agent_records ("
                "id TEXT PRIMARY KEY, timestamp TEXT NOT NULL, configuration TEXT NOT NULL, "
                "event_id TEXT NOT NULL REFERENCES events(id), correlation_id TEXT NOT NULL, "
                "operation TEXT NOT NULL, policy_decision TEXT NOT NULL, outcome TEXT NOT NULL, "
                "proposed_fields TEXT NOT NULL, entity_ids TEXT NOT NULL, error_code TEXT, processing_status TEXT NOT NULL)"
            )

    def state(self, event_id):
        row = self._connection.execute(
            "SELECT e.id,e.note_id,e.status,COALESCE(a.attempts,0) attempts,a.correlation_id,a.error_code "
            "FROM events e LEFT JOIN agent_state a ON a.event_id=e.id WHERE e.id=? AND e.kind='note.created'",
            (str(event_id),)).fetchone()
        return EventState(**dict(row)) if row else None

    def pending(self):
        return [row[0] for row in self._connection.execute(
            "SELECT id FROM events WHERE kind='note.created' AND status IN ('PENDING','RUNNING') ORDER BY created_at,id")]

    def claim(self, event_id):
        with self.transaction():
            state = self.state(event_id)
            self._connection.execute(
                "INSERT INTO agent_state VALUES (?,?,?,NULL) ON CONFLICT(event_id) DO UPDATE SET "
                "attempts=excluded.attempts,correlation_id=excluded.correlation_id,error_code=NULL",
                (state.id,state.attempts+1,str(uuid4())))
            self.finish(state.id,"RUNNING")
            self.record(self.state(event_id),"event","N/A","START",status="RUNNING")
        return self.state(event_id)

    def finish(self, event_id, status, error_code=None):
        self._connection.execute("UPDATE events SET status=? WHERE id=?",(status,str(event_id)))
        self._connection.execute("UPDATE agent_state SET error_code=? WHERE event_id=?",(error_code,str(event_id)))

    def record(self, state, operation, policy_decision, outcome, *, proposed_fields=(),
               entity_ids=(), error_code=None, status="RUNNING"):
        self._connection.execute("INSERT INTO agent_records VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (str(uuid4()),self._now().isoformat(),self.configuration,state.id,state.correlation_id,
             operation,policy_decision,outcome,json.dumps(sorted(proposed_fields)),
             json.dumps(sorted(entity_ids)),error_code,status))
