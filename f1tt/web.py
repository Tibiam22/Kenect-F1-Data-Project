import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote
from .analysis import report, results_dataset

STATIC = Path(__file__).with_name("static")
ASSETS = {
    "/live.js": ("live.js", "text/javascript"),
    "/results.js": ("results.js", "text/javascript"),
    "/app.css": ("app.css", "text/css"),
    "/car.svg": ("car.svg", "image/svg+xml"),
}


def server(service, port, host="127.0.0.1", read_only=False):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def respond(self, status, value, content_type="application/json"):
            data = value.encode("utf-8") if isinstance(value, str) else value
            self.send_response(status)
            self.send_header("Content-Type", content_type + "; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path in ("/", "/results"):
                name = "live.html" if self.path == "/" else "results.html"
                page = (STATIC / name).read_text(encoding="utf-8")
                if read_only:
                    page = page.replace("<body", '<body data-read-only="true"', 1)
                self.respond(200, page, "text/html")
            elif self.path in ASSETS:
                name, kind = ASSETS[self.path]
                self.respond(200, (STATIC / name).read_bytes(), kind)
            elif self.path == "/api/state":
                self.respond(200, json.dumps(service.snapshot()))
            elif self.path == "/api/results":
                self.respond(200, json.dumps(results_dataset(service.snapshot())))
            elif (
                not read_only and self.path.startswith("/api/attempts/")
                and self.path.endswith("/report")
            ):
                aid = unquote(self.path[len("/api/attempts/"):-len("/report")])
                try:
                    self.respond(200, report(service.snapshot(), aid), "text/html")
                except KeyError:
                    self.respond(404, '{"error":"Unknown attempt"}')
            else:
                self.respond(404, '{"error":"Not found"}')

        def do_POST(self):
            if read_only:
                self.respond(405, '{"error":"Read-only spectator listener"}')
                return
            allowed = {
                f"127.0.0.1:{self.server.server_port}",
                f"localhost:{self.server.server_port}",
            }
            host = self.headers.get("Host")
            origin = self.headers.get("Origin")
            if host not in allowed or origin and origin != f"http://{host}":
                self.respond(403, '{"error":"Local same-origin controls only"}')
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 4096 or self.headers.get("Content-Type") != "application/json":
                    raise ValueError("JSON body required; maximum 4096 bytes")
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError("Expected a JSON object")
                command = {
                    "/api/employees": "employee",
                    "/api/select": "select",
                    "/api/start": "start",
                    "/api/end": "end",
                }.get(self.path)
                if command == "employee":
                    body = {k: body[k] for k in ("name", "id") if k in body}
                elif command in ("start", "select"):
                    body = {"employee_id": body["employee_id"]}
                elif command == "end":
                    body = {}
                result = service.command(command, body)
                self.respond(200, json.dumps({"id": result}))
            except (ValueError, KeyError, TypeError, AttributeError) as error:
                self.respond(400, json.dumps({"error": str(error)}))
    return ThreadingHTTPServer((host, port), Handler)
