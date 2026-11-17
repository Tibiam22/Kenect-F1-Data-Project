import json
import sqlite3
import threading
import time
import uuid
from .live import LiveState
from .protocol import history_lap


class Engine:
    def __init__(self, database=":memory:", clock=time.time):
        self.clock = clock
        self.lock = threading.RLock()
        self.db = sqlite3.connect(database, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS employees(
          id TEXT PRIMARY KEY, name TEXT NOT NULL, team TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS attempts(
          id TEXT PRIMARY KEY, employee_id TEXT NOT NULL,
          name TEXT NOT NULL, team TEXT NOT NULL, session TEXT NOT NULL,
          car INTEGER NOT NULL, status TEXT NOT NULL, baseline INTEGER,
          started REAL NOT NULL, ended REAL, reason TEXT);
        CREATE TABLE IF NOT EXISTS laps(
          session TEXT NOT NULL, car INTEGER NOT NULL, lap INTEGER NOT NULL,
          attempt_id TEXT NOT NULL REFERENCES attempts(id), ordinal INTEGER NOT NULL,
          time_ms INTEGER, sectors TEXT, valid INTEGER NOT NULL DEFAULT 0,
          valid_flags INTEGER, PRIMARY KEY(session,car,lap));
        """)
        additions = {
            "mode": "TEXT NOT NULL DEFAULT 'three_lap'",
            "deadline": "REAL", "current_lap_started_at": "REAL",
            "race_team_id": "INTEGER", "track_id": "INTEGER",
        }
        columns = {r["name"] for r in self.db.execute("PRAGMA table_info(attempts)")}
        for name, kind in additions.items():
            if name not in columns:
                self.db.execute(f"ALTER TABLE attempts ADD COLUMN {name} {kind}")
        self.db.executescript("""
        CREATE VIEW IF NOT EXISTS v_lap_facts AS
        SELECT a.id AS attempt_id,a.employee_id,a.name,a.team,a.mode,a.status,
               a.track_id,a.session,l.car,l.lap,l.ordinal,l.time_ms,l.valid,
               json_extract(l.sectors,'$[0]') AS sector1_ms,
               json_extract(l.sectors,'$[1]') AS sector2_ms,
               json_extract(l.sectors,'$[2]') AS sector3_ms,
               CASE WHEN l.ordinal>1 AND l.valid=1 AND l.time_ms>0 AND
                 ((a.mode='timed8' AND a.status IN ('running','completed')) OR
                  (a.mode='three_lap' AND a.status='completed' AND l.ordinal IN (2,3)))
                 THEN 1 ELSE 0 END AS scored
        FROM attempts a JOIN laps l ON l.attempt_id=a.id;
        CREATE VIEW IF NOT EXISTS v_session_metrics AS
        SELECT a.id AS attempt_id,a.employee_id,a.team,a.mode,a.status,
               COUNT(l.lap) AS completed_laps,
               SUM(CASE WHEN l.ordinal>1 AND l.valid=1 THEN 1 ELSE 0 END) AS valid_full_laps,
               SUM(CASE WHEN l.ordinal>1 AND l.time_ms IS NOT NULL AND l.valid=0 THEN 1 ELSE 0 END) AS invalid_full_laps,
               SUM(CASE WHEN l.ordinal>1 AND l.time_ms IS NULL THEN 1 ELSE 0 END) AS pending_full_laps,
               MIN(CASE WHEN l.scored=1 THEN l.time_ms END) AS best_scored_ms
        FROM attempts a LEFT JOIN v_lap_facts l ON l.attempt_id=a.id GROUP BY a.id;
        """)
        self.db.execute(
            "UPDATE attempts SET status='aborted',ended=?,reason='receiver restarted' "
            "WHERE status IN ('armed','running')", (self.clock(),)
        )
        self.db.commit()
        self.context = None
        self.current_lap = None
        self.last_frame = -1
        self.event_frame = -1
        self.retired = set()
        self.history = {}
        self.history_frames = {}
        self.live = LiveState()
        self.telemetry = {}
        self.last_packet_at = None
        self.last_lap_at = None
        self.selected_employee_id = None
        self.blocked = None

    def active(self):
        return self.db.execute(
            "SELECT * FROM attempts WHERE status IN ('armed','running')"
        ).fetchone()

    def employee(self, name, team="", employee_id=None):
        name, team = name.strip(), team.strip()
        if not name or len(name) > 100 or len(team) > 100:
            raise ValueError("Name is required; names/teams must be at most 100 characters")
        with self.lock:
            eid = employee_id or str(uuid.uuid4())
            self.db.execute(
                "INSERT INTO employees VALUES(?,?,?) ON CONFLICT(id) DO UPDATE "
                "SET name=excluded.name,team=excluded.team", (eid, name, team)
            )
            self.db.commit()
            if self.selected_employee_id is None:
                self.selected_employee_id = eid
            return eid

    def select(self, employee_id):
        with self.lock:
            if self.active():
                raise ValueError("End the active attempt before changing employee")
            if not self.db.execute(
                "SELECT 1 FROM employees WHERE id=?", (employee_id,)
            ).fetchone():
                raise ValueError("Unknown employee")
            self.selected_employee_id = employee_id

    def start(self, employee_id, aid=None, now=None, mode="timed8"):
        with self.lock:
            now = self.clock() if now is None else now
            if mode not in ("timed8", "three_lap"):
                raise ValueError("Unsupported attempt rule")
            if self.active():
                raise ValueError("End the current attempt first")
            if not self.context or not self.current_lap:
                raise ValueError("Wait for current lap data")
            if self.last_lap_at is None or now - self.last_lap_at > 5:
                raise ValueError("Lap data is stale")
            if self.blocked:
                raise ValueError(self.blocked)
            person = self.db.execute(
                "SELECT * FROM employees WHERE id=?", (employee_id,)
            ).fetchone()
            if not person:
                raise ValueError("Unknown employee")
            car = self.live.car
            if mode == "timed8" and (
                not car or now - self.live.updated.get("4", 0) > 5
            ):
                raise ValueError("Wait for fresh participant/racing-team data")
            aid = aid or str(uuid.uuid4())
            team = car["team"] if mode == "timed8" else person["team"]
            self.db.execute(
                "INSERT INTO attempts(id,employee_id,name,team,session,car,status,"
                "baseline,started,ended,reason,mode,deadline,current_lap_started_at,"
                "race_team_id,track_id) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    aid, employee_id, person["name"], team, *self.context,
                    "armed", self.current_lap, now, None, None, mode,
                    now + 480 if mode == "timed8" else None, None,
                    car.get("team_id") if mode == "timed8" else None,
                    self.live.track.get("id"),
                )
            )
            self.db.commit()
            self.selected_employee_id = employee_id
            return aid

    def finish(self, attempt, reason, now=None, status="completed"):
        self.db.execute(
            "UPDATE attempts SET status=?,ended=?,reason=? WHERE id=?",
            (status, self.clock() if now is None else now, reason, attempt["id"])
        )

    def end(self, now=None):
        with self.lock:
            attempt = self.active()
            if not attempt:
                raise ValueError("No active attempt")
            now = self.clock() if now is None else now
            if attempt["mode"] == "timed8":
                reason = "ended by host"
                if now < attempt["deadline"]:
                    reason += " (early stop)"
                self.finish(attempt, reason, now)
            else:
                self.finish(attempt, "ended by host", now, "aborted")
            self.db.commit()

    def ingest(self, packet, now=None):
        with self.lock:
            now = self.clock() if now is None else now
            self.last_packet_at = now
            h = packet.header
            if h.packet_id == 2:
                self._lap(packet, now)
            elif self.context == (str(h.session_uid), h.player_car_index):
                accepted = self.live.ingest(packet, now)
                if not accepted:
                    return
                attempt = self.active()
                if attempt and attempt["mode"] == "timed8":
                    team_changed = (
                        h.packet_id == 4
                        and self.live.car.get("team_id") != attempt["race_team_id"]
                    )
                    track_changed = (
                        h.packet_id == 1 and attempt["track_id"] is not None
                        and self.live.track.get("id") != attempt["track_id"]
                    )
                    if team_changed or track_changed:
                        self.finish(
                            attempt, "racing team or track changed", now, "aborted"
                        )
                if h.packet_id == 11 and packet.car_idx == self.context[1]:
                    self._history(packet)
                elif h.packet_id == 6:
                    t = packet.car_telemetry_data[h.player_car_index]
                    self.telemetry = {
                        key: getattr(t, key) for key in (
                            "speed", "gear", "engine_rpm", "throttle", "brake", "steer"
                        )
                    }
                elif h.packet_id == 3 and bytes(packet.event_string_code) == b"FLBK":
                    if h.overall_frame_identifier >= self.last_frame:
                        attempt = self.active()
                        if attempt:
                            self.finish(attempt, "flashback", now, "aborted")
                        self.blocked = "Flashback: start a new game session"
            self.db.commit()

    def _lap(self, packet, now):
        h = packet.header
        context = (str(h.session_uid), h.player_car_index)
        if context[0] in self.retired:
            return
        if context != self.context:
            attempt = self.active()
            if attempt:
                self.finish(attempt, "session or player car changed", now, "aborted")
            if self.context and self.context[0] != context[0]:
                self.retired.add(self.context[0])
            self.context = context
            self.current_lap = None
            self.last_frame = -1
            self.live = LiveState()
            self.telemetry = {}
            self.blocked = None
        if h.overall_frame_identifier <= self.last_frame:
            return
        self.last_frame = h.overall_frame_identifier
        self.last_lap_at = now
        self.live.ingest(packet, now)
        number = packet.lap_data[h.player_car_index].current_lap_num
        if number < 1:
            return
        previous = self.current_lap
        self.current_lap = number
        attempt = self.active()
        if previous is not None and number < previous:
            if attempt:
                self.finish(attempt, "lap counter reset", now, "aborted")
            self.blocked = "Lap counter reset: start a new game session"
            return
        if previous is None or not attempt:
            return
        if number == previous:
            if (
                attempt["mode"] == "timed8" and attempt["status"] == "armed"
                and now >= attempt["deadline"]
            ):
                self.finish(attempt, "time expired before a full lap started", now)
            return

        base = attempt["baseline"]
        if attempt["mode"] == "three_lap":
            owned = range(max(base, previous), min(number, base + 3))
            for lap_number in owned:
                self._own(attempt, lap_number)
            if number >= base + 3:
                self.finish(attempt, "three-lap attempt completed", now)
            else:
                self.db.execute(
                    "UPDATE attempts SET status='running' WHERE id=?",
                    (attempt["id"],)
                )
            return

        if now < attempt["deadline"]:
            owned = range(max(base, previous), number)
        elif attempt["status"] == "armed":
            owned = [base]
        elif (
            attempt["current_lap_started_at"] is not None
            and attempt["current_lap_started_at"] < attempt["deadline"]
        ):
            owned = [previous]
        else:
            owned = []
        for lap_number in owned:
            self._own(attempt, lap_number)
        if now >= attempt["deadline"]:
            reason = "timer expired; final eligible lap finished"
            if number - previous > 1:
                reason += "; unobserved boundaries excluded"
            self.finish(attempt, reason, now)
        else:
            self.db.execute(
                "UPDATE attempts SET status='running',current_lap_started_at=? WHERE id=?",
                (now, attempt["id"])
            )

    def _own(self, attempt, number):
        self.db.execute(
            "INSERT OR IGNORE INTO laps(session,car,lap,attempt_id,ordinal) "
            "VALUES(?,?,?,?,?)",
            (
                attempt["session"], attempt["car"], number, attempt["id"],
                number - attempt["baseline"] + 1,
            )
        )
        self._apply(attempt["session"], attempt["car"], number)

    def _history(self, packet):
        context = self.context
        frame = packet.header.overall_frame_identifier
        if frame <= self.history_frames.get(context, -1):
            return
        self.history_frames[context] = frame
        for index in range(packet.num_laps):
            values = history_lap(packet.lap_history_data[index])
            if values["time_ms"] == 0:
                continue
            key = (*context, index + 1)
            self.history[key] = values
            self._apply(*key)

    def _apply(self, session, car, number):
        values = self.history.get((session, car, number))
        if values:
            self.db.execute(
                "UPDATE laps SET time_ms=?,sectors=?,valid=?,valid_flags=? "
                "WHERE session=? AND car=? AND lap=?",
                (
                    values["time_ms"], json.dumps(values["sectors"]),
                    values["valid"], values["valid_flags"], session, car, number,
                )
            )

    def snapshot(self):
        with self.lock:
            attempts = []
            for row in self.db.execute("SELECT * FROM attempts ORDER BY started,id"):
                attempt = dict(row)
                attempt["laps"] = [
                    dict(lap) for lap in self.db.execute(
                        "SELECT * FROM laps WHERE attempt_id=? ORDER BY ordinal",
                        (attempt["id"],)
                    )
                ]
                for lap in attempt["laps"]:
                    lap["sectors"] = json.loads(lap["sectors"]) if lap["sectors"] else None
                    lap["practice"] = lap["ordinal"] == 1
                eligible = [
                    lap for lap in attempt["laps"]
                    if lap["valid"] and (
                        lap["ordinal"] > 1 if attempt["mode"] == "timed8"
                        else lap["ordinal"] in (2, 3)
                    )
                ]
                rankable = (
                    attempt["status"] == "completed"
                    or attempt["mode"] == "timed8" and attempt["status"] == "running"
                )
                best = min(
                    eligible, key=lambda lap: (lap["time_ms"], lap["ordinal"])
                ) if eligible and rankable else None
                attempt["best_ms"] = best["time_ms"] if best else None
                attempt["best_sectors"] = best["sectors"] if best else None
                attempt["provisional"] = attempt["status"] in ("armed", "running")
                attempt["remaining_seconds"] = (
                    max(0, attempt["deadline"] - self.clock())
                    if attempt["deadline"] is not None else None
                )
                attempt["phase"] = attempt["status"]
                if (
                    attempt["mode"] == "timed8" and attempt["provisional"]
                    and attempt["remaining_seconds"] == 0
                ):
                    attempt["phase"] = (
                        "finish_current_lap" if attempt["status"] == "running"
                        else "expired_outlap"
                    )
                attempts.append(attempt)

            best_by_employee = {}
            for attempt in attempts:
                if attempt["best_ms"] is None:
                    continue
                old = best_by_employee.get(attempt["employee_id"])
                if old is None or attempt["best_ms"] < old["best_ms"]:
                    best_by_employee[attempt["employee_id"]] = {
                        key: attempt[key] for key in (
                            "id", "employee_id", "name", "team", "best_ms",
                            "best_sectors", "provisional",
                        )
                    }
            standings = sorted(
                best_by_employee.values(),
                key=lambda row: (row["best_ms"], row["name"], row["id"])
            )
            return {
                "employees": [
                    dict(row) for row in self.db.execute("SELECT * FROM employees ORDER BY name,id")
                ],
                "attempts": attempts, "standings": standings,
                "telemetry": dict(self.telemetry), "live": self.live.snapshot(),
                "session": self.context, "current_lap": self.current_lap,
                "selected_employee_id": self.selected_employee_id,
                "last_packet_at": self.last_packet_at, "last_lap_at": self.last_lap_at,
                "blocked": self.blocked, "server_now": self.clock(),
            }

    def export_state(self):
        with self.lock:
            return {
                name: [dict(row) for row in self.db.execute(f"SELECT * FROM {name}")]
                for name in ("employees", "attempts", "laps")
            }

    def restore_state(self, state):
        with self.lock, self.db:
            for table in ("employees", "attempts", "laps"):
                if self.db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError("Replay seed requires an empty database")
            for table in ("employees", "attempts", "laps"):
                columns = [row["name"] for row in self.db.execute(f"PRAGMA table_info({table})")]
                placeholders = ",".join("?" for _ in columns)
                for row in state.get(table, []):
                    values = [
                        row.get(column, "three_lap" if column == "mode" else None)
                        for column in columns
                    ]
                    self.db.execute(f"INSERT INTO {table} VALUES({placeholders})", values)

    def close(self):
        self.db.close()
