"""A local web demo: pick a blank form and a profile, get a filled PDF back.

Standard library only (http.server) plus PyMuPDF for page previews. Every fill
is formpilot.fill with zero model calls. Bound to localhost by default.
"""

from __future__ import annotations

import base64
import json
import re
import sys
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from formpilot.web import service

STATIC = Path(__file__).with_name("static")
MAX_BODY = 40 * 1024 * 1024


def parse_multipart(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, bytes]]:
    msg = BytesParser(policy=HTTP).parsebytes(
        b"Content-Type: " + content_type.encode() + b"\r\nMIME-Version: 1.0\r\n\r\n" + body
    )
    fields: dict[str, str] = {}
    files: dict[str, bytes] = {}
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        data = part.get_payload(decode=True) or b""
        if part.get_filename() is not None:
            files[name] = data
        else:
            fields[name] = data.decode("utf-8", "replace")
    return fields, files


class Handler(BaseHTTPRequestHandler):
    server_version = "FormPilotDemo/1.0"
    sessions: service.Sessions

    def log_message(self, fmt, *args):  # quiet by default
        if getattr(self.server, "verbose", False):
            super().log_message(fmt, *args)

    # -- helpers
    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, status: int = 200) -> None:
        self._send(status, json.dumps(obj).encode(), "application/json")

    def _error(self, msg: str, status: int = 400) -> None:
        self._json({"error": msg}, status)

    # -- routes
    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        if path in ("/", "/index.html"):
            self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/samples":
            self._json(service.samples())
        elif m := re.fullmatch(r"/api/render/([0-9a-f]+)/(blank|filled)/(\d+)\.png", path):
            sess = self.sessions.get(m[1])
            if sess is None:
                return self._error("unknown or expired session", 404)
            try:
                png = service.render_page(sess, m[2], int(m[3]))
            except service.UserError as e:
                return self._error(str(e), 404)
            self._send(200, png, "image/png", {"Cache-Control": "max-age=300"})
        elif m := re.fullmatch(r"/api/download/([0-9a-f]+)\.pdf", path):
            sess = self.sessions.get(m[1])
            if sess is None or not sess.filled.exists():
                return self._error("unknown or expired session", 404)
            self._send(
                200,
                sess.filled.read_bytes(),
                "application/pdf",
                {"Content-Disposition": 'attachment; filename="filled.pdf"'},
            )
        else:
            self._error("not found", 404)

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return self._error("bad Content-Length")
        if n > MAX_BODY:
            return self._error("upload too large (40 MB limit)", 413)
        body = self.rfile.read(n)
        try:
            if path == "/api/fill":
                self._json(self._fill(body))
            elif path == "/api/eval":
                self._json(service.run_evals())
            else:
                self._error("not found", 404)
        except service.UserError as e:
            self._error(str(e))
        except Exception as e:  # keep the demo up; show the reason in the UI
            self._error(f"{type(e).__name__}: {e}", 500)

    def _fill(self, body: bytes) -> dict:
        ctype = self.headers.get("Content-Type", "")
        fields: dict[str, str] = {}
        pdf: bytes | None = None
        if ctype.startswith("multipart/form-data"):
            fields, files = parse_multipart(ctype, body)
            pdf = files.get("form_pdf") or None
            if files.get("profile"):
                fields["profile"] = files["profile"].decode("utf-8", "replace")
            if files.get("mapping"):
                fields["mapping"] = files["mapping"].decode("utf-8", "replace")
        else:
            try:
                data = json.loads(body or b"{}")
            except ValueError as e:
                raise service.UserError(f"request body is not valid JSON: {e}") from e
            if data.get("form_pdf_b64"):
                pdf = base64.b64decode(data["form_pdf_b64"])
            for k in ("form_id", "profile", "mapping"):
                v = data.get(k)
                if v is not None:
                    fields[k] = v if isinstance(v, str) else json.dumps(v)
        if not fields.get("profile", "").strip():
            raise service.UserError("A provider profile (JSON) is required.")
        sess = self.sessions.new()
        return service.fill_document(
            sess,
            pdf=pdf,
            form_id=fields.get("form_id"),
            profile_text=fields["profile"],
            mapping_text=fields.get("mapping") or None,
        )


def make_server(host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    Handler.sessions = service.Sessions()
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    return httpd


def serve(host: str = "127.0.0.1", port: int = 8765) -> int:
    try:
        httpd = make_server(host, port)
    except OSError as e:
        print(f"error: cannot listen on {host}:{port}: {e.strerror or e}", file=sys.stderr)
        return 2
    print(f"FormPilot demo on http://{host}:{port}  (Ctrl-C to stop; fills make 0 model calls)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        Handler.sessions.close()
    return 0
