"""Per-user gateway connection settings for the installed client."""

import json
import os
from pathlib import Path


CONFIG_PATH = Path.home() / ".config" / "atrium" / "client.json"


def saved_settings():
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))


def gateway_url():
    value = os.environ.get("ATRIUM_URL") or saved_settings().get("url")
    return (value or "http://127.0.0.1:8021").rstrip("/")


def client_key():
    value = os.environ.get("ATRIUM_API_KEY")
    if not value and os.environ.get("ATRIUM_API_KEY_FILE"):
        value = Path(os.environ["ATRIUM_API_KEY_FILE"]).read_text(encoding="ascii").strip()
    value = value or saved_settings().get("api_key")
    if not value:
        raise ValueError("No gateway key configured. Run atrium connect or set ATRIUM_API_KEY.")
    return value


def save_connection(url, key):
    if not url.startswith(("http://", "https://")):
        raise ValueError("Gateway URL must begin with http:// or https://")
    if not key.strip():
        raise ValueError("Gateway key cannot be empty")
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = CONFIG_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps({"url": url.rstrip("/"), "api_key": key.strip()}, indent=2) + "\n",
                         encoding="utf-8")
    os.chmod(temporary, 0o600)
    temporary.replace(CONFIG_PATH)
