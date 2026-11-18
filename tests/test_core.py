import json
import struct
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen, Request
from urllib.error import HTTPError
from f1tt.protocol import decode, PacketError
from f1tt.engine import Engine
from f1tt.recording import Service, Recording, replay
from f1tt.analysis import analyze, report, results_dataset
from f1tt.web import server


def header(kind, frame, session=100, player=0):
    return struct.pack(
        "<HBBBBBQfIIBB", 2025, 25, 1, 0, 1, kind,
        session, float(frame), frame, frame, player, 255
    )


def lap(number, frame, session=100, player=0):
    cars = bytearray(57 * 22)
    cars[57 * player + 33] = number
    return header(2, frame, session, player) + cars + bytes(2)


def participants(frame, team=8, session=100, player=0):
    cars = bytearray(57 * 22)
    offset = 57 * player
    cars[offset + 3] = team
    cars[offset + 5] = 4
    cars[offset + 7:offset + 19] = b"Lando Norris"
    cars[offset + 44] = 3
    cars[offset + 45:offset + 54] = bytes([255,128,0,20,20,20,255,255,255])
    return header(4, frame, session, player) + bytes([player + 1]) + cars


def history(times, frame, invalid=(), session=100, car=0, player=0):
    records = bytearray(14 * 100)
    for i, total in enumerate(times):
        if isinstance(total, (list, tuple)):
            values = total
            total = sum(values)
        else:
            values = [total // 3, total // 3, total - 2 * (total // 3)]
        parts = [part for value in values for part in (value % 60000, value // 60000)]
        struct.pack_into(
            "<IHBHBHBB", records, i * 14, total, *parts,
            0 if i + 1 in invalid else 15
        )
    return header(11, frame, session, player) + bytes([car,len(times),0,0,0,0,0]) + records + bytes(24)


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.engine = Engine(clock=lambda: self.now)
        self.addCleanup(self.engine.close)
        self.service = Service(self.engine)
        self.person = self.service.command("employee", {"name": "Alex <script>", "team": "Finance"})
        self.service.packet(lap(1, 1))
        self.service.packet(participants(2))

    def start(self):
        return self.service.command("start", {"employee_id": self.person})

    def at(self, timestamp, number, frame):
        self.now = timestamp
        self.service.packet(lap(number, frame))

    def complete(self):
        aid = self.start()
        self.at(1010, 2, 3)
        self.at(1100, 3, 4)
        self.at(1190, 4, 5)
        self.service.packet(history([60000,91000,90000], 6))
        self.service.command("end", {})
        return aid

    def test_schema_rejections(self):
        raw = lap(1, 1)
        for bad in (b"", raw[:-1], raw + b"\0", struct.pack("<H",2024) + raw[2:]):
            with self.assertRaises(PacketError):
                decode(bad)

    def test_game_lap_flag_controls_validity_despite_sector_rounding(self):
        self.start()
        self.at(1010, 2, 3)
        self.at(1100, 3, 4)
        self.at(1190, 4, 5)
        payload = bytearray(history([60000, (27908, 18417, 34371), 70000], 6))
        second = len(header(11, 6)) + 7 + 14
        struct.pack_into("<I", payload, second, 80697)
        payload[second + 13] = 1  # The game says the lap is valid.
        payload[second + 27] = 14  # Valid sector flags cannot make a lap valid.
        self.service.packet(payload)
        self.service.command("end", {})
        state = self.engine.snapshot()
        self.assertEqual(state["standings"][0]["best_ms"], 80697)
        self.assertEqual(state["standings"][0]["best_sectors"], [27908, 18417, 34371])
        self.assertFalse(state["attempts"][0]["laps"][2]["valid"])

        # A pre-upgrade recording may already contain an invalid result due
        # solely to the sector-sum rule.
        legacy = self.engine.export_state()
        legacy["laps"][1]["valid"] = 0
        restored = Engine(clock=lambda: self.now)
        self.addCleanup(restored.close)
        restored.restore_state(legacy)
        self.assertEqual(restored.snapshot()["standings"][0]["best_ms"], 80697)

    def test_admin_practice_can_score_personal_results_without_ranking(self):
        self.complete()
        admin = self.service.command("employee", {"name": "Host", "admin_practice": True})
        self.service.packet(participants(7))
        aid = self.service.command("start", {"employee_id": admin})
        self.at(1200, 5, 8)
        self.at(1270, 6, 9)
        self.service.packet(history([60000, 91000, 90000, 60000, 70000], 10))
        self.service.command("end", {})
        state = self.engine.snapshot()
        self.assertEqual([row["employee_id"] for row in state["standings"]], [self.person])
        practice = next(row for row in state["attempts"] if row["id"] == aid)
        self.assertEqual(practice["best_ms"], 70000)
        self.assertTrue(practice["admin_practice"])
        result = next(row for row in results_dataset(state)["sessions"] if row["id"] == aid)
        self.assertEqual(result["reference"]["time_ms"], 90000)

    def test_game_team_not_employee_department(self):
        self.start()
        attempt = self.engine.snapshot()["attempts"][0]
        self.assertEqual(attempt["team"], "McLaren")
        self.assertEqual(attempt["race_team_id"], 8)
        self.assertEqual(attempt["deadline"], 1480)

    def test_extra_full_laps_are_recorded_without_scoring(self):
        self.start()
        for timestamp, number, frame in (
            (1010,2,3),(1100,3,4),(1190,4,5),(1280,5,6),(1370,6,7)
        ):
            self.at(timestamp, number, frame)
        self.service.packet(history([1000,91000,90000,89000,88000], 8))
        self.assertEqual(self.engine.snapshot()["standings"][0]["best_ms"], 89000)
        self.at(1481, 6, 9)
        self.assertEqual(self.engine.snapshot()["attempts"][0]["phase"], "finish_current_lap")
        self.at(1490, 7, 10)
        self.service.packet(history([1000,91000,90000,89000,88000,87000], 11))
        self.at(1500, 8, 12)
        self.service.packet(history([1000,91000,90000,89000,88000,87000,1000], 13))
        result = self.engine.snapshot()
        self.assertEqual(result["attempts"][0]["status"], "completed")
        self.assertEqual(len(result["attempts"][0]["laps"]), 6)
        self.assertEqual(result["standings"][0]["best_ms"], 89000)

    def test_exact_zero_does_not_start_another_scored_lap(self):
        self.start()
        self.at(1010,2,3)
        self.at(1480,3,4)
        self.service.packet(history([60000,90000],5))
        a = self.engine.snapshot()["attempts"][0]
        self.assertEqual(a["status"], "completed")
        self.assertEqual([row["lap"] for row in a["laps"]], [1,2])

    def test_initial_partial_lap_cannot_win(self):
        self.start()
        self.at(1481,1,3)
        self.at(1490,2,4)
        self.service.packet(history([1000],5))
        self.assertEqual(self.engine.snapshot()["standings"], [])

    def test_invalid_pending_and_duplicate_history(self):
        self.start()
        self.at(1010,2,3)
        self.at(1100,3,4)
        self.at(1190,4,5)
        self.assertEqual(self.engine.snapshot()["standings"], [])
        raw = history([1000,90000,80000],6,invalid=(3,))
        self.service.packet(raw)
        self.service.packet(raw)
        self.assertEqual(len(self.engine.snapshot()["attempts"][0]["laps"]),3)
        self.assertEqual(self.engine.snapshot()["standings"][0]["best_ms"],90000)

    def test_missing_boundaries_at_timeout_are_not_invented(self):
        self.start()
        self.at(1010,2,3)
        self.at(1490,5,4)
        self.service.packet(history([1000,90000,1000,1000],5))
        a = self.engine.snapshot()["attempts"][0]
        self.assertEqual([row["lap"] for row in a["laps"]],[1,2])
        self.assertEqual(a["best_ms"],90000)

    def test_team_change_is_logged_without_aborting(self):
        self.start()
        self.service.packet(participants(10,team=1))
        a = self.engine.snapshot()["attempts"][0]
        self.assertEqual(a["status"],"armed")
        self.assertEqual(a["team"],"McLaren")
        self.assertEqual(a["log"][-1]["details"]["team_id"], {"before": 8, "after": 1})

    def test_session_change_aborts_and_retired_packets_are_ignored(self):
        self.start()
        self.service.packet(lap(1,1,session=200))
        self.service.packet(lap(3,20,session=100))
        self.assertEqual(self.engine.snapshot()["session"],("200",0))
        self.assertEqual(self.engine.snapshot()["attempts"][0]["status"],"aborted")

    def test_restart_retains_results_and_aborts_active_attempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp)/"results.sqlite")
            first = Engine(path,clock=lambda:1000)
            eid = first.employee("Driver")
            first.ingest(decode(lap(1,1)),1000)
            first.ingest(decode(participants(2)),1000)
            first.start(eid)
            first.close()
            second = Engine(path,clock=lambda:1100)
            try:
                self.assertEqual(second.snapshot()["attempts"][0]["status"],"aborted")
                self.assertEqual(len(second.snapshot()["employees"]),1)
            finally:
                second.close()

    def test_capture_replay_is_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"capture.jsonl"
            recording = Recording(path)
            self.service.recording = recording
            self.service.command("employee",{"id":self.person,"name":"Alex <script>"})
            self.service.packet(lap(1,3))
            self.service.packet(participants(4))
            self.start()
            self.at(1010,2,5)
            self.at(1490,3,6)
            self.service.packet(history([60000,90000],7))
            recording.close()
            other = Engine()
            try:
                replay(path,Service(other))
                self.assertEqual(other.snapshot()["standings"],self.engine.snapshot()["standings"])
            finally:
                other.close()
            with self.assertRaises(FileExistsError):
                Recording(path)

    def test_sql_metrics_and_safe_report(self):
        aid = self.complete()
        row = dict(self.engine.db.execute("SELECT * FROM v_session_metrics").fetchone())
        self.assertEqual(row["best_scored_ms"],90000)
        self.assertEqual(row["valid_full_laps"],2)
        html = report(self.engine.snapshot(),aid)
        self.assertIn("Alex &lt;script&gt;",html)
        self.assertNotIn("<script>",html)
        self.assertIn("1:30.000",html)

    def test_analysis_uses_valid_laps_and_one_reference(self):
        def row(n,ms,sectors,valid=True,practice=False):
            return dict(ordinal=n,time_ms=ms,sectors=sectors,valid=valid,practice=practice)
        a = {"laps":[
            row(1,1000,[300,300,400],practice=True),
            row(2,92000,[30000,32000,30000]),
            row(3,93000,[31000,31000,31000]),
            row(4,80000,[26000,27000,27000],valid=False),
        ]}
        result = analyze(a,{"sectors":[30000,30000,30000]})
        self.assertEqual(result["best_lap_ms"],92000)
        self.assertEqual(result["spread_ms"],1000)
        self.assertEqual(result["theoretical_best_ms"],91000)
        self.assertEqual(result["focus_sector"],2)

    def test_spectator_cannot_write(self):
        http = server(self.service,0,read_only=True)
        thread = threading.Thread(target=http.serve_forever,daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{http.server_port}"
            with urlopen(base+"/api/state") as response:
                self.assertEqual(response.status,200)
            for endpoint in ("start","end","employees","select","correct","review"):
                request = Request(base+"/api/"+endpoint,b"{}",{"Content-Type":"application/json"})
                with self.assertRaises(HTTPError) as error:
                    urlopen(request)
                self.assertEqual(error.exception.code,405)
        finally:
            http.shutdown()
            http.server_close()
            thread.join()


if __name__ == "__main__":
    unittest.main()
