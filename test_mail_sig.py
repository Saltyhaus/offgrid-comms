import tempfile
import unittest
from pathlib import Path

import hf_mail
import keys
import mail_sig
import standin


class Signed(unittest.TestCase):
    def setUp(self):
        self.home_d, self.other_d = Path(tempfile.mkdtemp()), Path(tempfile.mkdtemp())
        self.pub = keys.public_of(keys.station_key(self.home_d))
        self.text = "type: reply\ncallsign: AG7JC\nto: AG7JC-3\n\nYour email to Drew went out."

    def test_sign_check_and_tamper(self):
        signed = mail_sig.sign_text(self.text, now=1000, d=self.home_d)
        m = hf_mail.parse_message(signed)
        self.assertEqual(mail_sig.sent_at(m), 1000)
        self.assertTrue(mail_sig.check(m, self.pub))
        m2 = dict(m, relayed_by="AG7JC-4", route="direct", file="x.txt")   # added on the way / when read
        self.assertTrue(mail_sig.check(m2, self.pub))
        self.assertFalse(mail_sig.check(dict(m, body="changed"), self.pub))
        other = keys.public_of(keys.station_key(self.other_d))
        self.assertFalse(mail_sig.check(m, other))
        self.assertIsNone(mail_sig.check(hf_mail.parse_message(self.text), self.pub))

    def test_encrypt_mark_can_change(self):
        """Dec 21: home adds or takes off 'encrypt: only' on a signed message; the signature still holds."""
        import enc_hold
        signed = mail_sig.sign_text(self.text, now=1000, d=self.home_d)
        self.assertTrue(mail_sig.check(hf_mail.parse_message(enc_hold.mark(signed)), self.pub))
        signed_marked = mail_sig.sign_text(enc_hold.mark(self.text), now=1000, d=self.home_d)
        self.assertTrue(mail_sig.check(hf_mail.parse_message(enc_hold.unmark(signed_marked)), self.pub))
        self.assertFalse(mail_sig.check(dict(hf_mail.parse_message(signed_marked), body="changed"), self.pub))

    def test_signed_before_dec21_still_checks(self):
        """A message signed by a home that still covered 'encrypt' (in flight at the upgrade)."""
        import enc_hold
        msg = hf_mail.parse_message(enc_hold.mark(self.text) .replace("\n\n", "\nsent: 1000\n\n", 1))
        sig = keys.sign_detached("mail", mail_sig.digest(msg, mail_sig._OLD_SKIP), self.home_d)
        m = dict(msg, sig=sig)
        self.assertTrue(mail_sig.check(m, self.pub))
        self.assertFalse(mail_sig.check(dict(m, encrypt="sometimes"), self.pub))

    def test_home_heard_needs_homes_signature(self):
        from datetime import datetime
        good = dict(hf_mail.parse_message(mail_sig.sign_text(self.text, now=5000, d=self.home_d)),
                    time=datetime.fromtimestamp(4000))
        forged = dict(hf_mail.parse_message(mail_sig.sign_text(self.text, now=6000, d=self.other_d)),
                      time=datetime.fromtimestamp(6000))
        plain = dict(hf_mail.parse_message(self.text), time=datetime.fromtimestamp(7000))
        self.assertEqual(standin.home_heard_at([good, forged], "AG7JC", self.pub), 5000)   # its own sent time
        self.assertEqual(standin.home_heard_at([good, plain], "AG7JC", self.pub), 7000)    # unsigned still counts
        self.assertEqual(standin.home_heard_at([good, plain], "AG7JC", self.pub, must_sign=True), 5000)
        self.assertIsNone(standin.home_heard([forged], "AG7JC", 0, pub=self.pub))


if __name__ == "__main__":
    unittest.main()
