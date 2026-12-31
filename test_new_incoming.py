"""A received message that scrolled out of the chat isn't new mail again (Dec 22)."""
import unittest

import page_messages as pm


class NewIncoming(unittest.TestCase):
    def test_old_notice_not_new_again(self):
        inbox = [{"file": f"msg_{i}.txt"} for i in range(30)]      # the inbox's 30 newest
        seen = pm.seen_after(set(), inbox)                          # first look: nothing announced
        # many sent messages later the chat (last 40 both ways) no longer shows msg_29, but the inbox does
        self.assertEqual(pm.new_incoming(seen, inbox), [])
        arrived = [{"file": "msg_new.txt"}] + inbox[:29]
        self.assertEqual([x["file"] for x in pm.new_incoming(seen, arrived)], ["msg_new.txt"])

    def test_polls_and_flags_never_new(self):
        msgs = [{"file": "p.txt", "type": "poll"}, {"file": "h.txt", "type": "held"}]
        self.assertEqual(pm.new_incoming(set(), msgs), [])


if __name__ == "__main__":
    unittest.main()
