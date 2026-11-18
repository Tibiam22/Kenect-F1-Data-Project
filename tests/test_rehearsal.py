import csv
import io
import json
import struct
from pathlib import Path
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from f1.packets import HEADER_FIELD_TO_PACKET_TYPE

from f1tt.engine import Engine
from f1tt.recording import Service
from f1tt.web import server
from tests.test_core import header, history, lap, participants


def packet(kind, frame, session=100, player=0):
    cls = HEADER_FIELD_TO_PACKET_TYPE[(2025, 1, kind)]
    prefix = header(kind, frame, session, player)
    return cls.unpack(prefix + bytes(cls.size() - len(prefix)))


class RehearsalTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.engine = Engine(clock=lambda: self.now)
        self.addCleanup(self.engine.close)
        self.service = Service(self.engine)
        self.alex = self.service.command("employee", {"name": "Alex"})
        self.blair = self.service.command("employee", {"name": "Blair"})
        self.service.packet(lap(1, 1))
        self.service.packet(participants(2))

    def start(self, employee):
        self.service.command("select", {"employee_id": employee})
        return self.service.command("start", {"employee_id": employee})

    def boundary(self, number, frame, **kwargs):
        self.now += 1
        self.service.packet(lap(number, frame, **kwargs))

    def test_employee_swaps_repeat_attempts_tie_and_exact_best_sectors(self):
        first = self.start(self.alex)
        for number in range(2, 5):
            self.boundary(number, number + 1)
        self.service.command("end", {})
        second = self.start(self.blair)
        for number in range(5, 9):
            self.boundary(number, number + 1)
        self.service.command("end", {})
        self.service.packet(participants(10))
        third = self.start(self.alex)
        for number in range(9, 12):
            self.boundary(number, number + 1)
        self.service.command("end", {})
        self.service.packet(history([
            55000, (32000, 28000, 30000), 95000, 45000,
            (28000, 31000, 31000), 93000, 85000, 40000, 92000, 96000,
        ], 20, invalid=(7,)))
        state = self.service.snapshot()
        rows = state["standings"]
        self.assertEqual([a["id"] for a in state["attempts"]], [first, second, third])
        self.assertEqual([(r["name"], r["best_ms"], r["second_ms"], r["position"]) for r in rows],
                         [("Alex", 90000, 92000, 1), ("Blair", 90000, 93000, 2)])
        self.assertEqual(rows[0]["best_sectors"], [32000, 28000, 30000])
        self.assertEqual(rows[1]["best_sectors"], [28000, 31000, 31000])
        self.assertEqual([r["gap_ms"] for r in rows], [0, 0])

    def test_setup_assists_and_player_car_change_continue(self):
        self.start(self.alex)
        setup = packet(5, 3)
        setup.car_setup_data[0].front_wing = 12
        self.service.packet(bytes(setup))
        setup.header.overall_frame_identifier = 4
        setup.car_setup_data[0].front_wing = 14
        self.service.packet(bytes(setup))
        session = packet(1, 5)
        session.track_id = 5
        session.braking_assist = 1
        self.service.packet(bytes(session))
        session.header.overall_frame_identifier = 6
        session.braking_assist = 2
        self.service.packet(bytes(session))
        self.boundary(2, 7)
        self.boundary(3, 8)
        self.boundary(1, 9, player=1)
        self.service.packet(participants(10, team=1, player=1))
        self.boundary(2, 11, player=1)
        self.boundary(3, 12, player=1)
        self.service.packet(history([70000, 94000], 13, car=0, player=1))
        self.service.packet(history([60000, 90000], 14, car=1, player=1))
        self.service.command("end", {})
        state = self.service.snapshot()
        attempt = state["attempts"][0]
        self.assertEqual(attempt["status"], "completed")
        self.assertEqual([(r["car"], r["lap"]) for r in attempt["laps"] if r["scored"]],
                         [(0, 2), (1, 2)])
        self.assertEqual(state["standings"][0]["team"], "Ferrari")
        changes = [entry["details"] for entry in attempt["log"]
                   if entry["kind"] == "configuration"]
        self.assertTrue(any(change.get("setup", {}).get("after", {}).get("front_wing") == 14
                            for change in changes))
        self.assertTrue(any(change.get("assists", {}).get("after", {}).get("braking_assist") == 2
                            for change in changes))
        self.assertIn({"player_car_index": {"before": 0, "after": 1}}, changes)

    def test_late_history_reconciles_and_manual_result_survives_duplicate(self):
        aid = self.start(self.alex)
        self.boundary(2, 3)
        self.boundary(3, 4)
        self.service.command("end", {})
        self.boundary(1, 1, session=200)
        with self.assertRaisesRegex(ValueError, "pending"):
            self.service.command("review", {"attempt_id": aid, "operator": "Host"})
        self.service.packet(history([60000, 91000], 6))
        self.service.packet(history([60000, 90000], 7))
        self.service.packet(history([60000, 80000], 5))
        self.assertEqual(self.service.snapshot()["standings"][0]["best_ms"], 90000)
        self.service.command("correct", {
            "attempt_id": aid, "car": 0, "lap": 2, "time_ms": 89000,
            "sectors": [29000, 30000, 30000], "valid": True,
            "operator": "Host", "reason": "Game replay confirms timing",
        })
        self.service.command("review", {"attempt_id": aid, "operator": "Host"})
        self.service.packet(history([60000, 90500], 8))
        self.service.packet(history([60000, 90500], 8))
        state = self.service.snapshot()
        self.assertEqual(state["standings"][0]["best_ms"], 89000)
        self.assertFalse(state["attempts"][0]["reviewed"])
        self.assertEqual(sum(e["kind"] == "history_conflict" for e in state["attempts"][0]["log"]), 1)

    def test_lap_started_before_zero_when_boundary_packet_is_delayed(self):
        self.start(self.alex)
        self.now = 1479
        self.service.packet(lap(1, 3))
        self.now = 1481
        boundary = bytearray(lap(2, 4))
        struct.pack_into("<I", boundary, len(header(2, 4)) + 4, 1500)
        self.service.packet(bytes(boundary))
        self.assertEqual(self.service.snapshot()["attempts"][0]["phase"], "finish_current_lap")
        self.now = 1569
        self.service.packet(lap(3, 5))
        self.service.packet(history([60000, 90000], 6))
        self.assertEqual(self.service.snapshot()["standings"][0]["best_ms"], 90000)
        self.assertEqual(self.service.snapshot()["attempts"][0]["status"], "completed")

    def test_durable_history_order_and_dedup_after_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.sqlite"
            first = Engine(path, clock=lambda: self.now)
            try:
                first.restore_state(self.engine.export_state())
                service = Service(first)
                service.packet(lap(1, 1))
                service.packet(participants(2))
                attempt = service.command("start", {"employee_id": self.alex})
                service.packet(lap(2, 3))
                service.packet(lap(3, 4))
                service.packet(history([50000, 92000], 20))
                service.packet(history([50000, 92000], 30))
                service.command("end", {})
            finally:
                first.close()
            second = Engine(path, clock=lambda: self.now)
            try:
                service = Service(second)
                service.packet(history([50000, 30000], 25))
                self.assertEqual(service.snapshot()["standings"][0]["best_ms"], 92000)
                service.command("correct", {
                    "attempt_id": attempt, "car": 0, "lap": 2, "time_ms": 89000,
                    "sectors": [29000, 30000, 30000], "valid": True,
                    "operator": "Host", "reason": "Verified on game results screen",
                })
                service.packet(history([50000, 92000], 31))
                service.packet(history([50000, 92000], 32))
                result = service.snapshot()["attempts"][0]
                self.assertEqual(sum(e["kind"] == "history_conflict" for e in result["log"]), 1)
            finally:
                second.close()

    def test_sse_two_clients_export_and_backup(self):
        with tempfile.TemporaryDirectory() as directory:
            listener = server(self.service, 0)
            thread = threading.Thread(target=listener.serve_forever)
            thread.start()
            self.addCleanup(thread.join)
            self.addCleanup(listener.server_close)
            self.addCleanup(listener.shutdown)
            base = f"http://127.0.0.1:{listener.server_port}"

            def next_state(stream):
                while line := stream.readline():
                    if line.startswith(b"data: "):
                        return json.loads(line[6:])
                self.fail("SSE closed early")

            with urlopen(base + "/api/events", timeout=5) as first, urlopen(
                base + "/api/events", timeout=5
            ) as second:
                self.assertEqual(first.headers.get_content_type(), "text/event-stream")
                for stream in (first, second):
                    self.assertEqual(next_state(stream)["standings"], [])
                aid = self.start(self.alex)
                self.boundary(2, 3)
                self.boundary(3, 4)
                self.service.packet(history([70000, (31000, 28000, 31000)], 5))
                self.service.command("end", {})
                for stream in (first, second):
                    for _ in range(8):
                        rows = next_state(stream)["standings"]
                        if rows:
                            break
                    self.assertEqual(rows[0]["best_sectors"], [31000, 28000, 31000])
                with self.assertRaises(HTTPError) as error:
                    urlopen(base + "/api/standings.csv", timeout=5)
                self.assertEqual(error.exception.code, 409)
                error.exception.close()
                review = Request(base + "/api/review", json.dumps({
                    "attempt_id": aid, "operator": "Host",
                }).encode(), {"Content-Type": "application/json"})
                with urlopen(review, timeout=5) as response:
                    self.assertEqual(response.status, 200)
                with urlopen(base + "/api/standings.csv", timeout=5) as response:
                    rows = list(csv.DictReader(io.StringIO(response.read().decode("utf-8-sig"))))
                self.assertEqual(rows[0]["Sector 2 ms"], "28000")
                path = Path(directory) / "backup.sqlite"
                with urlopen(base + "/api/backup", timeout=5) as response:
                    path.write_bytes(response.read())
                backup = Engine(path)
                try:
                    self.assertEqual(backup.snapshot()["standings"][0]["best_ms"], 90000)
                    self.assertTrue(backup.snapshot()["attempts"][0]["reviewed"])
                    self.assertEqual(backup.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
                finally:
                    backup.close()
