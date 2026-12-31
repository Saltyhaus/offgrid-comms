"""
Reading a PMTiles v3 file: one file holding a whole map area (the Map page's
street map). Plain Python, no extra packages.

    r = Reader("~/.local/share/offgrid-comms/maps/san-diego.pmtiles")
    r.header["max_zoom"], r.bounds()        # (min_lon, min_lat, max_lon, max_lat)
    r.get(14, 2866, 6611)                   # the tile's bytes (unzipped), or None

The format is published by Protomaps (github.com/protomaps/PMTiles, BSD):
a 127-byte header, a root directory, leaf directories and tile data, tiles
found by a Hilbert-curve tile id. write() makes small files for the tests.
"""

import gzip
import struct
import threading
from pathlib import Path

MAGIC = b"PMTiles"
HEADER_LEN = 127
NONE, GZIP = 1, 2
TILE_TYPES = {1: "mvt", 2: "png", 3: "jpg", 4: "webp", 5: "avif"}
_FIELDS = ("root_offset", "root_length", "metadata_offset", "metadata_length", "leaf_offset", "leaf_length",
           "data_offset", "data_length", "addressed", "entries", "contents")


class Bad(Exception):
    pass


def tile_id(z, x, y):
    """The PMTiles tile id: tiles of all lower zooms first, then a Hilbert curve across this one."""
    if z < 0 or not (0 <= x < (1 << z)) or not (0 <= y < (1 << z)):
        raise ValueError(f"no tile {z}/{x}/{y}")
    acc = ((1 << (z * 2)) - 1) // 3
    a = z - 1
    while a >= 0:
        s = 1 << a
        rx, ry = s & x, s & y
        acc += ((3 * rx) ^ ry) << a
        if ry == 0:
            if rx != 0:
                x, y = s - 1 - x, s - 1 - y
            x, y = y, x
        a -= 1
    return acc


def _varint(b, i):
    shift = val = 0
    while True:
        c = b[i]
        i += 1
        val |= (c & 0x7F) << shift
        if not c & 0x80:
            return val, i
        shift += 7


def _put_varint(n, out):
    while n >= 0x80:
        out.append((n & 0x7F) | 0x80)
        n >>= 7
    out.append(n)


def _unzip(data, how):
    if how == GZIP:
        return gzip.decompress(data)
    if how in (NONE, 0):
        return data
    raise Bad("this map file is compressed a way OffGrid can't read (only gzip or none)")


def parse_header(b):
    if len(b) < HEADER_LEN or b[:7] != MAGIC:
        raise Bad("not a PMTiles map file")
    if b[7] != 3:
        raise Bad(f"PMTiles version {b[7]}: OffGrid reads version 3")
    h = dict(zip(_FIELDS, struct.unpack_from("<11Q", b, 8)))
    h["clustered"], h["internal_compression"], h["tile_compression"], h["tile_type"], h["min_zoom"], \
        h["max_zoom"] = struct.unpack_from("<6B", b, 96)
    h["min_lon"], h["min_lat"], h["max_lon"], h["max_lat"] = [v / 1e7 for v in struct.unpack_from("<4i", b, 102)]
    h["center_zoom"] = b[118]
    h["center_lon"], h["center_lat"] = [v / 1e7 for v in struct.unpack_from("<2i", b, 119)]
    return h


def parse_directory(b):
    """[(tile_id, offset, length, run_length)]: run_length 0 = a leaf directory."""
    n, i = _varint(b, 0)
    ids, runs, lens, offs = [], [], [], []
    last = 0
    for _ in range(n):
        d, i = _varint(b, i)
        last += d
        ids.append(last)
    for _ in range(n):
        v, i = _varint(b, i)
        runs.append(v)
    for _ in range(n):
        v, i = _varint(b, i)
        lens.append(v)
    for k in range(n):
        v, i = _varint(b, i)
        offs.append(offs[k - 1] + lens[k - 1] if v == 0 and k > 0 else v - 1)
    return list(zip(ids, offs, lens, runs))


def _find(entries, tid):
    lo, hi = 0, len(entries) - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        t = entries[mid][0]
        if t < tid:
            lo = mid + 1
        elif t > tid:
            hi = mid - 1
        else:
            return entries[mid]
    if hi >= 0:
        e = entries[hi]
        if e[3] == 0 or tid - e[0] < e[3]:
            return e
    return None


class Reader:
    def __init__(self, path):
        self.path = Path(path).expanduser()
        self._f = open(self.path, "rb")
        self._lock = threading.Lock()
        self._leaves = {}
        try:
            self.header = parse_header(self._read(0, HEADER_LEN))
            self._root = parse_directory(_unzip(self._read(self.header["root_offset"], self.header["root_length"]),
                                                self.header["internal_compression"]))
        except Exception:
            self._f.close()                    # not a map file: don't leave it open
            raise

    def close(self):
        self._f.close()

    def _read(self, off, n):
        with self._lock:
            self._f.seek(off)
            return self._f.read(n)

    @property
    def tile_type(self):
        return TILE_TYPES.get(self.header["tile_type"], "unknown")

    def bounds(self):
        h = self.header
        return h["min_lon"], h["min_lat"], h["max_lon"], h["max_lat"]

    def covers(self, lat, lon):
        a, b, c, d = self.bounds()
        return a <= lon <= c and b <= lat <= d

    def metadata(self):
        import json
        h = self.header
        if not h["metadata_length"]:
            return {}
        try:
            return json.loads(_unzip(self._read(h["metadata_offset"], h["metadata_length"]),
                                     h["internal_compression"]))
        except (ValueError, Bad):
            return {}

    def get(self, z, x, y):
        """A tile's bytes, unzipped, or None when the file doesn't have it."""
        h = self.header
        if not (h["min_zoom"] <= z <= h["max_zoom"]):
            return None
        tid = tile_id(z, x, y)
        entries = self._root
        for _depth in range(4):
            e = _find(entries, tid)
            if e is None:
                return None
            if e[3] > 0:
                return _unzip(self._read(h["data_offset"] + e[1], e[2]), h["tile_compression"])
            key = (e[1], e[2])
            if key not in self._leaves:
                if len(self._leaves) > 64:
                    self._leaves.clear()
                self._leaves[key] = parse_directory(_unzip(self._read(h["leaf_offset"] + e[1], e[2]),
                                                           h["internal_compression"]))
            entries = self._leaves[key]
        return None


def write(path, tiles, bounds=(-180, -85, 180, 85), tile_type=1, metadata=None):
    """A small single-directory PMTiles file (for the tests). tiles: {(z, x, y): bytes}."""
    import json
    items = sorted((tile_id(*k), v) for k, v in tiles.items())
    data, entries = bytearray(), []
    for tid, v in items:
        blob = gzip.compress(v)
        entries.append((tid, len(data), len(blob), 1))
        data += blob
    d = bytearray()
    _put_varint(len(entries), d)
    last = 0
    for e in entries:
        _put_varint(e[0] - last, d)
        last = e[0]
    for e in entries:
        _put_varint(e[3], d)
    for e in entries:
        _put_varint(e[2], d)
    for e in entries:
        _put_varint(e[1] + 1, d)
    root = gzip.compress(bytes(d))
    meta = gzip.compress(json.dumps(metadata or {}).encode())
    zs = [k[0] for k in tiles] or [0]
    root_off = HEADER_LEN
    meta_off = root_off + len(root)
    data_off = meta_off + len(meta)
    h = bytearray(MAGIC + bytes([3]))
    h += struct.pack("<11Q", root_off, len(root), meta_off, len(meta), data_off, 0, data_off, len(data),
                     len(entries), len(entries), len(entries))
    h += struct.pack("<6B", 1, GZIP, GZIP, tile_type, min(zs), max(zs))
    h += struct.pack("<4i", *[int(v * 1e7) for v in bounds])
    h += struct.pack("<B2i", max(zs), int((bounds[0] + bounds[2]) / 2 * 1e7), int((bounds[1] + bounds[3]) / 2 * 1e7))
    assert len(h) == HEADER_LEN
    Path(path).write_bytes(bytes(h) + root + meta + bytes(data))
