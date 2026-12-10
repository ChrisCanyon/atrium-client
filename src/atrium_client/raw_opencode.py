"""A consumer-owned OpenCode server connected to the Atrium gateway."""

import atexit
import hashlib
import os
import secrets
import subprocess
import time
from pathlib import Path

from .local_opencode import OpenCodeConnection, available_port, executable_path


class RawOpenCode(OpenCodeConnection):
    """Expose OpenCode's HTTP API without constraining its agents or tools."""

    def __init__(self, client, alias, workspace, config_path, binary=None):
        self.alias = alias
        self.workspace = Path(workspace)
        self.config_path = Path(config_path)
        self.port = available_port()
        self.password = secrets.token_urlsafe(32)
        self.process = None

        workspace_id = hashlib.sha256(str(self.workspace).lower().encode()).hexdigest()[:12]
        log_dir = Path.home() / ".config/atrium/opencode-raw" / workspace_id
        log_dir.mkdir(parents=True, exist_ok=True)
        self.log_path = log_dir / "server.log"
        environment = dict(os.environ, OPENCODE_CONFIG=str(self.config_path),
                           OPENCODE_SERVER_PASSWORD=self.password,
                           ATRIUM_GATEWAY_KEY=client.api_key)
        with self.log_path.open("a", encoding="utf-8") as log:
            self.process = subprocess.Popen(
                [executable_path(binary), "serve", "--hostname", "127.0.0.1",
                 "--port", str(self.port)],
                cwd=self.workspace, env=environment, stdin=subprocess.DEVNULL,
                stdout=log, stderr=log,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                self.close()
                raise RuntimeError("OpenCode exited during startup; see " + str(self.log_path))
            try:
                self.request("GET", "/api/session", timeout=2)
                atexit.register(self.close)
                return
            except (OSError, RuntimeError):
                time.sleep(0.2)
        self.close()
        raise RuntimeError("OpenCode did not become ready; see " + str(self.log_path))

    def close(self):
        """Stop this server; OpenCode keeps its saved sessions."""
        self.stop_process()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
