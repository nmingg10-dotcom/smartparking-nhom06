"""
WSGI Adapter for SmartParking.vn (PythonAnywhere / Gunicorn / uWSGI compatible)
Zero external dependencies — bridges standard WSGI directly to SmartParkingHandler & static files.
"""

import io
import mimetypes
import os
import sys
from email.message import Message
from http import HTTPStatus

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

# Enable SQLite-backed Admin session persistence across WSGI workers/reloads
os.environ.setdefault("SP_PERSIST_SESSIONS", "1")

import app as sp_app
import database

# Ensure database schema & seed data are initialized once when WSGI worker loads
database.init_db()

STATIC_ROOT = os.path.abspath(sp_app.STATIC_DIR)

EXTRA_MIME_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
}


class _WSGISmartParkingBridge(sp_app.SmartParkingHandler):
    """In-memory bridge invoking SmartParkingHandler API methods without raw sockets."""

    def __init__(self, environ):
        self.environ = environ
        self.command = (environ.get("REQUEST_METHOD") or "GET").upper()
        path_info = environ.get("PATH_INFO") or "/"
        query_string = environ.get("QUERY_STRING") or ""
        self.path = f"{path_info}?{query_string}" if query_string else path_info
        self.request_version = environ.get("SERVER_PROTOCOL") or "HTTP/1.1"
        self.requestline = f"{self.command} {self.path} {self.request_version}"
        remote_addr = environ.get("REMOTE_ADDR") or "0.0.0.0"
        self.client_address = (remote_addr, 0)
        self.directory = STATIC_ROOT

        msg = Message()
        if environ.get("CONTENT_TYPE"):
            msg["Content-Type"] = environ["CONTENT_TYPE"]
        if environ.get("CONTENT_LENGTH"):
            msg["Content-Length"] = environ["CONTENT_LENGTH"]
        for k, v in environ.items():
            if k.startswith("HTTP_") and v is not None:
                header_name = k[5:].replace("_", "-").title()
                msg[header_name] = v
        # Ensure WSGI deployment is always treated as remote unless localhost without proxy headers
        if not msg.get("X-Forwarded-For") and remote_addr in ("127.0.0.1", "::1") and environ.get("SP_WSGI_FORCE_REMOTE", "1") == "1":
            msg["X-Forwarded-For"] = remote_addr
        self.headers = msg

        try:
            content_length = int(environ.get("CONTENT_LENGTH") or 0)
        except ValueError:
            content_length = 0
        wsgi_input = environ.get("wsgi.input")
        body_bytes = wsgi_input.read(content_length) if (wsgi_input and content_length > 0) else b""
        self.rfile = io.BytesIO(body_bytes)
        self.wfile = io.BytesIO()

        self._status_code = 200
        self._status_msg = "OK"
        self._resp_headers = []

    def send_response(self, code, message=None):
        if isinstance(code, HTTPStatus):
            self._status_code = int(code.value)
            self._status_msg = message or code.phrase
        else:
            self._status_code = int(code)
            try:
                self._status_msg = message or HTTPStatus(self._status_code).phrase
            except ValueError:
                self._status_msg = message or "OK"

    def send_header(self, keyword, value):
        if keyword.lower() in ("connection", "transfer-encoding"):
            return
        self._resp_headers.append((str(keyword), str(value)))

    def end_headers(self):
        path_lower = self.path.split("?")[0].lower()
        existing = {k.lower() for k, _ in self._resp_headers}
        if "cache-control" not in existing:
            if path_lower.startswith("/img/") or path_lower.endswith((".jpg", ".jpeg", ".png", ".webp", ".svg", ".ico", ".gif")):
                self._resp_headers.append(("Cache-Control", "public, max-age=86400"))
            elif path_lower.startswith(("/css/", "/js/")):
                self._resp_headers.append(("Cache-Control", "no-cache, must-revalidate"))
            else:
                self._resp_headers.append(("Cache-Control", "no-cache, no-store, must-revalidate"))
                self._resp_headers.append(("Pragma", "no-cache"))
                self._resp_headers.append(("Expires", "0"))
        if "access-control-allow-origin" not in existing:
            self._resp_headers.append(("Access-Control-Allow-Origin", "*"))

    def log_message(self, format, *args):
        pass


def _serve_static(path_info, method, start_response):
    if path_info in ("", "/"):
        rel = "index.html"
    elif path_info in ("/admin", "/admin/"):
        rel = "admin.html"
    else:
        rel = path_info.lstrip("/")
    full_path = os.path.abspath(os.path.normpath(os.path.join(STATIC_ROOT, rel)))
    try:
        if os.path.commonpath([STATIC_ROOT, full_path]) != STATIC_ROOT:
            start_response("403 Forbidden", [("Content-Type", "text/plain; charset=utf-8")])
            return [b"Forbidden"]
    except ValueError:
        start_response("403 Forbidden", [("Content-Type", "text/plain; charset=utf-8")])
        return [b"Forbidden"]

    if os.path.isdir(full_path):
        full_path = os.path.join(full_path, "index.html")

    if not os.path.isfile(full_path):
        start_response("404 Not Found", [("Content-Type", "text/plain; charset=utf-8")])
        return [b"Not Found"]

    ext = os.path.splitext(full_path)[1].lower()
    ctype = EXTRA_MIME_TYPES.get(ext) or mimetypes.guess_type(full_path)[0] or "application/octet-stream"
    with open(full_path, "rb") as f:
        data = f.read()

    headers = [
        ("Content-Type", ctype),
        ("Content-Length", str(len(data))),
        ("Access-Control-Allow-Origin", "*"),
    ]
    if ext in (".jpg", ".jpeg", ".png", ".webp", ".svg", ".ico", ".gif") or path_info.lower().startswith("/img/"):
        headers.append(("Cache-Control", "public, max-age=86400"))
    elif ext in (".css", ".js"):
        headers.append(("Cache-Control", "no-cache, must-revalidate"))
    else:
        headers.append(("Cache-Control", "no-cache, no-store, must-revalidate"))

    start_response("200 OK", headers)
    return [] if method == "HEAD" else [data]


def application(environ, start_response):
    method = (environ.get("REQUEST_METHOD") or "GET").upper()
    path_info = environ.get("PATH_INFO") or "/"

    if not path_info.startswith("/api/") and method in ("GET", "HEAD"):
        return _serve_static(path_info, method, start_response)

    bridge = _WSGISmartParkingBridge(environ)
    if method == "GET":
        bridge.do_GET()
    elif method == "POST":
        bridge.do_POST()
    elif method == "PUT":
        bridge.do_PUT()
    elif method == "OPTIONS":
        bridge.do_OPTIONS()
    else:
        bridge._send_json({"error": "Method not allowed"}, status=HTTPStatus.METHOD_NOT_ALLOWED)

    status_line = f"{bridge._status_code} {bridge._status_msg}"
    start_response(status_line, bridge._resp_headers)
    return [bridge.wfile.getvalue()]
