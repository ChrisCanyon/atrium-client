"""Loopback session policy and turn options for simple OpenCode chats."""

import hmac
import json
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote


class SessionBroker(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), SessionHandler)
        self.token = secrets.token_urlsafe(32)
        self.sessions = {}
        self.lock = threading.RLock()
        self.thread = threading.Thread(target=self.serve_forever, daemon=True)
        self.thread.start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    def register(self, session_id, instructions, builtins):
        with self.lock:
            self.sessions[session_id] = {
                "instructions": instructions, "builtins": list(builtins),
                "turn_options": None,
            }

    def begin_turn(self, session_id, options):
        with self.lock:
            session = self.sessions.get(session_id)
            if session is None:
                raise KeyError("Unknown app session")
            if session["turn_options"] is not None:
                raise RuntimeError("A turn is already running in this session")
            session["turn_options"] = dict(options)

    def end_turn(self, session_id):
        with self.lock:
            session = self.sessions.get(session_id)
            if session is not None:
                session["turn_options"] = None

    def unregister(self, session_id):
        with self.lock:
            self.sessions.pop(session_id, None)

    def manifest(self, session_id):
        with self.lock:
            session = self.sessions.get(session_id)
            if session is None:
                raise KeyError("Unknown app session")
            return {
                "names": session["builtins"],
                "instructions": session["instructions"],
                "turn_options": session["turn_options"] or {},
            }

    def close(self):
        self.shutdown()
        self.server_close()
        self.thread.join(timeout=2)


class SessionHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, value):
        body = json.dumps(value, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def authorized(self):
        expected = "Bearer " + self.server.token
        return hmac.compare_digest(self.headers.get("Authorization", ""), expected)

    def do_GET(self):
        if not self.authorized():
            return self.reply(401, {"error": "Authentication required"})
        try:
            if self.path.startswith("/session/"):
                return self.reply(200, self.server.manifest(unquote(self.path[len("/session/"):])))
            return self.reply(404, {"error": "Unknown endpoint"})
        except KeyError as error:
            return self.reply(404, {"error": str(error)})
