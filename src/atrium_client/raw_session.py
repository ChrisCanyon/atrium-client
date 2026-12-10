"""A raw OpenCode session owned by the consumer application."""

from urllib.parse import quote


class RawSession:
    def __init__(self, opencode, session_id, alias):
        self.opencode = opencode
        self.id = session_id
        self.alias = alias

    @property
    def path(self):
        return "/api/session/" + quote(self.id, safe="")

    def request(self, method, path, value=None, timeout=30):
        """Call any OpenCode endpoint; the consumer owns request and response shapes."""
        return self.opencode.request(method, path, value, timeout)

    def close(self):
        """Stop the OpenCode server; the saved session remains available."""
        self.opencode.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
