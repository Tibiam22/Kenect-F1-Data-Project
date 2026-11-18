import base64
import json
import threading
import time
from .protocol import decode, PacketError


class Recording:
    def __init__(self, path):
        self.file = open(path, "x", encoding="utf-8")
        self.started = time.monotonic_ns()
        self.write({
            "kind": "metadata", "recording_version": 3,
            "packet_format": 2025, "packet_version": 1,
            "decoder": "f1-packets==2025.1.1",
        })

    def write(self, event):
        self.file.write(json.dumps({
            "timestamp_ns": time.time_ns(),
            "offset_ns": time.monotonic_ns() - self.started,
            **event,
        }) + "\n")
        self.file.flush()

    def close(self):
        self.file.close()


class Service:
    def __init__(self, engine, recording=None):
        self.engine, self.recording = engine, recording
        self.lock = threading.RLock()
        self.received = 0
        self.rejected = 0
        self.last_error = None
        if recording:
            recording.write({
                "kind": "state", "state": engine.export_state(), "received_at": engine.clock(),
            })

    def packet(self, raw, source=None, now=None):
        with self.lock:
            received_at = self.engine.clock() if now is None else now
            if self.recording:
                self.recording.write({
                    "kind": "packet", "source": source, "received_at": received_at,
                    "raw_base64": base64.b64encode(raw).decode("ascii"),
                })
            self.received += 1
            try:
                self.engine.ingest(decode(raw), received_at)
            except PacketError as error:
                self.rejected += 1
                self.last_error = str(error)

    def command(self, command, payload):
        with self.lock:
            payload = dict(payload)
            if command == "employee":
                result = self.engine.employee(
                    payload["name"], payload.get("team", ""), payload.get("id"),
                    payload.get("admin_practice", False)
                )
                payload["id"] = result
            elif command == "delete_employee":
                result = payload["employee_id"]
                self.engine.delete_employee(result)
            elif command == "select":
                self.engine.select(payload["employee_id"])
                result = payload["employee_id"]
            elif command == "start":
                payload = {"now": self.engine.clock(), "mode": "timed8", **payload}
                result = self.engine.start(
                    payload["employee_id"], payload.get("id"),
                    payload["now"], payload["mode"], payload.get("scored_limit", 3)
                )
                payload["id"] = result
            elif command == "end":
                payload = {"now": self.engine.clock(), **payload}
                self.engine.end(payload["now"])
                result = None
            elif command in ("correct", "review", "delete_attempt"):
                payload = {"now": self.engine.clock(), **payload}
                getattr(self.engine, command)(**payload)
                result = None
            else:
                raise ValueError("Unknown command")
            if self.recording:
                self.recording.write({
                    "kind": "command", "command": command, "payload": payload,
                    "received_at": self.engine.clock(),
                })
            return result

    def snapshot(self, include_log=True):
        with self.lock:
            return {
                **self.engine.snapshot(include_log),
                "receiver": {
                    "received": self.received, "rejected": self.rejected,
                    "last_error": self.last_error,
                },
            }


def replay(path, service, speed=0, advance_clock=False):
    if speed < 0:
        raise ValueError("Replay speed must be zero or positive")
    with open(path, encoding="utf-8-sig") as stream:
        header = json.loads(next(stream))
        if (
            header.get("kind") != "metadata"
            or header.get("recording_version") not in (1, 2, 3)
            or header.get("packet_format") != 2025
        ):
            raise ValueError("Unsupported recording")
        service.virtual_now = header.get("timestamp_ns", 0) / 1e9
        anchor = (service.virtual_now, time.monotonic())

        def clock():
            virtual, wall = anchor
            return virtual + (time.monotonic() - wall if advance_clock else 0)

        service.engine.clock = clock
        previous = 0
        for line in stream:
            event = json.loads(line)
            offset = event["offset_ns"]
            if offset < previous:
                raise ValueError("Recording offsets moved backwards")
            if speed:
                time.sleep((offset - previous) / 1e9 / speed)
            previous = offset
            service.virtual_now = event.get(
                "received_at", event.get("payload", {}).get("now", event["timestamp_ns"] / 1e9)
            )
            anchor = (service.virtual_now, time.monotonic())
            if event["kind"] == "state":
                service.engine.restore_state(event["state"])
            elif event["kind"] == "packet":
                service.packet(
                    base64.b64decode(event["raw_base64"], validate=True),
                    event.get("source"), service.virtual_now
                )
            elif event["kind"] == "command":
                payload = event["payload"]
                if header["recording_version"] == 1 and event["command"] == "start":
                    payload = {"mode": "three_lap", **payload}
                if header["recording_version"] in (1, 2) and event["command"] == "start":
                    payload = {"scored_limit": None, **payload}
                service.command(event["command"], payload)
            else:
                raise ValueError("Unknown recording event")
