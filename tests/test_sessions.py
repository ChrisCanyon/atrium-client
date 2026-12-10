import unittest

from atrium_client.sessions import ManagedSession


class Broker:
    def begin_turn(self, *_):
        pass

    def end_turn(self, *_):
        pass


class Host:
    def __init__(self, before, after):
        self.before = before
        self.after = after
        self.prompted = False
        self.broker = Broker()

    def request(self, method, path, value=None, timeout=None):
        if method == "POST":
            self.prompted = True
            return {}
        return {"data": self.after if self.prompted else self.before}


class ManagedSessionTests(unittest.TestCase):
    def test_send_reads_new_turn_instead_of_previous_answer(self):
        old = [
            {"id": "old-answer", "type": "assistant", "finish": "stop",
             "content": [{"type": "text", "text": "old answer"}]},
            {"id": "old-idle", "type": "idle", "outcome": "succeeded"},
        ]
        new = [
            {"id": "new-answer", "type": "assistant", "finish": "stop",
             "content": [{"type": "text", "text": "new answer"}]},
            {"id": "new-idle", "type": "idle", "outcome": "succeeded"},
        ]
        session = ManagedSession(Host(old, old + new), "ses_test", "dragon")
        self.assertEqual(session.send("Answer again"), "new answer")

    def test_reasoning_only_turn_raises_diagnostic_error(self):
        turn = [
            {"id": "answer", "type": "assistant", "finish": "stop", "content": [
                {"type": "reasoning", "text": "<ifm|tool_calls>read</ifm|tool_calls></ifm|think>"}]},
            {"id": "idle", "type": "idle", "outcome": "succeeded"},
        ]
        session = ManagedSession(Host([], turn), "ses_test", "dragon")
        with self.assertRaisesRegex(RuntimeError, "without final text") as raised:
            session.send("Read a file", effort="low", reasoning_budget_tokens=0)
        self.assertIn("tool-call markup in reasoning", str(raised.exception))
        self.assertIn("reasoning end tag", str(raised.exception))
        self.assertIn("session.messages()", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
