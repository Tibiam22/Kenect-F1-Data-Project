import asyncio
import csv
import hmac
import io
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
import uvicorn

from .analysis import report, results_dataset

STATIC = Path(__file__).with_name("static")
ASSETS = {
    "live.js": "text/javascript",
    "results.js": "text/javascript",
    "app.css": "text/css",
    "car.svg": "image/svg+xml",
}
COMMANDS = {
    "employees": ("employee", {"name", "team", "id", "admin_practice"}),
    "delete-attempt": ("delete_attempt", {"attempt_id"}),
    "delete-employee": ("delete_employee", {"employee_id"}),
    "select": ("select", {"employee_id"}),
    "start": ("start", {"employee_id"}),
    "end": ("end", set()),
    "correct": ("correct", {"attempt_id", "car", "lap", "time_ms", "sectors",
                            "valid", "operator", "reason"}),
    "review": ("review", {"attempt_id", "operator"}),
}


def spreadsheet_text(value):
    if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n")):
        return "'" + value
    return value


def standings_csv(rows):
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow([
        "Position", "Employee", "Team", "Best lap ms", "Gap ms",
        "Sector 1 ms", "Sector 2 ms", "Sector 3 ms", "Second-best ms",
        "Game lap", "Attempt ID",
    ])
    for row in rows:
        writer.writerow([
            row["position"], spreadsheet_text(row["name"]), spreadsheet_text(row["team"]),
            row["best_ms"], row["gap_ms"], *(row["best_sectors"] or [None] * 3),
            row["second_ms"], row["best_lap"], spreadsheet_text(row["id"]),
        ])
    return output.getvalue().encode("utf-8-sig")


def create_app(service, port, read_only=False, stopping=None):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    stream_lock = threading.Lock()
    cached_at = 0.0
    cached_event = ""

    def event():
        # Share serialization across viewers attached to this listener.
        nonlocal cached_at, cached_event
        with stream_lock:
            now = time.monotonic()
            if not cached_event or now - cached_at >= 0.24:
                snapshot = service.snapshot(include_log=False)
                cached_event = "data: " + json.dumps(snapshot, separators=(",", ":")) + "\n\n"
                cached_at = now
            return cached_event

    def error(status, message):
        return JSONResponse({"error": message}, status_code=status)

    def local(request):
        return request.headers.get("host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    @app.middleware("http")
    async def response_headers(request, call_next):
        if not read_only and not local(request):
            return error(403, "Use the local dashboard address")
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/")
    @app.get("/results")
    @app.get("/host")
    def page(request: Request):
        path = request.url.path
        if path == "/host" and read_only:
            return error(404, "Not found")
        name = {"/": "live.html", "/results": "results.html", "/host": "host.html"}[path]
        html = (STATIC / name).read_text(encoding="utf-8")
        if read_only:
            html = html.replace("<body", '<body data-read-only="true"', 1)
        return HTMLResponse(html)

    @app.get("/api/state")
    def state():
        return service.snapshot(include_log=not read_only)

    @app.get("/api/results")
    def results():
        return results_dataset(service.snapshot(include_log=not read_only))

    @app.get("/api/events")
    async def events():
        async def updates():
            yield "retry: 1000\n\n"
            while stopping is None or not stopping.is_set():
                yield await run_in_threadpool(event)
                await asyncio.sleep(0.25)

        return StreamingResponse(updates(), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    @app.get("/api/attempts/{attempt_id}/report")
    def attempt_report(attempt_id: str):
        if read_only:
            return error(404, "Not found")
        try:
            return HTMLResponse(report(service.snapshot(), attempt_id))
        except KeyError:
            return error(404, "Unknown attempt")

    @app.get("/api/standings.csv")
    def export():
        if read_only:
            return error(404, "Not found")
        attempts = [a for a in service.snapshot()["attempts"] if not a["admin_practice"]]
        if any(a["provisional"] for a in attempts):
            return error(409, "End the active attempt before exporting")
        if any(a["status"] == "completed" and not a["reviewed"] for a in attempts):
            return error(409, "Review all completed official attempts before exporting")
        rows = service.engine.standings(attempts, final=True)
        return Response(standings_csv(rows), media_type="text/csv",
                        headers={"Content-Disposition": 'attachment; filename="kenect-standings.csv"'})

    @app.get("/api/backup")
    def backup():
        if read_only:
            return error(404, "Not found")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "results.sqlite"
            service.engine.backup(path)
            data = path.read_bytes()
        return Response(data, media_type="application/vnd.sqlite3",
                        headers={"Content-Disposition": 'attachment; filename="kenect-backup.sqlite"'})

    @app.post("/api/{endpoint}")
    async def command(endpoint: str, request: Request):
        if read_only:
            return error(405, "Read-only spectator listener")
        host = request.headers.get("host")
        origin = request.headers.get("origin")
        if host not in {f"127.0.0.1:{port}", f"localhost:{port}"} or (
            origin and origin != f"http://{host}"
        ):
            return error(403, "Local same-origin controls only")
        if endpoint not in COMMANDS:
            return error(404, "Unknown command")
        try:
            content_type = request.headers.get("content-type", "").split(";")[0]
            body = bytearray()
            if content_type == "application/json":
                async for chunk in request.stream():
                    if len(body) + len(chunk) > 4096:
                        break
                    body.extend(chunk)
                else:
                    payload = json.loads(body)
                    if not isinstance(payload, dict):
                        raise ValueError("Expected a JSON object")
                    if endpoint == "delete-attempt":
                        expected = os.environ.get("F1TT_DELETE_PASSWORD")
                        if not expected:
                            return error(503, "Set F1TT_DELETE_PASSWORD before starting the receiver")
                        supplied = payload.get("password")
                        if not isinstance(supplied, str) or not hmac.compare_digest(
                            supplied.encode("utf-8"), expected.encode("utf-8")
                        ):
                            return error(403, "Incorrect attempt deletion password")
                    action, fields = COMMANDS[endpoint]
                    result = await run_in_threadpool(
                        service.command, action, {k: v for k, v in payload.items() if k in fields}
                    )
                    return {"id": result}
            raise ValueError("JSON body required (maximum 4096 bytes)")
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            return error(400, str(exc))

    @app.get("/{name}")
    def asset(name: str):
        if name not in ASSETS:
            return error(404, "Not found")
        return Response((STATIC / name).read_bytes(), media_type=ASSETS[name])

    return app


class Listener:
    def __init__(self, service, port, host, read_only):
        self.stopping = threading.Event()
        self.lifecycle_lock = threading.Lock()
        self.running = False
        self.socket = socket.socket()
        try:
            if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            else:
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.socket.bind((host, port))
            self.socket.listen()
        except BaseException:
            self.socket.close()
            raise
        self.server_port = self.socket.getsockname()[1]
        self.server = uvicorn.Server(uvicorn.Config(
            create_app(service, self.server_port, read_only, self.stopping), access_log=False,
            log_level="warning", timeout_graceful_shutdown=1,
        ))

    def serve_forever(self):
        with self.lifecycle_lock:
            if self.stopping.is_set():
                return
            self.running = True
        try:
            self.server.run(sockets=[self.socket])
        finally:
            with self.lifecycle_lock:
                self.socket.close()
                self.running = False

    def shutdown(self):
        self.stopping.set()
        self.server.should_exit = True

    def server_close(self):
        with self.lifecycle_lock:
            if not self.running:
                self.socket.close()


def server(service, port, host="127.0.0.1", read_only=False):
    return Listener(service, port, host, read_only)
