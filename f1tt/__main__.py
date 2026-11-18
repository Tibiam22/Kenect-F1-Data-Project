import argparse
from contextlib import ExitStack
import json
import socket
import threading
from pathlib import Path

from .engine import Engine
from .recording import Recording, Service, replay
from .web import server


def start_web(resources, service, http_port, spectator_port=None, read_only=False):
    listeners = [server(service, http_port, read_only=read_only)]
    resources.callback(listeners[0].server_close)
    if spectator_port is not None:
        listeners.append(server(service, spectator_port, host="0.0.0.0", read_only=True))
        resources.callback(listeners[-1].server_close)
    for listener in listeners:
        thread = threading.Thread(target=listener.serve_forever)
        thread.start()
        resources.callback(thread.join)
        resources.callback(listener.shutdown)
    print(f"Dashboard http://127.0.0.1:{listeners[0].server_port}", flush=True)
    if spectator_port is not None:
        print(f"Read-only LAN port {listeners[-1].server_port}", flush=True)


def main():
    parser = argparse.ArgumentParser(description="Kenect Racing telemetry")
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("live")
    live.add_argument("--udp-host", default="0.0.0.0")
    live.add_argument("--udp-port", type=int, default=20777)
    live.add_argument("--http-port", type=int, default=8080)
    live.add_argument("--spectator-port", type=int)
    live.add_argument("--database", default="data/results.sqlite")
    live.add_argument("--recording", required=True)
    play = commands.add_parser("replay")
    play.add_argument("recording")
    play.add_argument("--speed", type=float, default=0)
    play.add_argument("--http-port", type=int, help="Serve a read-only browser view")
    play.add_argument("--start-delay", type=float, default=0, help="Seconds before replay starts")
    args = parser.parse_args()

    try:
        with ExitStack() as resources:
            if args.command == "replay":
                engine = Engine()
                resources.callback(engine.close)
                service = Service(engine)
                keep_open = threading.Event()
                if args.http_port is not None:
                    start_web(resources, service, args.http_port, read_only=True)
                    keep_open.wait(args.start_delay)
                replay(args.recording, service, args.speed, advance_clock=args.http_port is not None)
                if args.http_port is None:
                    print(json.dumps(service.snapshot(), indent=2))
                else:
                    print("Replay complete. Press Ctrl+C to stop the dashboard.", flush=True)
                    keep_open.wait()
                return

            Path(args.database).parent.mkdir(parents=True, exist_ok=True)
            Path(args.recording).parent.mkdir(parents=True, exist_ok=True)
            # Fail before touching the database if a capture or UDP bind is unavailable.
            udp = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
            udp.bind((args.udp_host, args.udp_port))
            udp.settimeout(0.5)
            recording = Recording(args.recording)
            resources.callback(recording.close)
            engine = Engine(args.database)
            resources.callback(engine.close)
            service = Service(engine, recording)
            start_web(resources, service, args.http_port, args.spectator_port)
            print(f"UDP {args.udp_host}:{udp.getsockname()[1]}", flush=True)
            while True:
                try:
                    raw, source = udp.recvfrom(65535)
                except socket.timeout:
                    continue
                service.packet(raw, source)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
