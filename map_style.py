"""
The street map's look: a dark graphite style for Protomaps' basemap layers
(earth, water, landuse, roads, boundaries, places), in the MapLibre style
format libshumate's vector renderer reads. Muted, so the stations, rings
and markers drawn on top stay the brightest things on the screen.
"""

import json

C = {"bg": "#0E1114", "earth": "#14181C", "water": "#0A1620", "water_line": "#16303C", "park": "#132018",
     "urban": "#171B20", "road_minor": "#262B31", "road_major": "#343A42", "road_hwy": "#4A5058",
     "road_hwy_case": "#1A1D21", "path": "#2A3038", "boundary": "#4A3A3A", "label": "#8E949C",
     "label_major": "#C9CDD3", "halo": "#0C0D0F", "building": "#1B1F24"}


def _line(lid, kind, color, widths, minzoom=0):
    return {"id": lid, "type": "line", "source": "protomaps", "source-layer": "roads", "minzoom": minzoom,
            "filter": ["==", ["get", "kind"], kind],
            "paint": {"line-color": color,
                      "line-width": ["interpolate", ["exponential", 1.6], ["zoom"]] + widths}}


def style(name="offgrid-graphite"):
    layers = [
        {"id": "background", "type": "background", "paint": {"background-color": C["bg"]}},
        {"id": "earth", "type": "fill", "source": "protomaps", "source-layer": "earth",
         "paint": {"fill-color": C["earth"]}},
        {"id": "landuse-urban", "type": "fill", "source": "protomaps", "source-layer": "landuse",
         "filter": ["in", ["get", "kind"], ["literal", ["residential", "commercial", "industrial", "retail"]]],
         "paint": {"fill-color": C["urban"]}},
        {"id": "landuse-park", "type": "fill", "source": "protomaps", "source-layer": "landuse",
         "filter": ["in", ["get", "kind"], ["literal", ["park", "nature_reserve", "national_park", "forest",
                                                        "wood", "protected_area", "golf_course"]]],
         "paint": {"fill-color": C["park"]}},
        {"id": "water", "type": "fill", "source": "protomaps", "source-layer": "water",
         "paint": {"fill-color": C["water"]}},
        {"id": "water-edge", "type": "line", "source": "protomaps", "source-layer": "water",
         "paint": {"line-color": C["water_line"], "line-width": 1}},
        {"id": "buildings", "type": "fill", "source": "protomaps", "source-layer": "buildings", "minzoom": 14,
         "paint": {"fill-color": C["building"]}},
        _line("roads-path", "path", C["path"], [14, 0.5, 18, 2], minzoom=13),
        _line("roads-other", "other", C["road_minor"], [12, 0.5, 18, 6], minzoom=12),
        _line("roads-minor", "minor_road", C["road_minor"], [11, 0.5, 18, 9], minzoom=11),
        _line("roads-major", "major_road", C["road_major"], [7, 0.6, 18, 14]),
        {"id": "roads-highway-case", "type": "line", "source": "protomaps", "source-layer": "roads",
         "filter": ["==", ["get", "kind"], "highway"],
         "paint": {"line-color": C["road_hwy_case"],
                   "line-width": ["interpolate", ["exponential", 1.6], ["zoom"], 5, 1.5, 18, 22]}},
        _line("roads-highway", "highway", C["road_hwy"], [5, 0.8, 18, 18]),
        {"id": "boundaries", "type": "line", "source": "protomaps", "source-layer": "boundaries",
         "paint": {"line-color": C["boundary"], "line-width": 1.2, "line-dasharray": [3, 2]}},
        {"id": "roads-labels", "type": "symbol", "source": "protomaps", "source-layer": "roads", "minzoom": 13,
         "filter": ["in", ["get", "kind"], ["literal", ["highway", "major_road", "minor_road"]]],
         "layout": {"symbol-placement": "line", "text-field": ["get", "name"], "text-size": 11},
         "paint": {"text-color": C["label"], "text-halo-color": C["halo"], "text-halo-width": 1.5}},
        {"id": "places-minor", "type": "symbol", "source": "protomaps", "source-layer": "places", "minzoom": 11,
         "filter": ["in", ["get", "kind"], ["literal", ["neighbourhood", "macrohood"]]],
         "layout": {"text-field": ["get", "name"], "text-size": 11},
         "paint": {"text-color": C["label"], "text-halo-color": C["halo"], "text-halo-width": 1.5}},
        {"id": "places-locality", "type": "symbol", "source": "protomaps", "source-layer": "places",
         "filter": ["==", ["get", "kind"], "locality"],
         "layout": {"text-field": ["get", "name"], "text-size": ["interpolate", ["linear"], ["zoom"], 6, 11, 14, 15]},
         "paint": {"text-color": C["label_major"], "text-halo-color": C["halo"], "text-halo-width": 2}},
        {"id": "places-region", "type": "symbol", "source": "protomaps", "source-layer": "places", "maxzoom": 9,
         "filter": ["==", ["get", "kind"], "region"],
         "layout": {"text-field": ["get", "name"], "text-size": 13},
         "paint": {"text-color": C["label"], "text-halo-color": C["halo"], "text-halo-width": 2}},
    ]
    return {"version": 8, "name": name,
            # OffGrid hands libshumate the tiles itself (set_data_source); the address is never fetched
            "sources": {"protomaps": {"type": "vector", "minzoom": 0, "maxzoom": 15,
                                      "tiles": ["offgrid://area/{z}/{x}/{y}.mvt"]}},
            "layers": layers}


def style_json(max_zoom=15):
    s = style()
    s["sources"]["protomaps"]["maxzoom"] = max_zoom
    return json.dumps(s)
