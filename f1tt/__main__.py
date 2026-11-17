import argparse
import json
import socket
import threading
from pathlib import Path
from .engine import Engine
from .recording import Recording, Service, replay
from .web import server


def main():
    parser = argparse.ArgumentParser(description="Recovered Kenect F1 telemetry")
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
    args = parser.parse_args()

    if args.command == "replay":
        engine = Engine()
        try:
            service = Service(engine)
            replay(args.recording, service, args.speed)
            print(json.dumps(service.snapshot(), indent=2))
        finally:
            engine.close()
        return

    Path(args.database).parent.mkdir(parents=True, exist_ok=True)
    Path(args.recording).parent.mkdir(parents=True, exist_ok=True)
    engine = Engine(args.database)
    recording = Recording(args.recording)
    service = Service(engine, recording)
    listeners, threads = [], []
    try:
        listeners.append(server(service, args.http_port))
        if args.spectator_port is not None:
            listeners.append(server(
                service, args.spectator_port, host="0.0.0.0", read_only=True
            ))
        for listener in listeners:
            thread = threading.Thread(target=listener.serve_forever, daemon=True)
            thread.start()
            threads.append(thread)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.bind((args.udp_host, args.udp_port))
            udp.settimeout(0.5)
            print(
                f"UDP {args.udp_host}:{args.udp_port}; "
                f"local host controls HTTP port {args.http_port}", flush=True
            )
            if args.spectator_port:
                print(f"Read-only LAN port {args.spectator_port}", flush=True)
            while True:
                try:
                    raw, source = udp.recvfrom(65535)
                except socket.timeout:
                    continue
                service.packet(raw, source)
    except KeyboardInterrupt:
        pass
    finally:
        for listener in listeners:
            listener.shutdown()
            listener.server_close()
        for thread in threads:
            thread.join()
        recording.close()
        engine.close()


if __name__ == "__main__":
    main()
