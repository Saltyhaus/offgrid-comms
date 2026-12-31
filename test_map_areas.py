import io
import json
import os
import tarfile
import tempfile
import unittest
from datetime import date
from pathlib import Path

import map_areas
import map_style
import pmtiles_file


class TileIds(unittest.TestCase):
    def test_known_ids(self):
        # from the PMTiles spec: zoom 0 is 0, zoom 1 is 1-4 along the Hilbert curve, zoom 2 starts at 5
        self.assertEqual(pmtiles_file.tile_id(0, 0, 0), 0)
        self.assertEqual([pmtiles_file.tile_id(1, x, y) for x, y in ((0, 0), (0, 1), (1, 1), (1, 0))], [1, 2, 3, 4])
        self.assertEqual(pmtiles_file.tile_id(2, 0, 0), 5)
        self.assertEqual(pmtiles_file.tile_id(3, 0, 0), 21)

    def test_unique_across_a_zoom(self):
        ids = {pmtiles_file.tile_id(4, x, y) for x in range(16) for y in range(16)}
        self.assertEqual(ids, set(range(85, 85 + 256)))

    def test_out_of_range(self):
        with self.assertRaises(ValueError):
            pmtiles_file.tile_id(1, 2, 0)


class Reader(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_roundtrip(self):
        p = self.d / "a.pmtiles"
        tiles = {(0, 0, 0): b"world", (5, 5, 12): b"tile-a", (5, 6, 12): b"tile-b", (10, 177, 409): b"x" * 500}
        pmtiles_file.write(p, tiles, bounds=(-117.6, 32.5, -116.1, 33.5), metadata={"name": "test"})
        r = pmtiles_file.Reader(p)
        for k, v in tiles.items():
            self.assertEqual(r.get(*k), v)
        self.assertIsNone(r.get(5, 7, 12))
        self.assertIsNone(r.get(11, 0, 0))                 # past its zoom
        self.assertEqual(r.header["max_zoom"], 10)
        self.assertAlmostEqual(r.bounds()[0], -117.6, places=5)
        self.assertTrue(r.covers(32.7, -117.1))
        self.assertFalse(r.covers(40, -117.1))
        self.assertEqual(r.tile_type, "mvt")
        self.assertEqual(r.metadata(), {"name": "test"})
        r.close()

    def test_not_a_map(self):
        p = self.d / "b.pmtiles"
        p.write_bytes(b"hello" * 40)
        with self.assertRaises(pmtiles_file.Bad):
            pmtiles_file.Reader(p)

    def test_directory_offsets_run_on(self):
        # offset 0 after the first entry means "right after the previous one"
        import gzip  # noqa: F401
        b = bytearray()
        for v in (2, 1, 1, 1, 1, 10, 20, 1, 0):          # 2 entries: ids 1,2; runs 1,1; lengths 10,20; offs 0, (follow)
            pmtiles_file._put_varint(v, b)
        self.assertEqual(pmtiles_file.parse_directory(bytes(b)), [(1, 0, 10, 1), (2, 10, 20, 1)])


class Areas(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())

    def test_list_import_export_remove(self):
        src = Path(tempfile.mkdtemp()) / "san-diego.pmtiles"
        pmtiles_file.write(src, {(0, 0, 0): b"w", (8, 44, 103): b"t"}, bounds=(-117.6, 32.5, -116.1, 33.5))
        dest = map_areas.import_file(src, self.d)
        map_areas.write_sidecar(dest, "San Diego County", [-117.6, 32.5, -116.1, 33.5], 8, "20261202.pmtiles")
        got = map_areas.areas(self.d)
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["name"], got[0]["max_zoom"], got[0]["type"], got[0]["bad"]),
                         ("San Diego County", 8, "mvt", None))
        self.assertEqual(len(map_areas.usable(self.d)), 1)
        usb = Path(tempfile.mkdtemp())
        map_areas.export_file(dest, usb)
        self.assertTrue((usb / "san-diego.pmtiles").exists() and (usb / "san-diego.json").exists())
        map_areas.remove(dest)
        self.assertEqual(map_areas.areas(self.d), [])

    def test_a_broken_file_is_listed_not_used(self):
        self.d.mkdir(exist_ok=True)
        (self.d / "junk.pmtiles").write_bytes(b"nope")
        got = map_areas.areas(self.d)
        self.assertTrue(got[0]["bad"])
        self.assertEqual(map_areas.usable(self.d), [])

    def test_import_refuses_non_maps(self):
        p = Path(tempfile.mkdtemp()) / "x.pmtiles"
        p.write_bytes(b"nope" * 50)
        with self.assertRaises(pmtiles_file.Bad):
            map_areas.import_file(p, self.d)


class Getting(unittest.TestCase):
    def test_latest_build_steps_back(self):
        seen = []

        def exists(url):
            seen.append(url)
            return url.endswith("20261201.pmtiles")
        url = map_areas.latest_build(exists, today=date(2026, 12, 3))
        self.assertEqual(url, "https://build.protomaps.com/20261201.pmtiles")
        self.assertEqual(len(seen), 3)
        self.assertIsNone(map_areas.latest_build(lambda u: False, today=date(2026, 12, 3)))

    def test_extract_command(self):
        cmd = map_areas.extract_cmd("/x/pmtiles", "https://b/1.pmtiles", "/o/sd.pmtiles",
                                    (-117.61, 32.53, -116.08, 33.51), 15, dry_run=True)
        self.assertEqual(cmd[:4], ["/x/pmtiles", "extract", "https://b/1.pmtiles", "/o/sd.pmtiles"])
        self.assertIn("--bbox=-117.61,32.53,-116.08,33.51", cmd)
        self.assertIn("--maxzoom=15", cmd)
        self.assertIn("--dry-run", cmd)

    def test_sizes(self):
        self.assertAlmostEqual(map_areas.parse_size("fetching 3 dirs, 12 tiles, total 412.5 MB\n"), 412.5)
        self.assertAlmostEqual(map_areas.parse_size("archive size: 1.2GB"), 1200)
        self.assertIsNone(map_areas.parse_size("nothing"))
        self.assertEqual(map_areas.size_text(412_000_000), "412 MB")
        self.assertEqual(map_areas.size_text(1_500_000_000), "1.5 GB")
        small = map_areas.estimate_mb(map_areas.PRESETS[0][2], 10)
        self.assertGreater(map_areas.estimate_mb(map_areas.PRESETS[0][2], 15), small * 20)

    def test_around(self):
        b = map_areas.around(32.7, -117.1, 50)
        self.assertLess(b[0], -117.1 - 0.4)
        self.assertAlmostEqual(b[3] - 32.7, 50 / 111, places=2)

    def test_tool_asset_and_install(self):
        rel = {"assets": [{"name": "go-pmtiles_1.28.0_Darwin_arm64.zip", "browser_download_url": "mac"},
                          {"name": "go-pmtiles_1.28.0_Linux_x86_64.tar.gz", "browser_download_url": "linux64"},
                          {"name": "go-pmtiles_1.28.0_Linux_arm64.tar.gz", "browser_download_url": "linuxarm"}]}
        self.assertEqual(map_areas.pick_asset(rel, "x86_64"), "linux64")
        self.assertEqual(map_areas.pick_asset(rel, "aarch64"), "linuxarm")
        self.assertIsNone(map_areas.pick_asset(rel, "riscv64"))
        d = Path(tempfile.mkdtemp())
        tar = d / "t.tar.gz"
        with tarfile.open(tar, "w:gz") as t:
            data = b"#!/bin/sh\necho pmtiles\n"
            info = tarfile.TarInfo("pmtiles")
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
        path = map_areas.install_tool(tar, d / "bin")
        self.assertTrue(os.access(path, os.X_OK))

    def test_slug(self):
        self.assertEqual(map_areas.slug("San Diego County"), "san-diego-county")
        self.assertEqual(map_areas.slug("../.."), "area")


class Style(unittest.TestCase):
    def test_style_is_valid_json_with_a_source(self):
        s = json.loads(map_style.style_json(14))
        self.assertEqual(s["version"], 8)
        self.assertEqual(s["sources"]["protomaps"]["maxzoom"], 14)
        self.assertTrue(s["sources"]["protomaps"]["tiles"])       # libshumate wants one, though it's never fetched
        self.assertIn("roads-highway", [layer["id"] for layer in s["layers"]])


if __name__ == "__main__":
    unittest.main()


class MoreAreas(unittest.TestCase):
    def test_typed_box(self):
        self.assertEqual(map_areas.parse_box("-117.3, 32.5, -116.8, 33.0"), (-117.3, 32.5, -116.8, 33.0))
        self.assertEqual(map_areas.parse_box("-116.8 33.0 -117.3 32.5"), (-117.3, 32.5, -116.8, 33.0))  # any corners
        self.assertEqual(map_areas.parse_box("32.5, -117.3, 33.0, -116.8"), (-117.3, 32.5, -116.8, 33.0))  # lat first
        for bad in ("1, 2, 3", "-117, 32, -60, 40", "", "x"):
            with self.assertRaises(ValueError):
                map_areas.parse_box(bad)

    def test_search_results(self):
        found = map_areas.parse_search([
            {"display_name": "Baja California, México", "boundingbox": ["28.0", "32.72", "-117.13", "-112.6"]},
            {"display_name": "Ensenada, Municipio de Ensenada, Baja California, México",
             "boundingbox": ["31.86", "31.87", "-116.61", "-116.60"]},
            {"display_name": "broken"}])
        self.assertEqual(found[0], ("Baja California, México", (-117.13, 28.0, -112.6, 32.72)))
        name, box = found[1]
        self.assertGreater(box[2] - box[0], 0.15)          # a town's point gets 10 km round it
        self.assertEqual(len(found), 2)
        self.assertEqual(map_areas.short_name(name), "Ensenada, Baja California")
        self.assertEqual(map_areas.search_params(" Ensenada ")["q"], "Ensenada")

    def test_presets_are_boxes(self):
        for _k, name, b in map_areas.PRESETS:
            self.assertTrue(b[0] < b[2] and b[1] < b[3], name)
        self.assertIn("baja-california", [k for k, _n, _b in map_areas.PRESETS])

    def test_detail_name_and_space(self):
        self.assertEqual(map_areas.detail_name(15), "streets z15")
        self.assertEqual(map_areas.detail_name(13), "roads z13")
        self.assertIsNotNone(map_areas.free_mb(tempfile.mkdtemp() + "/not/yet"))


class AprsSay(unittest.TestCase):
    def test_only_with_a_position_and_only_when_asked(self):
        import hf_mail
        self.assertIn("aprs: no", hf_mail.build_message("AG7JC-3", "x", lat=1, lon=2, aprs_ok=False))
        self.assertIn("aprs: yes", hf_mail.build_message("AG7JC-3", "x", lat=1, lon=2, aprs_ok=True))
        self.assertNotIn("aprs:", hf_mail.build_message("AG7JC-3", "x", aprs_ok=True))      # no position
        self.assertNotIn("aprs:", hf_mail.build_message("AG7JC-3", "x", lat=1, lon=2))
        self.assertFalse(hf_mail.aprs_ok({}))
        self.assertTrue(hf_mail.aprs_ok({"gps": {"aprs_ok": True}}))
