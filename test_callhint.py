import unittest

import callhint


class CallHint(unittest.TestCase):
    def test_own_call(self):
        self.assertEqual(callhint.ex({"mercury": {"mycall": "K1ABC-3"}}, 4), "K1ABC-4")
        self.assertEqual(callhint.base({"mycall": "", "peers": ["w6xx"]}), "W6XX")    # home's, before mine
        self.assertEqual(callhint.ex({"mercury": {}}, 5, "", "ve7zz-2"), "VE7ZZ-5")    # what's typed
        self.assertEqual(callhint.ex(None, "n"), "N0CALL-n")
        self.assertEqual(callhint.base({}), "N0CALL")


if __name__ == "__main__":
    unittest.main()
