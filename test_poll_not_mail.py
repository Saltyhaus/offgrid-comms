"""A call from home (signed 'type: poll') or the held flag is never announced as new mail (Dec 21)."""
import tempfile
import types
import unittest
from pathlib import Path

import hf_mail

HOME_POLL = ("type: poll\ncallsign: AG7JC\nsent: 1797892058\n"
             "sig: pU3kTfFf9ZLUlbciV9zz7LF6VAfYEufo5NbvNY1vzGE0LqDULAv5KZ7Q2y220k/Ysd4G3poamw6gss2ndWG2eA==\n\n"
             "Check mail\n")


class PollNotMail(unittest.TestCase):
    def test_home_poll_hidden_from_chat(self):
        d = Path(tempfile.mkdtemp())
        (d / "in").mkdir()
        (d / "sent").mkdir()
        (d / "in" / "msg_20261221-142738_poll.txt").write_text(HOME_POLL)
        (d / "in" / "msg_20261221-142800.txt").write_text(hf_mail.build_message("AG7JC", "real one"))
        chat = hf_mail.conversation(str(d / "in"), str(d / "sent"), set())
        self.assertEqual([x.get("body", "").strip() for x in chat if x["direction"] == "in"], ["real one"])
        msgs = hf_mail.inbox(str(d / "in"))
        new = [x for x in msgs if (x.get("type") or "").lower() not in ("poll", "held")]
        self.assertEqual(len(new), 1)


if __name__ == "__main__":
    unittest.main()
