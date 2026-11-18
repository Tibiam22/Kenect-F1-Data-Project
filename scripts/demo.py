import argparse
from pathlib import Path
import time

from f1tt.engine import Engine
from f1tt.recording import Recording, Service
from tests.test_core import lap, participants, history
from tests.test_rehearsal import packet


def main():
    parser = argparse.ArgumentParser(description="Generate a synthetic dashboard rehearsal")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--interval", type=float, default=0, help="Seconds between demo stages")
    args = parser.parse_args()
    if args.interval < 0:
        parser.error("--interval must be non-negative")
    args.output.mkdir(parents=True, exist_ok=False)
    now = [1000.0]
    engine = Engine(args.output / "results.sqlite", clock=lambda: now[0])
    recording = Recording(args.output / "synthetic.jsonl")
    service = Service(engine, recording)

    def drive(timestamp, number, frame):
        time.sleep(args.interval)
        now[0] = timestamp
        service.packet(lap(number, frame))
        telemetry = packet(6, frame)
        driver = telemetry.car_telemetry_data[0]
        driver.speed = 100 + number * 27
        driver.gear = min(number + 2, 7)
        driver.engine_rpm = 9500
        driver.throttle = 0.74
        driver.brake = 0.15
        service.packet(bytes(telemetry))

    try:
        first = service.command("employee", {"name": "Synthetic Alex"})
        second = service.command("employee", {"name": "Synthetic Blair"})
        drive(1000, 1, 1)
        service.packet(participants(1))
        aid = service.command("start", {"employee_id": first})
        drive(1010, 2, 2)
        drive(1100, 3, 3)
        drive(1190, 4, 4)
        time.sleep(args.interval)
        splits = [60000, 91000, (31000, 28000, 31000)]
        service.packet(history(splits, 4))
        service.command("end", {})
        service.command("review", {"attempt_id": aid, "operator": "Demo reviewer"})

        service.command("select", {"employee_id": second})
        service.packet(participants(5, team=1))
        aid = service.command("start", {"employee_id": second})
        drive(1200, 5, 5)
        drive(1290, 6, 6)
        drive(1380, 7, 7)
        time.sleep(args.interval)
        service.packet(history(splits + [50000, (29000, 33000, 31000), 80000], 7, invalid=(6,)))
        service.command("end", {})
        service.command("review", {"attempt_id": aid, "operator": "Demo reviewer"})
        print("Synthetic standings: Alex 1:30.000, Blair 1:33.000 (+3.000 s).")
    finally:
        recording.close()
        engine.close()


if __name__ == "__main__":
    main()
