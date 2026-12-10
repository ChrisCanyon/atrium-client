import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from atrium_client import AtriumClient
from atrium_client.local_opencode import validate_session
from atrium_client.opencode_config import configure
from atrium_client.session_broker import SessionBroker


ALIASES = [
    {"id": "wizard", "kind": "chat", "label": "Wizard", "configured_context": 163840},
    {"id": "image-detailed", "kind": "image-generation"},
]


class SessionBrokerTests(unittest.TestCase):
    def setUp(self):
        self.broker = SessionBroker()

    def tearDown(self):
        self.broker.close()

    def request(self, path, token=None):
        request = urllib.request.Request(
            self.broker.url + path,
            headers={"Authorization": "Bearer " + (token or self.broker.token)},
        )
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request) as response:
            return json.load(response)

    def test_only_selected_file_tools_are_exposed(self):
        self.broker.register("ses_wiki", "Read lore.", ("read", "glob"))
        self.assertEqual(self.request("/session/ses_wiki")["names"], ["read", "glob"])
        with self.assertRaises(urllib.error.HTTPError):
            self.request("/session/ses_wiki", token="wrong")
        with self.assertRaises(urllib.error.HTTPError):
            self.request("/catalog")

    def test_simple_session_rejects_advanced_tools(self):
        validate_session(("read", "write", "glob"), "Startup instructions")
        with self.assertRaises(ValueError):
            validate_session(("shell",), "")

    def test_turn_options_are_scoped(self):
        self.broker.register("ses_wiki", "", ("read",))
        self.broker.register("ses_other", "", ())
        self.broker.begin_turn("ses_wiki", {
            "reasoning_effort": "medium", "thinking_budget_tokens": 2048})
        self.assertEqual(self.request("/session/ses_wiki")["turn_options"], {
            "reasoning_effort": "medium", "thinking_budget_tokens": 2048})
        self.assertEqual(self.request("/session/ses_other")["turn_options"], {})
        self.broker.end_turn("ses_wiki")
        self.assertEqual(self.request("/session/ses_wiki")["turn_options"], {})


class RawOpenCodeTests(unittest.TestCase):
    def test_provider_merge_preserves_consumer_tools_without_secrets(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "opencode.json"
            path.write_text(json.dumps({
                "plugins": ["./wiki-plugin"],
                "agents": {"wiki": {"mode": "primary"}},
            }), encoding="utf-8")
            configure(path, "http://127.0.0.1:8021", ALIASES, default_alias="wizard")
            result = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(result["plugins"], ["./wiki-plugin"])
            self.assertEqual(result["agents"]["wiki"]["mode"], "primary")
            self.assertEqual(result["model"], "atrium/wizard")
            self.assertEqual(set(result["providers"]["atrium"]["models"]), {"wizard"})
            self.assertNotIn("secret", path.read_text(encoding="utf-8"))
            self.assertEqual(result["providers"]["atrium"]["env"],
                             ["ATRIUM_GATEWAY_KEY"])

    def test_existing_legacy_config_keeps_its_schema(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "opencode.json"
            path.write_text(json.dumps({"provider": {"other": {"models": {}}}}),
                            encoding="utf-8")
            configure(path, "http://127.0.0.1:8021", ALIASES)
            result = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("other", result["provider"])
            self.assertNotIn("providers", result)
            self.assertEqual(result["provider"]["atrium"]["models"]["wizard"]["limit"]["context"], 163840)

    def test_raw_session_returns_opencode_connection(self):
        requests = []

        class FakeOpenCode:
            def __init__(self, *_):
                self.closed = False

            def request(self, method, path, value=None, timeout=30):
                requests.append((method, path, value))
                return {"data": {"id": "ses_raw"}}

            def close(self):
                self.closed = True

        with tempfile.TemporaryDirectory() as folder:
            client = AtriumClient(url="http://127.0.0.1:8021", api_key="secret")
            with patch.object(client, "inventory", return_value={"aliases": ALIASES}), \
                    patch("atrium_client.raw_opencode.RawOpenCode", FakeOpenCode):
                session = client.open_raw_session("wizard", workspace=folder)
            self.assertEqual(session.id, "ses_raw")
            self.assertEqual(session.alias, "wizard")
            self.assertIs(session.opencode.__class__, FakeOpenCode)
            self.assertEqual(requests[0][1], "/api/session")
            self.assertEqual(requests[0][2]["model"]["id"], "wizard")
            session.request("GET", session.path + "/message")
            self.assertEqual(requests[1][1], "/api/session/ses_raw/message")
            session.close()
            self.assertTrue(session.opencode.closed)


if __name__ == "__main__":
    unittest.main()
