"""
The street map under the Map page: libshumate drawing the map areas on this
computer (map_areas: .pmtiles files) in the graphite style. OffGrid reads
the files itself and hands libshumate the tiles -- nothing is fetched from
the internet. Without libshumate (gir1.2-shumate-1.0) or without an area,
available() is False and the Map page stays a plot.
"""

import math

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import GLib, Gtk  # noqa: E402

import map_areas  # noqa: E402
import map_style  # noqa: E402
import pmtiles_file  # noqa: E402
import positions  # noqa: E402

try:
    gi.require_version("Shumate", "1.0")
    from gi.repository import Shumate  # noqa: E402
except (ValueError, ImportError):
    Shumate = None

MAX_ZOOM = 18          # past the files' own detail the map just enlarges


def shumate_here():
    return Shumate is not None


def tile_box(z, x, y):
    """(min_lon, min_lat, max_lon, max_lat) of a web-map tile."""
    n = 2 ** z
    lon0, lon1 = x / n * 360 - 180, (x + 1) / n * 360 - 180
    lat1 = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    lat0 = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 1) / n))))
    return lon0, lat0, lon1, lat1


def overlaps(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


if Shumate is not None:
    class AreaSource(Shumate.DataSource):
        """Tiles from the map files here: the first file that has the tile wins."""

        def __init__(self, readers, vector=True):
            super().__init__()
            self.readers = readers
            self.vector = vector

        def tile(self, z, x, y):
            box = tile_box(z, x, y)
            for r in self.readers:
                h = r.header
                if h["min_zoom"] <= z <= h["max_zoom"] and overlaps(box, r.bounds()):
                    try:
                        data = r.get(z, x, y)
                    except (OSError, pmtiles_file.Bad, ValueError):
                        data = None
                    if data:
                        return data
            return None

        def do_start_request(self, x, y, z, cancellable):
            req = Shumate.DataSourceRequest(x=x, y=y, zoom_level=z)
            data = self.tile(z, x, y)

            def emit():
                if data is not None:
                    req.emit_data(GLib.Bytes.new(data), True)
                elif self.vector:
                    req.emit_data(GLib.Bytes.new(b""), True)      # an empty tile: just the background
                else:
                    req.emit_error(GLib.Error.new_literal(GLib.quark_from_string("offgrid-map"),
                                                          "not in the map areas here", 1))
                return False
            GLib.idle_add(emit)                    # after libshumate has the request in hand
            return req


class StreetMap:
    def __init__(self):
        self.map = Shumate.Map(hexpand=True, vexpand=True, css_classes=["map-street"])
        self.viewport = self.map.get_viewport()
        self.viewport.set_min_zoom_level(2)
        self.viewport.set_max_zoom_level(MAX_ZOOM)
        self.layer = None
        self.readers = []
        self.areas = []
        self.renderer = None

    def load(self, areas=None):
        """(Re)open the map files. -> True when there's something to draw."""
        for r in self.readers:
            try:
                r.close()
            except OSError:
                pass
        self.readers, self.areas = [], []
        for a in (areas if areas is not None else map_areas.usable()):
            try:
                self.readers.append(pmtiles_file.Reader(a["path"]))
                self.areas.append(a)
            except (OSError, pmtiles_file.Bad):
                continue
        if self.layer is not None:
            self.map.remove_layer(self.layer)
            self.layer = None
        if not self.readers:
            return False
        vec = [r for r in self.readers if r.tile_type == "mvt"]
        if vec:
            self.readers = vec + [r for r in self.readers if r.tile_type != "mvt"]
            top = max(r.header["max_zoom"] for r in vec)
            self.renderer = Shumate.VectorRenderer.new("offgrid-areas", map_style.style_json(top))
            src = AreaSource(vec, vector=True)
            src.set_min_zoom_level(0)
            src.set_max_zoom_level(top)
            self.renderer.set_data_source("protomaps", src)
        else:
            top = max(r.header["max_zoom"] for r in self.readers)
            src = AreaSource(self.readers, vector=False)
            self.renderer = Shumate.RasterRenderer.new_full(
                "offgrid-areas", "Map areas", map_areas.ATTRIBUTION, "https://www.openstreetmap.org/copyright",
                0, top, 256, Shumate.MapProjection.MERCATOR, src)
        self.renderer.set_min_zoom_level(0)
        self.renderer.set_max_zoom_level(MAX_ZOOM)
        self.map.set_map_source(self.renderer)
        self.layer = Shumate.MapLayer.new(self.renderer, self.viewport)
        self.map.add_layer(self.layer)
        return True

    def covers(self, lat, lon):
        return any(r.covers(lat, lon) for r in self.readers)

    # ------------------------------------------------------------ position <-> screen

    def project(self, lat, lon):
        x, y = self.viewport.location_to_widget_coords(self.map, lat, lon)
        return x, y

    def unproject(self, x, y):
        return self.viewport.widget_coords_to_location(self.map, x, y)

    def px_per_km(self, lat, lon):
        a = self.project(lat, lon)
        b = self.project(*positions.destination(lat, lon, 90, 1.0))
        return max(1e-6, math.hypot(b[0] - a[0], b[1] - a[1]))

    # ------------------------------------------------------------ moving

    def centre_on(self, lat, lon):
        self.map.center_on(lat, lon)

    def zoom(self, step):
        z = self.viewport.get_zoom_level() + (1 if step < 0 else -1)
        self.viewport.set_zoom_level(max(self.viewport.get_min_zoom_level(),
                                         min(self.viewport.get_max_zoom_level(), round(z))))

    def fit(self, centre, far_km, w, h):
        """Centre on 'centre' with everything within far_km on screen."""
        self.centre_on(*centre)
        radius_px = max(60, min(w, h) / 2 - 50)
        want = radius_px / max(0.3, far_km * 1.1)            # pixels per km we'd like
        have = self.px_per_km(*centre)                      # and at this zoom (doubles per level)
        z = self.viewport.get_zoom_level() + math.log2(want / have)
        self.viewport.set_zoom_level(max(2, min(MAX_ZOOM, math.floor(z * 2) / 2)))
