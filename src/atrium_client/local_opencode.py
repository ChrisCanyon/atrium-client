"""Start and use OpenCode on the consumer's machine, with gateway models."""

import atexit
import base64
import hashlib
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

from .session_broker import SessionBroker


BUILTIN_TOOLS = frozenset({"read", "write", "edit", "glob", "grep"})


def validate_session(builtins, instructions):
    unknown = set(builtins) - BUILTIN_TOOLS
    if unknown:
        raise ValueError("Unknown simple-session tool: " + ", ".join(sorted(unknown)))
    if not isinstance(instructions, str) or len(instructions) > 16000:
        raise ValueError("Instructions must be at most 16,000 characters")


def installed_opencode_support(binary=None):
    """Report the installed version; session creation verifies the API itself."""
    try:
        executable = executable_path(binary)
    except FileNotFoundError as error:
        return {"installed": False, "version": None,
                "persistent_session_instructions": False, "reason": str(error)}
    try:
        result = subprocess.run([executable, "--version"], capture_output=True,
                                text=True, timeout=10, check=True)
    except (OSError, subprocess.SubprocessError) as error:
        return {"installed": True, "version": None,
                "persistent_session_instructions": False, "reason": str(error)}
    match = re.search(r"\b(?:v)?(\d+)\.(\d+)\.(\d+)\b",
                      result.stdout + result.stderr)
    version = match.group(0) if match else None
    supported = bool(match and tuple(map(int, match.groups())) >= (2, 0, 21))
    return {"installed": True, "version": version,
            "persistent_session_instructions": supported,
            "verification": "Session creation checks the instruction API directly"}


def available_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def default_state_dir():
    location = str(Path.cwd().resolve()).lower().encode("utf-8")
    project_id = hashlib.sha256(location).hexdigest()[:12]
    return Path.home() / ".config/atrium/opencode" / project_id


def executable_path(explicit=None):
    candidate = explicit or os.environ.get("ATRIUM_OPENCODE_BINARY")
    if not candidate:
        candidate = shutil.which("opencode") or shutil.which("opencode.exe")
    if not candidate:
        raise FileNotFoundError(
            "Install OpenCode locally or set ATRIUM_OPENCODE_BINARY to its executable")
    path = Path(candidate).expanduser().resolve()
    if not path.is_file():
        raise FileNotFoundError("OpenCode executable not found: " + str(path))
    if os.name == "nt" and path.suffix.lower() == ".cmd":
        # npm's Windows shim starts a second process. Launch the real binary
        # so closing a session stops the process that owns the listener.
        binary = path.parent.parent / "@opencode" / "cli" / "bin" / "opencode.exe"
        if binary.is_file():
            return str(binary.resolve())
    return str(path)


class OpenCodeConnection:
    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}"

    def auth_headers(self):
        """Authorization headers for a consumer's own OpenCode HTTP client."""
        credentials = base64.b64encode(("opencode:" + self.password).encode()).decode()
        return {"Authorization": "Basic " + credentials}

    def request(self, method, path, value=None, timeout=30):
        body = None if value is None else json.dumps(value, ensure_ascii=False).encode("utf-8")
        request = urllib.request.Request(
            self.url + path, data=body, method=method,
            headers={**self.auth_headers(), "Content-Type": "application/json"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=timeout) as response:
                content = response.read(8 * 1024 * 1024)
                return json.loads(content) if content else {}
        except urllib.error.HTTPError as error:
            detail = error.read(1000).decode("utf-8", errors="replace")
            raise RuntimeError("OpenCode returned HTTP " + str(error.code) + ": " + detail) from error

    def stop_process(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        self.process = None


class LocalOpenCode(OpenCodeConnection):
    def __init__(self, client, binary=None, state_dir=None):
        self.client = client
        self.binary = executable_path(binary)
        self.state_dir = Path(state_dir or os.environ.get("ATRIUM_OPENCODE_STATE_DIR")
                              or default_state_dir()).expanduser().resolve()
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.broker = SessionBroker()
        self.port = available_port()
        self.password = secrets.token_urlsafe(32)
        self.process = None
        self.aliases = set()
        self.start()
        atexit.register(self.close)

    def write_config(self):
        inventory = self.client.inventory()["aliases"]
        models = {}
        for row in inventory:
            if row.get("kind") != "chat":
                continue
            context = row.get("configured_context") or 32768
            models[row["id"]] = {
                "name": row.get("label") or row["id"],
                "limit": {"context": context, "output": min(65536, context)},
                "capabilities": {"tools": True},
            }
        if not models:
            raise RuntimeError("The gateway has no chat aliases")
        self.aliases = set(models)
        plugin_dir = self.state_dir / "session-plugin"
        plugin_dir.mkdir(exist_ok=True)
        source = Path(__file__).with_name("session_policy.mjs")
        shutil.copyfile(source, plugin_dir / "index.mjs")
        (plugin_dir / "package.json").write_text(json.dumps({
            "name": "atrium-simple-session", "type": "module", "main": "./index.mjs",
        }), encoding="utf-8")
        permissions = [{"action": "*", "resource": "*", "effect": "deny"}]
        permissions.extend(
            {"action": name, "resource": "*", "effect": "allow"}
            for name in sorted(BUILTIN_TOOLS)
        )
        config = {
            "$schema": "https://opencode.ai/config.json",
            "provider": {"atrium": {
                "npm": "@ai-sdk/openai-compatible",
                "name": "Atrium gateway",
                "options": {"baseURL": self.client.url + "/v1",
                            "apiKey": "{env:ATRIUM_GATEWAY_KEY}"},
                "models": models,
            }},
            "model": "atrium/" + next(iter(models)),
            "agents": {"external-app": {
                "mode": "primary",
                "system": "Answer the application user. Use only tools enabled for this session.",
                "permissions": permissions,
            }},
            "plugins": ["./session-plugin"],
        }
        path = self.state_dir / "opencode.json"
        path.write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
        return path

    def start(self):
        config = self.write_config()
        environment = dict(os.environ,
            OPENCODE_CONFIG=str(config),
            OPENCODE_SERVER_PASSWORD=self.password,
            ATRIUM_GATEWAY_KEY=self.client.api_key,
            ATRIUM_APP_BROKER_URL=self.broker.url,
            ATRIUM_APP_BROKER_TOKEN=self.broker.token,
            XDG_CONFIG_HOME=str(self.state_dir / "config"),
            XDG_DATA_HOME=str(self.state_dir / "data"),
            XDG_CACHE_HOME=str(self.state_dir / "cache"))
        log_path = self.state_dir / "opencode-server.log"
        with log_path.open("a", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                [self.binary, "serve", "--hostname", "127.0.0.1", "--port", str(self.port)],
                cwd=self.state_dir, env=environment, stdout=log, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("Local OpenCode exited during startup; see " + str(log_path))
            try:
                self.request("GET", "/api/session", timeout=2)
                return
            except (OSError, RuntimeError):
                time.sleep(0.2)
        self.close()
        raise RuntimeError("Local OpenCode did not become ready; see " + str(log_path))

    def ensure_instructions(self, session_id, instructions):
        """Store app guidance in OpenCode's durable, session-specific instruction entry."""
        if not instructions:
            return
        entries = ("/api/experimental/session/" + quote(session_id, safe="") +
                   "/instructions/entries")
        try:
            saved = self.request("GET", entries)["data"]
            current = next((row.get("value") for row in saved
                            if row.get("key") == "atrium-app"), None)
            if current != instructions:
                self.request("PUT", entries + "/atrium-app",
                             {"value": instructions})
                saved = self.request("GET", entries)["data"]
                current = next((row.get("value") for row in saved
                                if row.get("key") == "atrium-app"), None)
            if current != instructions:
                raise RuntimeError("OpenCode did not retain the session instructions")
        except (AttributeError, KeyError, TypeError, RuntimeError) as error:
            raise RuntimeError(
                "OpenCode cannot preserve session instructions. "
                "Install a compatible V2 release (verified with 2.0.21 or newer). "
                "Details: " + str(error)) from error

    def create_session(self, alias, instructions, builtins, workspace):
        if alias not in self.aliases:
            raise ValueError("Unknown chat alias; create a new client after changing gateway aliases")
        validate_session(builtins, instructions)
        directory = Path(workspace).expanduser().resolve()
        if not directory.is_dir():
            raise ValueError("Session workspace must be an existing directory")
        created = self.request("POST", "/api/session", {
            "agent": "external-app",
            "model": {"providerID": "atrium", "id": alias},
            "location": {"directory": str(directory)},
        })
        session_id = created["data"]["id"]
        try:
            self.ensure_instructions(session_id, instructions)
        except Exception:
            try:
                self.request("DELETE", "/api/session/" + quote(session_id, safe=""))
            except (OSError, RuntimeError):
                pass
            raise
        manifest = {"alias": alias, "instructions": instructions,
                    "builtins": list(builtins), "workspace": str(directory)}
        self.manifest_path(session_id).parent.mkdir(parents=True, exist_ok=True)
        self.manifest_path(session_id).write_text(json.dumps(manifest), encoding="utf-8")
        self.broker.register(session_id, instructions, builtins)
        return session_id

    def attach_session(self, session_id, instructions, builtins):
        validate_session(builtins, instructions)
        saved = json.loads(self.manifest_path(session_id).read_text(encoding="utf-8"))
        if instructions != saved["instructions"] or set(builtins) != set(saved["builtins"]):
            raise ValueError("Instructions and tools must match the original session manifest")
        info = self.request("GET", "/api/session/" + quote(session_id, safe=""))["data"]
        if info.get("agent") != "external-app":
            raise ValueError("This is not an Atrium app session")
        self.ensure_instructions(session_id, instructions)
        self.broker.register(session_id, instructions, builtins)
        return info["model"]["id"]

    def close_session(self, session_id):
        self.request("DELETE", "/api/session/" + quote(session_id, safe=""))
        self.broker.unregister(session_id)
        self.manifest_path(session_id).unlink(missing_ok=True)

    def manifest_path(self, session_id):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", session_id):
            raise ValueError("Invalid session ID")
        return self.state_dir / "session-manifests" / (session_id + ".json")

    def close(self):
        self.stop_process()
        if self.broker:
            self.broker.close()
            self.broker = None
