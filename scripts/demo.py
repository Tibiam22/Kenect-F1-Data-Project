import argparse
from pathlib import Path
from f1tt.engine import Engine
from f1tt.recording import Recording, Service
from tests.test_core import lap, participants, history


def main():
    parser = argparse.ArgumentParser(description="Generate synthetic reconstructed-project evidence")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    now = [1000.0]
    engine = Engine(str(args.output/"results.sqlite"), clock=lambda:now[0])
    recording = Recording(args.output/"synthetic.jsonl")
    service = Service(engine,recording)
    try:
        person = service.command("employee",{"name":"Synthetic Driver"})
        service.packet(lap(1,1))
        service.packet(participants(2))
        service.command("start",{"employee_id":person})
        for timestamp,number,frame in [(1010,2,3),(1100,3,4),(1190,4,5)]:
            now[0] = timestamp
            service.packet(lap(number,frame))
        service.packet(history([60000,91000,90000],6))
        service.command("end",{})
        print("Synthetic demo created; best scored lap 1:30.000.")
        print("This is not real-game acceptance evidence.")
    finally:
        recording.close()
        engine.close()


if __name__ == "__main__":
    main()
