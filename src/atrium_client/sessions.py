"""Convenient chat turns on a consumer-local OpenCode host."""

import time
from urllib.parse import quote


def final_text(messages, session_id):
    """Return this turn's final text, or explain why OpenCode has none."""
    assistants = [row for row in messages if row.get("type") == "assistant"]
    reply = next((row for row in assistants if row.get("finish") == "stop"), None)
    if reply:
        answer = "".join(part.get("text", "") for part in reply.get("content", [])
                         if part.get("type") == "text" and isinstance(part.get("text"), str))
        if answer.strip():
            return answer

    parts = [part for row in assistants for part in row.get("content", [])]
    types = ", ".join(sorted({str(part.get("type")) for part in parts})) or "none"
    finishes = ", ".join(sorted({str(row.get("finish")) for row in assistants})) or "none"
    reasoning = "".join(part.get("text", "") for part in parts
                        if part.get("type") == "reasoning" and isinstance(part.get("text"), str))
    markers = []
    if "<ifm|tool_calls>" in reasoning:
        markers.append("literal tool-call markup in reasoning")
        if not any(part.get("type") == "tool" for part in parts):
            markers.append("no structured tool-call part")
    if "</ifm|think>" in reasoning:
        markers.append("literal reasoning end tag in reasoning")
    tokens = reply.get("tokens") if reply else None
    if isinstance(tokens, dict) and isinstance(tokens.get("output"), int):
        markers.append(str(tokens["output"]) + " output tokens")
    detail = "; " + "; ".join(markers) if markers else ""
    raise RuntimeError(
        "OpenCode completed session " + session_id + " without final text "
        "(assistant finish: " + finishes + "; content types: " + types + detail + "). "
        "Inspect session.messages() for the raw turn."
    )


class ManagedSession:
    def __init__(self, host, session_id, alias):
        self.host = host
        self.id = session_id
        self.alias = alias

    @property
    def path(self):
        return "/api/session/" + quote(self.id, safe="")

    def messages(self):
        return self.host.request("GET", self.path + "/message")["data"]

    def send(self, text, timeout=1800, *, effort=None, reasoning_budget_tokens=None):
        """Send one turn, optionally overriding this alias's reasoning defaults."""
        if not isinstance(text, str) or not text.strip():
            raise ValueError("Send a nonempty message")
        if effort is not None and effort not in ("low", "medium", "high", "xhigh"):
            raise ValueError("Effort must be low, medium, high, or xhigh")
        if reasoning_budget_tokens is not None and (
                type(reasoning_budget_tokens) is not int or reasoning_budget_tokens < -1):
            raise ValueError("Reasoning budget must be -1 or a nonnegative token count")
        options = {}
        if effort is not None:
            options["reasoning_effort"] = effort
        if reasoning_budget_tokens is not None:
            options["thinking_budget_tokens"] = reasoning_budget_tokens
        self.host.broker.begin_turn(self.id, options)
        try:
            before = self.messages()
            previous_ids = {row.get("id") for row in before}
            self.host.request("POST", self.path + "/prompt", {"text": text}, timeout=60)
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                messages = self.messages()
                current = [row for row in messages if row.get("id") not in previous_ids]
                idle = next((row for row in current if row.get("type") == "idle"), None)
                if idle:
                    if idle.get("outcome") != "succeeded":
                        raise RuntimeError("OpenCode session ended: " + str(idle.get("outcome")))
                    return final_text(current, self.id)
                time.sleep(0.1)
            raise TimeoutError("OpenCode session turn timed out")
        except TimeoutError:
            try:
                self.host.request("POST", self.path + "/interrupt", timeout=10)
            except (OSError, RuntimeError):
                pass
            raise
        finally:
            self.host.broker.end_turn(self.id)

    def close(self):
        self.host.close_session(self.id)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()
