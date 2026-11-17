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
            "kind": "metadata", "recording_version": 2,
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
            recording.write({"kind": "state", "state": engine.export_state()})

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
                    payload["name"], payload.get("team", ""), payload.get("id")
                )
                payload["id"] = result
            elif command == "select":
                self.engine.select(payload["employee_id"])
                result = payload["employee_id"]
            elif command == "start":
                payload = {"now": self.engine.clock(), "mode": "timed8", **payload}
                result = self.engine.start(
                    payload["employee_id"], payload.get("id"),
                    payload["now"], payload["mode"]
                )
                payload["id"] = result
            elif command == "end":
                payload = {"now": self.engine.clock(), **payload}
                self.engine.end(payload["now"])
                result = None
            else:
                raise ValueError("Unknown command")
            if self.recording:
                self.recording.write({
                    "kind": "command", "command": command, "payload": payload,
                })
            return result

    def snapshot(self):
        with self.lock:
            return {
                **self.engine.snapshot(),
                "receiver": {
                    "received": self.received, "rejected": self.rejected,
                    "last_error": self.last_error,
                },
            }


def replay(path, service, speed=0):
    if speed < 0:
        raise ValueError("Replay speed must be zero or positive")
    with open(path, encoding="utf-8-sig") as stream:
        header = json.loads(next(stream))
        if (
            header.get("kind") != "metadata"
            or header.get("recording_version") not in (1, 2)
            or header.get("packet_format") != 2025
        ):
            raise ValueError("Unsupported recording")
        service.virtual_now = header.get("timestamp_ns", 0) / 1e9
        service.engine.clock = lambda: service.virtual_now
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
                "received_at", event["timestamp_ns"] / 1e9
            )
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
                service.command(event["command"], payload)
            else:
                raise ValueError("Unknown recording event")
