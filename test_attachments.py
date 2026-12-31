"""Attachments: pack/unpack, compression, safety, photos, airtime."""

import os
import tempfile
import unittest
from pathlib import Path

import attachments as at
import hf_mail


class PackUnpack(unittest.TestCase):
    def test_binary_round_trip_through_a_message(self):
        data = bytes(range(256)) * 20
        body = at.pack("notes.bin", data, caption="  test   file ")
        self.assertTrue(body.startswith("📎 notes.bin (5 KB) · test file\nOFFGRID-FILE 1"))
        msg = hf_mail.parse_message(hf_mail.build_message("AG7JC-2", body, category="attachment", to="AG7JC-4"))
        got = at.find(msg["body"])
        self.assertEqual((got["name"], got["data"], got["caption"]), ("notes.bin", data, "test file"))

    def test_text_is_gzipped_when_it_helps(self):
        gpx = ("<trkpt lat='32.7' lon='-117.1'></trkpt>\n" * 300).encode()
        body = at.pack("track.gpx", gpx)
        self.assertIn("encoding: gzip+base64", body)
        self.assertLess(at.on_air_size(body), len(gpx) / 3)
        self.assertEqual(at.find(body)["data"], gpx)

    def test_damaged_or_tampered_is_none(self):
        body = at.pack("a.bin", bytes(range(256)) * 3)
        self.assertIsNone(at.find(body.replace("\nOFFGRID-FILE END", "AAAA\nOFFGRID-FILE END")))
        lines = body.splitlines()
        lines[-2] = lines[-2][:-4] + ("AAAA" if not lines[-2].endswith("AAAA") else "BBBB")
        self.assertIsNone(at.find("\n".join(lines)))
        self.assertIsNone(at.find("no attachment here"))

    def test_zip_bomb_refused(self):
        import base64, gzip, hashlib
        big = b"\0" * (at.DECODE_MAX + 10)
        z = base64.b64encode(gzip.compress(big)).decode()
        body = f"x\n{at.MARK}\nname: b.txt\ntype: text/plain\nsize: 1\nencoding: gzip+base64\n{z}\n{at.END}"
        self.assertIsNone(at.find(body))

    def test_names_are_made_safe(self):
        self.assertEqual(at.safe_name("../../etc/passwd"), "passwd")
        self.assertEqual(at.safe_name(".bashrc"), "bashrc")
        self.assertEqual(at.safe_name("a/b\\c;rm -rf.jpg"), "b_c_rm -rf.jpg")

    def test_summary(self):
        self.assertEqual(at.summary(at.pack("p.jpg", b"x" * 2000, caption="roof")), "📎 p.jpg (2 KB) · roof")


class Safety(unittest.TestCase):
    def test_open_only_documents(self):
        self.assertTrue(at.can_open("p.jpg", "image/jpeg"))
        self.assertTrue(at.can_open("f.pdf", "application/pdf"))
        self.assertTrue(at.can_open("t.gpx", "application/gpx+xml"))
        for n, m in (("x.sh", "text/x-sh"), ("x.desktop", "application/x-desktop"), ("x.py", "text/plain"),
                     ("x.html", "text/html"), ("x.svg", "image/svg+xml"), ("x.exe", "application/x-msdownload"),
                     ("x.bin", "application/octet-stream")):
            self.assertFalse(at.can_open(n, m), n)

    def test_store_once_not_executable(self):
        root = Path(tempfile.mkdtemp())
        att = at.find(at.pack("run.sh", b"#!/bin/sh\necho hi\n"))
        p = at.store(att, "AG7JC-2", "msg_1.txt", root)
        self.assertEqual(p.parent.name, "AG7JC-2")
        self.assertFalse(os.access(p, os.X_OK))
        self.assertEqual(at.store(att, "AG7JC-2", "msg_1.txt", root), p)
        self.assertEqual(at.store(att, "../../x", "msg_1.txt", root).parent.parent, root)


class Photos(unittest.TestCase):
    def test_shrink(self):
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        src = Path(tempfile.mkdtemp()) / "big.png"
        pb = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, True, 8, 3000, 2000)
        pb.fill(0x3366AAFF)
        pb.savev(str(src), "png", [], [])
        data, w, h = at.shrink_photo(src, "small")
        self.assertEqual((w, h), (480, 320))
        self.assertTrue(data.startswith(b"\xff\xd8"))
        self.assertLess(len(data), 30 * 1024)
        self.assertEqual(at.shrink_photo(src, "medium")[1:], (800, 533))
        with self.assertRaises(ValueError):
            at.shrink_photo(__file__)


class Airtime(unittest.TestCase):
    def test_estimates(self):
        self.assertEqual(at.airtime_s(10 * 1024, 1200), 105)
        self.assertEqual(at.airtime_text(45), "about 45 s")
        self.assertEqual(at.airtime_text(600), "about 10 min")
        self.assertGreater(at.airtime_s(1000, None), at.airtime_s(1000, 2400))


if __name__ == "__main__":
    unittest.main()
