import json
from contextlib import closing
import sqlite3
import threading
import time
import uuid
from .live import LiveState, finite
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
        CREATE TABLE IF NOT EXISTS attempt_log(
          id INTEGER PRIMARY KEY, attempt_id TEXT NOT NULL REFERENCES attempts(id),
          at REAL NOT NULL, kind TEXT NOT NULL, details TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS laps(
          session TEXT NOT NULL, car INTEGER NOT NULL, lap INTEGER NOT NULL,
          attempt_id TEXT NOT NULL REFERENCES attempts(id), ordinal INTEGER NOT NULL,
          time_ms INTEGER, sectors TEXT, valid INTEGER NOT NULL DEFAULT 0,
          valid_flags INTEGER, PRIMARY KEY(session,car,lap));
        """)
        employee_columns = {r["name"] for r in self.db.execute("PRAGMA table_info(employees)")}
        if "admin_practice" not in employee_columns:
            self.db.execute("ALTER TABLE employees ADD COLUMN admin_practice INTEGER NOT NULL DEFAULT 0")
        additions = {
            "admin_practice": "INTEGER NOT NULL DEFAULT 0",
            "deleted_at": "REAL",
            "mode": "TEXT NOT NULL DEFAULT 'three_lap'",
            "deadline": "REAL", "current_lap_started_at": "REAL",
            "race_team_id": "INTEGER", "track_id": "INTEGER", "scored_limit": "INTEGER",
        }
        columns = {r["name"] for r in self.db.execute("PRAGMA table_info(attempts)")}
        for name, kind in additions.items():
            if name not in columns:
                self.db.execute(f"ALTER TABLE attempts ADD COLUMN {name} {kind}")
        lap_columns = {r["name"] for r in self.db.execute("PRAGMA table_info(laps)")}
        if "history_frame" not in lap_columns:
            self.db.execute("ALTER TABLE laps ADD COLUMN history_frame INTEGER")
        if "team" not in lap_columns:
            self.db.execute("ALTER TABLE laps ADD COLUMN team TEXT")
        self.db.executescript("""
        DROP VIEW IF EXISTS v_session_metrics;
        DROP VIEW IF EXISTS v_lap_facts;
        CREATE VIEW IF NOT EXISTS v_lap_facts AS
        SELECT a.id AS attempt_id,a.employee_id,a.name,a.team,a.mode,a.status,
               a.track_id,a.admin_practice,a.session,l.car,l.lap,l.ordinal,l.time_ms,l.valid,
               json_extract(l.sectors,'$[0]') AS sector1_ms,
               json_extract(l.sectors,'$[1]') AS sector2_ms,
               json_extract(l.sectors,'$[2]') AS sector3_ms,
               CASE WHEN a.admin_practice=0 AND l.ordinal>1 AND l.valid=1 AND l.time_ms>0 AND
                 ((a.mode='timed8' AND a.status IN ('running','completed') AND
                    (a.scored_limit IS NULL OR l.ordinal<=a.scored_limit+1)) OR
                  (a.mode='three_lap' AND a.status='completed' AND l.ordinal IN (2,3)))
                 THEN 1 ELSE 0 END AS scored
        FROM attempts a JOIN laps l ON l.attempt_id=a.id WHERE a.deleted_at IS NULL;
        CREATE VIEW IF NOT EXISTS v_session_metrics AS
        SELECT a.id AS attempt_id,a.employee_id,a.team,a.mode,a.status,
               COUNT(l.lap) AS completed_laps,
               SUM(CASE WHEN l.ordinal>1 AND l.valid=1 THEN 1 ELSE 0 END) AS valid_full_laps,
               SUM(CASE WHEN l.ordinal>1 AND l.time_ms IS NOT NULL AND l.valid=0 THEN 1 ELSE 0 END) AS invalid_full_laps,
               SUM(CASE WHEN l.ordinal>1 AND l.time_ms IS NULL THEN 1 ELSE 0 END) AS pending_full_laps,
               MIN(CASE WHEN l.scored=1 THEN l.time_ms END) AS best_scored_ms
        FROM attempts a LEFT JOIN v_lap_facts l ON l.attempt_id=a.id
        WHERE a.deleted_at IS NULL GROUP BY a.id;
        """)
        self.db.execute(
            "UPDATE attempts SET status='aborted',ended=?,reason='receiver restarted' "
            "WHERE status IN ('armed','running')", (self.clock(),)
        )
        self.reconcile_game_validity()
        self.db.commit()
        self.context = None
        self.current_lap = None
        self.last_frame = -1
        self.retired = set()
        self.history = {}
        self.history_frames = {}
        self.configuration = {}
        self.segment_start = None
        self.live = LiveState()
        self.telemetry = {}
        self.last_packet_at = None
        self.last_lap_at = None
        self.selected_employee_id = None
        self.blocked = None

    def reconcile_game_validity(self):
        rows = self.db.execute(
            """SELECT * FROM laps WHERE valid_flags IS NOT NULL AND time_ms>0
               AND valid != (valid_flags & 1)"""
        ).fetchall()
        for lap in rows:
            before = self.lap_values(lap)
            after = {**before, "valid": bool(lap["valid_flags"] & 1)}
            self.write_lap(lap, after)
            self.log(lap["attempt_id"], self.clock(), "history", {
                "car": lap["car"], "lap": lap["lap"], "before": before, "after": after,
                "reason": "Reconciled with the game lap-validity flag",
            })

    def active(self):
        return self.db.execute(
            "SELECT * FROM attempts WHERE status IN ('armed','running')"
        ).fetchone()

    def employee(self, name, team="", employee_id=None, admin_practice=False):
        if type(admin_practice) is not bool:
            raise ValueError("Admin practice must be true or false")
        name, team = name.strip(), team.strip()
        if not name or len(name) > 100 or len(team) > 100:
            raise ValueError("Name is required; names/teams must be at most 100 characters")
        with self.lock:
            eid = employee_id or str(uuid.uuid4())
            self.db.execute(
                "INSERT INTO employees(id,name,team,admin_practice) VALUES(?,?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name,team=excluded.team,"
                "admin_practice=excluded.admin_practice", (eid, name, team, admin_practice)
            )
            self.db.commit()
            if self.selected_employee_id is None:
                self.selected_employee_id = eid
            return eid

    def delete_employee(self, employee_id):
        with self.lock, self.db:
            if self.active():
                raise ValueError("End the active attempt before deleting an employee")
            deleted = self.db.execute("DELETE FROM employees WHERE id=?", (employee_id,))
            if not deleted.rowcount:
                raise ValueError("Unknown employee")
            if self.selected_employee_id == employee_id:
                self.selected_employee_id = None

    def select(self, employee_id):
        with self.lock:
            if self.active():
                raise ValueError("End the active attempt before changing employee")
            if not self.db.execute(
                "SELECT 1 FROM employees WHERE id=?", (employee_id,)
            ).fetchone():
                raise ValueError("Unknown employee")
            self.selected_employee_id = employee_id

    def start(self, employee_id, aid=None, now=None, mode="timed8", scored_limit=3):
        with self.lock:
            now = self.clock() if now is None else now
            if mode not in ("timed8", "three_lap"):
                raise ValueError("Unsupported attempt rule")
            if self.active():
                raise ValueError("End the current attempt first")
            if not self.context or not self.current_lap or not self.live.lap.get("number"):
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
                "race_team_id,track_id,scored_limit,admin_practice) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    aid, employee_id, person["name"], team, *self.context,
                    "armed", self.current_lap, now, None, None, mode,
                    now + 480 if mode == "timed8" else None, None,
                    car.get("team_id") if mode == "timed8" else None,
                    self.live.track["id"] if self.live.track["id"] != -1 else None, scored_limit,
                    person["admin_practice"],
                )
            )
            self.segment_start = self.current_lap
            self.log(aid, now, "configuration", {
                "player_car_index": self.context[1], **self.configuration,
            })
            self.db.commit()
            self.selected_employee_id = employee_id
            return aid

    def finish(self, attempt, reason, now=None, status="completed"):
        self.db.execute(
            "UPDATE attempts SET status=?,ended=?,reason=? WHERE id=?",
            (status, self.clock() if now is None else now, reason, attempt["id"])
        )

    def delete_attempt(self, attempt_id, now=None):
        with self.lock, self.db:
            updated = self.db.execute(
                """UPDATE attempts SET deleted_at=? WHERE id=? AND deleted_at IS NULL
                   AND status IN ('completed','aborted')""",
                (self.clock() if now is None else now, attempt_id),
            )
            if not updated.rowcount:
                raise ValueError("Choose an ended attempt that has not been deleted")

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
            h = packet.header
            context = (str(h.session_uid), h.player_car_index)
            if h.packet_id == 11 and (
                packet.car_idx == context[1] or self.db.execute(
                    "SELECT 1 FROM laps WHERE session=? AND car=? LIMIT 1",
                    (context[0], packet.car_idx)
                ).fetchone()
            ):
                self._history(packet, (context[0], packet.car_idx), now)
            if h.packet_id == 2:
                self._lap(packet, now)
            elif self.context == context:
                if h.packet_id == 11 and packet.car_idx != context[1]:
                    self.db.commit()
                    return
                if not self.live.ingest(packet, now):
                    self.db.commit()
                    return
                self.last_packet_at = now
                attempt = self.active()
                self._configuration(packet, now, attempt)
                if h.packet_id == 1 and attempt and attempt["track_id"] is not None:
                    if self.live.track.get("id") not in (None, -1, attempt["track_id"]):
                        self.finish(attempt, "track changed", now, "aborted")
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
            same_session = self.context and self.context[0] == context[0]
            if same_session and h.overall_frame_identifier <= self.last_frame:
                return
            if attempt and not same_session:
                self.finish(attempt, "session changed", now, "aborted")
            elif attempt and attempt["mode"] == "three_lap":
                self.finish(attempt, "player car changed", now, "aborted")
            elif attempt:
                self.log(attempt["id"], now, "configuration", {
                    "player_car_index": {"before": self.context[1], "after": context[1]},
                })
                self.segment_start = None
                self.db.execute(
                    "UPDATE attempts SET current_lap_started_at=NULL WHERE id=?",
                    (attempt["id"],),
                )
            if self.context and self.context[0] != context[0]:
                self.retired.add(self.context[0])
            self.context = context
            self.current_lap = None
            self.last_frame = -1
            self.live = LiveState()
            self.telemetry = {}
            self.configuration = {}
            self.last_lap_at = None
            if not same_session:
                self.blocked = None
        if h.overall_frame_identifier <= self.last_frame:
            return
        self.last_frame = h.overall_frame_identifier
        previous_at = self.last_lap_at
        self.last_packet_at = now
        self.live.ingest(packet, now)
        lap_data = packet.lap_data[h.player_car_index]
        number = lap_data.current_lap_num
        if number < 1:
            self.last_lap_at = None
            return
        self.last_lap_at = now
        previous = self.current_lap
        self.current_lap = number
        attempt = self.active()
        if previous is not None and number < previous:
            if attempt:
                self.finish(attempt, "lap counter reset", now, "aborted")
            self.blocked = "Lap counter reset: start a new game session"
            return
        if not attempt:
            return
        if previous is None:
            self.segment_start = number
            return
        if number == previous:
            if (
                attempt["mode"] == "timed8" and attempt["current_lap_started_at"] is None
                and now >= attempt["deadline"]
            ):
                self.finish(attempt, "time expired before a full lap started", now)
            return

        base = attempt["baseline"]
        if attempt["mode"] == "three_lap":
            owned = range(max(base, previous), min(number, base + 3))
            for lap_number in owned:
                self._own(attempt, lap_number, now)
            if number >= base + 3:
                self.finish(attempt, "three-lap attempt completed", now)
            else:
                self.db.execute(
                    "UPDATE attempts SET status='running' WHERE id=?",
                    (attempt["id"],)
                )
            return

        boundary = now
        if number == previous + 1 and previous_at is not None:
            boundary = max(previous_at, now - lap_data.current_lap_time_in_ms / 1000)
        if boundary < attempt["deadline"]:
            owned = range(previous, number)
        elif previous == self.segment_start:
            owned = [previous]
        elif (
            attempt["current_lap_started_at"] is not None
            and attempt["current_lap_started_at"] < attempt["deadline"]
        ):
            owned = [previous]
        else:
            owned = []
        for lap_number in owned:
            self._own(attempt, lap_number, now)
        if boundary >= attempt["deadline"]:
            reason = "timer expired; final lap recorded"
            if previous == self.segment_start:
                reason = "time expired before a full lap started"
            if number - previous > 1:
                reason += "; unobserved boundaries excluded"
            self.finish(attempt, reason, now)
        else:
            self.db.execute(
                "UPDATE attempts SET status='running',current_lap_started_at=? WHERE id=?",
                (boundary, attempt["id"])
            )

    def _own(self, attempt, number, now):
        session, car = self.context
        if attempt["mode"] == "three_lap":
            ordinal = number - attempt["baseline"] + 1
        elif number == self.segment_start:
            ordinal = 1 if not self.db.execute(
                "SELECT 1 FROM laps WHERE attempt_id=?", (attempt["id"],)
            ).fetchone() else 0
        else:
            ordinal = self.db.execute(
                "SELECT MAX(2,COALESCE(MAX(ordinal),1)+1) FROM laps WHERE attempt_id=?",
                (attempt["id"],)
            ).fetchone()[0]
        self.db.execute(
            "INSERT OR IGNORE INTO laps(session,car,lap,attempt_id,ordinal,team) "
            "VALUES(?,?,?,?,?,?)", (session, car, number, attempt["id"], ordinal,
                                    self.live.car.get("team"))
        )
        cached = self.history.get((session, car, number))
        if cached:
            self._apply(session, car, number, *cached, now)

    def _history(self, packet, context, now):
        frame = packet.header.overall_frame_identifier
        if frame <= self.history_frames.get(context, -1):
            return
        self.history_frames[context] = frame
        for index in range(packet.num_laps):
            values = history_lap(packet.lap_history_data[index])
            if values["time_ms"] == 0:
                continue
            key = (*context, index + 1)
            self.history[key] = (values, frame)
            self._apply(*key, values, frame, now)

    def _apply(self, session, car, number, values, frame, now):
        lap = self.db.execute(
            "SELECT * FROM laps WHERE session=? AND car=? AND lap=?",
            (session, car, number)
        ).fetchone()
        if not lap or lap["history_frame"] is not None and frame <= lap["history_frame"]:
            return
        self.db.execute(
            "UPDATE laps SET history_frame=? WHERE session=? AND car=? AND lap=?",
            (frame, session, car, number),
        )
        before = self.lap_values(lap)
        if before == values:
            return
        # Corrections omit the raw game flags. Query the audit log when those
        # flags are absent so legacy rows can still reconcile game history.
        prior = None
        if before["time_ms"] is not None and before["valid_flags"] is None:
            prior = self.db.execute(
                """SELECT kind,details FROM attempt_log WHERE attempt_id=?
                   AND kind IN ('correction','history_conflict')
                   AND json_extract(details,'$.car')=? AND json_extract(details,'$.lap')=?
                   ORDER BY id DESC LIMIT 1""",
                (lap["attempt_id"], car, number),
            ).fetchone()
        if prior:
            if before["valid"] and not values["valid"]:
                retained = {**before, "valid": False}
                self.write_lap(lap, retained)
                self.log(lap["attempt_id"], now, "history_conflict",
                         {"car": car, "lap": number, "retained": retained, "received": values})
                return
            if values["valid"] and all(before[key] == values[key] for key in ("time_ms", "sectors", "valid")):
                return
            if prior["kind"] == "history_conflict" and (
                json.loads(prior["details"])["received"] == values
            ):
                return
            self.log(lap["attempt_id"], now, "history_conflict",
                     {"car": car, "lap": number, "retained": before, "received": values})
            return
        self.write_lap(lap, values)
        self.log(lap["attempt_id"], now, "history",
                 {"car": car, "lap": number, "before": before, "after": values})

    @staticmethod
    def lap_values(lap):
        return {
            "time_ms": lap["time_ms"],
            "sectors": json.loads(lap["sectors"]) if lap["sectors"] else None,
            "valid": bool(lap["valid"]), "valid_flags": lap["valid_flags"],
        }

    def write_lap(self, lap, values):
        self.db.execute(
            "UPDATE laps SET time_ms=?,sectors=?,valid=?,valid_flags=? "
            "WHERE session=? AND car=? AND lap=?",
            (values["time_ms"], json.dumps(values["sectors"]), values["valid"],
             values["valid_flags"], lap["session"], lap["car"], lap["lap"])
        )

    def log(self, aid, now, kind, details):
        self.db.execute(
            "INSERT INTO attempt_log(attempt_id,at,kind,details) VALUES(?,?,?,?)",
            (aid, now, kind, json.dumps(details))
        )

    def _configuration(self, packet, now, attempt):
        kind, player = packet.header.packet_id, packet.header.player_car_index
        observed = {}
        if kind == 4:
            observed["team_id"] = self.live.car["team_id"]
        elif kind == 5:
            setup = packet.car_setup_data[player]
            observed["setup"] = {
                name: finite(getattr(setup, name)) for name, *_ in setup._fields_
            }
        elif kind == 1:
            observed["assists"] = {
                name: getattr(packet, name) for name in (
                    "steering_assist", "braking_assist", "gearbox_assist", "pit_assist",
                    "pit_release_assist", "ers_assist", "drs_assist", "dynamic_racing_line",
                    "dynamic_racing_line_type",
                )
            }
        elif kind == 7:
            status = packet.car_status_data[player]
            observed.update(traction_control=status.traction_control,
                            anti_lock_brakes=status.anti_lock_brakes)
        changes = {
            key: {"before": self.configuration.get(key), "after": value}
            for key, value in observed.items() if self.configuration.get(key) != value
        }
        self.configuration.update(observed)
        if attempt and changes:
            self.log(attempt["id"], now, "configuration", changes)
        if attempt and kind == 1 and self.live.track["id"] >= 0 and attempt["track_id"] is None:
            self.db.execute("UPDATE attempts SET track_id=? WHERE id=?",
                            (self.live.track["id"], attempt["id"]))

    def correct(self, attempt_id, car, lap, time_ms, sectors, valid, operator, reason, now):
        if not isinstance(operator, str) or not operator.strip() or not isinstance(reason, str) or not reason.strip():
            raise ValueError("Operator and correction reason are required")
        if (type(time_ms) is not int or time_ms <= 0 or not isinstance(sectors, list)
                or len(sectors) != 3 or any(type(v) is not int or v <= 0 for v in sectors)
                or type(valid) is not bool):
            raise ValueError("Enter a lap time and three positive sector times in integer milliseconds")
        with self.lock, self.db:
            row = self.db.execute(
                """SELECT l.* FROM laps l JOIN attempts a ON a.id=l.attempt_id
                   WHERE a.id=? AND l.car=? AND l.lap=?
                   AND a.deleted_at IS NULL AND a.status IN ('completed','aborted')""",
                (attempt_id, car, lap)
            ).fetchone()
            if not row:
                raise ValueError("Choose a recorded lap in an ended attempt")
            before = self.lap_values(row)
            if valid:
                recent_game = self.db.execute(
                    """SELECT kind,details FROM attempt_log WHERE attempt_id=?
                       AND kind IN ('history','history_conflict')
                       AND json_extract(details,'$.car')=? AND json_extract(details,'$.lap')=?
                       ORDER BY id DESC LIMIT 1""", (attempt_id, car, lap),
                ).fetchone()
                flags = before["valid_flags"]
                if flags is None and recent_game:
                    key = "after" if recent_game["kind"] == "history" else "received"
                    flags = json.loads(recent_game["details"])[key]["valid_flags"]
                if flags is not None and not flags & 1:
                    raise ValueError("F1 25 marked this lap invalid")
            after = dict(time_ms=time_ms, sectors=sectors, valid=valid, valid_flags=None)
            self.write_lap(row, after)
            self.log(attempt_id, now, "correction", {
                "car": car, "lap": lap, "before": before, "after": after,
                "operator": operator.strip(), "reason": reason.strip(),
            })

    def review(self, attempt_id, operator, now):
        if not isinstance(operator, str) or not operator.strip():
            raise ValueError("Reviewer name is required")
        with self.lock, self.db:
            attempt = next((a for a in self.snapshot()["attempts"] if a["id"] == attempt_id), None)
            if not attempt or attempt["status"] != "completed":
                raise ValueError("Choose a completed attempt")
            if any(lap["eligible"] and lap["time_ms"] is None for lap in attempt["laps"]):
                raise ValueError("Resolve pending scoring laps before reviewing")
            self.log(attempt_id, now, "review", {"operator": operator.strip()})

    def backup(self, destination):
        with self.lock, closing(sqlite3.connect(destination)) as target:
            self.db.backup(target)

    def snapshot(self, include_log=True):
        with self.lock:
            now = self.clock()
            attempts = []
            completed_counts = {}
            attempt_numbers = {}
            for row in self.db.execute("SELECT * FROM attempts ORDER BY started,id"):
                attempt = dict(row)
                if attempt["status"] == "completed":
                    employee_id = attempt["employee_id"]
                    attempt_numbers[employee_id] = attempt_numbers.get(employee_id, 0) + 1
                    attempt["attempt_number"] = attempt_numbers[employee_id]
                    if attempt["deleted_at"] is None:
                        completed_counts[employee_id] = completed_counts.get(employee_id, 0) + 1
                else:
                    attempt["attempt_number"] = None
                if attempt["deleted_at"] is not None:
                    continue
                attempt["laps"] = [
                    dict(lap) for lap in self.db.execute(
                        "SELECT * FROM laps WHERE attempt_id=? ORDER BY ordinal,car,lap",
                        (attempt["id"],)
                    )
                ]
                if include_log:
                    attempt["log"] = [
                        {**entry, "details": json.loads(entry["details"])}
                        for entry in map(dict, self.db.execute(
                            "SELECT * FROM attempt_log WHERE attempt_id=? ORDER BY id",
                            (attempt["id"],)
                        ))
                    ]
                for lap in attempt["laps"]:
                    lap["sectors"] = json.loads(lap["sectors"]) if lap["sectors"] else None
                    lap["practice"] = lap["ordinal"] <= 1
                    limit = 2 if attempt["mode"] == "three_lap" else attempt["scored_limit"]
                    lap["eligible"] = not lap["practice"] and (
                        limit is None or lap["ordinal"] <= limit + 1
                    )
                    lap["scored"] = (
                        lap["eligible"] and bool(lap["valid"]) and (lap["time_ms"] or 0) > 0
                        and (attempt["status"] == "completed" or (
                            attempt["mode"] == "timed8" and attempt["status"] == "running"
                        ))
                    )
                if include_log:
                    eligible_keys = {(lap["car"], lap["lap"]) for lap in attempt["laps"]
                                     if lap["eligible"]}
                    decision = next((
                        entry for entry in reversed(attempt["log"])
                        if entry["kind"] == "review"
                        or entry["kind"] in ("history", "correction", "history_conflict") and (
                            entry["details"]["car"], entry["details"]["lap"]
                        ) in eligible_keys
                    ), None)
                    attempt["reviewed"] = bool(decision and decision["kind"] == "review")
                best = min((lap for lap in attempt["laps"] if lap["scored"]),
                           key=lambda lap: (lap["time_ms"], lap["ordinal"]), default=None)
                attempt["best_ms"] = best["time_ms"] if best else None
                attempt["best_sectors"] = best["sectors"] if best else None
                attempt["provisional"] = attempt["status"] in ("armed", "running")
                attempt["remaining_seconds"] = (
                    max(0, attempt["deadline"] - now)
                    if attempt["provisional"] and attempt["deadline"] is not None else None
                )
                attempt["phase"] = attempt["status"]
                if attempt["provisional"] and self.current_lap == self.segment_start:
                    attempt["phase"] = "practice"
                if attempt["mode"] == "timed8" and attempt["provisional"] and attempt["remaining_seconds"] == 0:
                    attempt["phase"] = (
                        "finish_current_lap" if attempt["current_lap_started_at"] is not None
                        else "expired_outlap"
                    )
                if attempt["provisional"] and attempt["scored_limit"] is not None:
                    attempt["timed_lap"] = 1 + sum(not lap["practice"] for lap in attempt["laps"])
                attempts.append(attempt)

            return {
                "employees": [
                    dict(row) for row in self.db.execute("SELECT * FROM employees ORDER BY name,id")
                ],
                "attempts": attempts, "completed_counts": completed_counts,
                "standings": self.standings(attempts),
                "telemetry": dict(self.telemetry), "live": self.live.snapshot(),
                "session": self.context, "current_lap": self.current_lap,
                "selected_employee_id": self.selected_employee_id,
                "last_packet_at": self.last_packet_at, "last_lap_at": self.last_lap_at,
                "blocked": self.blocked, "server_now": now,
            }

    @staticmethod
    def standings(attempts, final=False):
        by_employee = {}
        for attempt in attempts:
            if attempt.get("admin_practice") or final and attempt["status"] != "completed":
                continue
            for lap in attempt["laps"]:
                if lap["scored"]:
                    by_employee.setdefault(attempt["employee_id"], []).append((attempt, lap))

        rows = []
        for laps in by_employee.values():
            laps.sort(key=lambda pair: (
                pair[1]["time_ms"], pair[0]["provisional"], pair[0]["started"],
                pair[0]["id"], pair[1]["ordinal"]
            ))
            attempt, lap = laps[0]
            second = laps[1] if len(laps) > 1 else None
            rows.append({
                **{key: attempt[key] for key in ("id", "employee_id", "name", "track_id", "session")},
                "team": lap.get("team") or attempt["team"],
                "best_ms": lap["time_ms"], "best_sectors": lap["sectors"],
                "best_lap": lap["lap"], "best_car": lap["car"],
                "second_ms": second[1]["time_ms"] if second else None,
                "provisional": attempt["provisional"] or bool(second and second[0]["provisional"]),
            })
        def ranking(row):
            return row["best_ms"], row["second_ms"] if row["second_ms"] is not None else float("inf")

        rows.sort(key=lambda row: (*ranking(row), row["name"].casefold(), row["employee_id"]))
        for index, row in enumerate(rows):
            row["position"] = rows[index-1]["position"] if index and (
                ranking(row) == ranking(rows[index-1])
            ) else index + 1
            row["gap_ms"] = row["best_ms"] - rows[0]["best_ms"]
        return rows

    def export_state(self):
        with self.lock:
            return {
                name: [dict(row) for row in self.db.execute(f"SELECT * FROM {name}")]
                for name in ("employees", "attempts", "laps", "attempt_log")
            }

    def restore_state(self, state):
        with self.lock, self.db:
            for table in ("employees", "attempts", "laps", "attempt_log"):
                if self.db.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
                    raise ValueError("Replay seed requires an empty database")
            for table in ("employees", "attempts", "laps", "attempt_log"):
                columns = [row["name"] for row in self.db.execute(f"PRAGMA table_info({table})")]
                placeholders = ",".join("?" for _ in columns)
                for row in state.get(table, []):
                    values = [
                        row.get(column, {"mode": "three_lap", "admin_practice": 0}.get(column))
                        for column in columns
                    ]
                    self.db.execute(f"INSERT INTO {table} VALUES({placeholders})", values)
            self.reconcile_game_validity()

    def close(self):
        self.db.close()
