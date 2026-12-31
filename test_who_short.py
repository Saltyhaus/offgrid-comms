"""Console bubbles (Dec 21, tablet): a short sender line; the full route stays in who_label (the tooltip)."""
import unittest

import standin


class WhoShort(unittest.TestCase):
    def test_relayed_by_a_stand_in(self):
        m = {"callsign": "AG7JC-2", "relayed_by": "AG7JC-4"}
        self.assertEqual(standin.who_short(m, "AG7JC", {"AG7JC": "AG7JC-4"}), "AG7JC-2 · via AG7JC-4")
        self.assertIn("standing in for AG7JC", standin.who_label(m, "AG7JC", {"AG7JC": "AG7JC-4"}))

    def test_answering_as_home_and_direct(self):
        self.assertEqual(standin.who_short({"callsign": "ag7jc-4"}, "AG7JC", {"AG7JC": "AG7JC-4"}),
                         "AG7JC-4 (as AG7JC)")
        self.assertEqual(standin.who_short({"callsign": "AG7JC-2", "route": "Direct"}, "AG7JC"), "AG7JC-2 · direct")


if __name__ == "__main__":
    unittest.main()
