"""
Systems › Setup › Maps: the street maps on this computer (map areas), and
getting more.

  MAP AREAS     each area: its size, detail, when it was made; COPY TO USB…, REMOVE;
                IMPORT FROM USB… (a .pmtiles file from another station)
  GET AN AREA   San Diego County, Imperial County, or around your position; the
                detail (overview / roads / streets); the size is checked before
                anything big downloads. Needs internet and Protomaps' pmtiles tool
                (GET THE MAP TOOL puts it in ~/.local/bin).

Only the area's box goes out to get a map; nothing about the stations.
"""

import json
import os
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

import map_areas  # noqa: E402

UA = {"User-Agent": "OffGrid-Comms (map areas)"}


def _exists(url):
    try:
        req = urllib.request.Request(url, method="HEAD", headers=UA)
        with urllib.request.urlopen(req, timeout=15) as r:
            return 200 <= r.status < 400
    except Exception:          # noqa: BLE001 -- no answer is the same as no build
        return False


class MapsSettings:
    def __init__(self, w):
        self.w = w
        self._busy = False
        self.areas_group = Adw.PreferencesGroup(
            title="Map areas", description="Street maps kept on this computer for the Map page. Without one, "
                                           "the Map page is a plot (rings and bearings), which needs nothing.")
        imp = Gtk.Button(label="Import from USB…", valign=Gtk.Align.CENTER, css_classes=["flat"])
        imp.connect("clicked", lambda _b: self._import())
        self.areas_group.set_header_suffix(imp)
        self._rows = []

        g = Adw.PreferencesGroup(title="Get an area",
                                 description="Downloads a cut-out of Protomaps' OpenStreetMap build (map data © "
                                             "OpenStreetMap contributors). Needs internet: do it on a station "
                                             "that has it, then COPY TO USB for the others. Only the area's box "
                                             "is sent to get it.")
        self.choices = ([("search", "Search for a place…", None)] + [(k, n, b) for k, n, b in map_areas.PRESETS]
                        + [("around", "Around my position", None), ("box", "A box I type in…", None)])
        self.area_row = Adw.ComboRow(title="Area", model=Gtk.StringList.new([n for _k, n, _b in self.choices]))
        self.area_row.set_selected(1)
        self._found = []
        self.search_row = Adw.EntryRow(title="Place (a town, county, state, country…)", show_apply_button=True)
        self.search_row.connect("apply", lambda _r: self._search())
        self.found_row = Adw.ComboRow(title="Found", model=Gtk.StringList.new([]), visible=False)
        self.radius_row = Adw.ComboRow(title="How far around",
                                       model=Gtk.StringList.new([f"{r} km" for r in map_areas.RADII_KM]))
        self.radius_row.set_selected(map_areas.RADII_KM.index(50))
        self.box_row = Adw.EntryRow(title="Box: west lon, south lat, east lon, north lat", show_apply_button=True)
        self.box_row.connect("apply", lambda _r: self._estimate())
        self.name_row = Adw.EntryRow(title="Name it")
        self._name_auto = True
        self.name_row.connect("changed", lambda _r: setattr(self, "_name_auto", self._name_setting))
        self._name_setting = False
        self.detail_row = Adw.ComboRow(title="Detail",
                                       model=Gtk.StringList.new([lbl for _k, lbl, _z in map_areas.DETAIL]))
        self.detail_row.set_selected(len(map_areas.DETAIL) - 1)
        self.size_row = Adw.ActionRow(title="Size", subtitle="")
        for r in (self.area_row, self.detail_row, self.radius_row, self.found_row):
            r.connect("notify::selected", lambda *_a: self._area_changed())
        self.tool_row = Adw.ActionRow(title="Map tool (pmtiles)", subtitle="")
        self.tool_btn = Gtk.Button(label="Get the map tool", valign=Gtk.Align.CENTER)
        self.tool_btn.connect("clicked", lambda _b: self._get_tool())
        self.tool_row.add_suffix(self.tool_btn)
        self.go_row = Adw.ActionRow(title="Download", subtitle="Checks the size first, then asks.")
        self.progress = Gtk.ProgressBar(valign=Gtk.Align.CENTER, visible=False, width_request=120)
        self.go_row.add_suffix(self.progress)
        self.go_btn = Gtk.Button(label="Download", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        self.go_btn.connect("clicked", lambda _b: self._download())
        self.go_row.add_suffix(self.go_btn)
        for r in (self.area_row, self.search_row, self.found_row, self.radius_row, self.box_row, self.name_row,
                  self.detail_row, self.size_row, self.tool_row, self.go_row):
            g.add(r)
        self.get_group = g
        self._area_changed()
        self.refresh()

    def groups(self):
        return [self.areas_group, self.get_group]

    # ------------------------------------------------------------ the list

    def refresh(self):
        for r in self._rows:
            self.areas_group.remove(r)
        self._rows = []
        have = map_areas.areas()
        if not have:
            r = Adw.ActionRow(title="None yet", subtitle="Get one below, or import one from a USB drive.")
            self.areas_group.add(r)
            self._rows.append(r)
        for a in have:
            if a["bad"]:
                sub = f"can't use this file: {a['bad']}"
            else:
                bits = [map_areas.size_text(a["size"]), f"detail to zoom {a.get('max_zoom')}"]
                if a.get("made"):
                    bits.append("made " + map_areas.age_text(a["made"]))
                sub = " · ".join(bits)
            r = Adw.ActionRow(title=a["name"], subtitle=sub)
            cp = Gtk.Button(label="Copy to USB…", valign=Gtk.Align.CENTER, css_classes=["flat"],
                            sensitive=not a["bad"])
            cp.connect("clicked", lambda _b, a=a: self._export(a))
            rm = Gtk.Button(icon_name="user-trash-symbolic", valign=Gtk.Align.CENTER, css_classes=["flat"],
                            tooltip_text="Remove this map")
            rm.connect("clicked", lambda _b, a=a: self._remove(a))
            r.add_suffix(cp)
            r.add_suffix(rm)
            self.areas_group.add(r)
            self._rows.append(r)
        tool = map_areas.find_tool()
        self.tool_row.set_subtitle(tool or "not here yet -- needs internet once")
        self.tool_btn.set_visible(not tool)
        self.go_btn.set_sensitive(bool(tool) and not self._busy)
        self._estimate()

    def _changed(self):
        self.refresh()
        mp = getattr(self.w, "map_page", None)
        if mp is not None:
            mp.reload_areas()

    # ------------------------------------------------------------ choices

    def _key(self):
        return self.choices[self.area_row.get_selected()][0]

    def _area_changed(self):
        key = self._key()
        self.search_row.set_visible(key == "search")
        self.found_row.set_visible(key == "search" and bool(self._found))
        self.radius_row.set_visible(key == "around")
        self.box_row.set_visible(key == "box")
        if self._name_auto:                          # follows the pick until you type your own
            self._name_setting = True
            self.name_row.set_text(self._default_name())
            self._name_setting = False
        self._estimate()

    def _search(self):
        text = self.search_row.get_text().strip()
        if not text:
            return
        self.size_row.set_subtitle("searching OpenStreetMap…")

        def work():
            try:
                q = urllib.parse.urlencode(map_areas.search_params(text))
                req = urllib.request.Request(f"{map_areas.SEARCH_URL}?{q}", headers=UA)
                with urllib.request.urlopen(req, timeout=20) as r:
                    found = map_areas.parse_search(json.loads(r.read()))
                GLib.idle_add(self._searched, found, None)
            except Exception as e:      # noqa: BLE001
                GLib.idle_add(self._searched, [], str(e))
        threading.Thread(target=work, daemon=True).start()

    def _searched(self, found, err):
        self._found = found
        self.found_row.set_model(Gtk.StringList.new([n for n, _b in found]))
        self.found_row.set_visible(bool(found))
        if err:
            self.size_row.set_subtitle("The search needs internet (OpenStreetMap's place search).")
        elif not found:
            self.size_row.set_subtitle("Nothing found by that name -- try adding the state or country.")
        self._area_changed()
        return False

    def _bbox(self):
        key, _name, bbox = self.choices[self.area_row.get_selected()]
        if key == "around":
            g = getattr(self.w.systems, "gps", None) or {}
            if g.get("fix", 0) >= 2 and g.get("lat") is not None:
                return map_areas.around(g["lat"], g["lon"], map_areas.RADII_KM[self.radius_row.get_selected()])
            return None
        if key == "search":
            i = self.found_row.get_selected()
            return self._found[i][1] if self._found and 0 <= i < len(self._found) else None
        if key == "box":
            try:
                return map_areas.parse_box(self.box_row.get_text())
            except ValueError:
                return None
        return bbox

    def _detail(self):
        return map_areas.DETAIL[self.detail_row.get_selected()]

    def _default_name(self):
        key, name, _b = self.choices[self.area_row.get_selected()]
        if key == "around":
            return f"Around {self.w.cfg['mercury'].get('mycall') or 'here'} " \
                   f"{map_areas.RADII_KM[self.radius_row.get_selected()]} km"
        if key == "search":
            i = self.found_row.get_selected()
            return map_areas.short_name(self._found[i][0]) if self._found and 0 <= i < len(self._found) else ""
        if key == "box":
            return "My area"
        return name.replace(" (whole state)", "").replace(" (Mexico)", "")

    def _name(self):
        return self.name_row.get_text().strip() or self._default_name() or "Map area"

    def _out(self):
        return map_areas.maps_dir() / f"{map_areas.slug(self._name())}.pmtiles"

    def _estimate(self):
        b = self._bbox()
        key = self._key()
        if b is None:
            self.size_row.set_subtitle({"around": "Around my position needs a GPS fix.",
                                        "search": "Type a place and press ✓ (or Enter) to search.",
                                        "box": "Type the box's corners and press ✓: e.g. -117.3, 32.5, -116.8, 33.0"
                                               + (f" -- {self._box_error()}" if self.box_row.get_text() else "")
                                        }.get(key, ""))
            self.go_btn.set_sensitive(False)
            return
        mb = map_areas.estimate_mb(b, self._detail()[2])
        bits = [f"roughly {mb} MB (checked exactly before it downloads)"]
        if mb > 2000:
            bits.append("big: a lower detail is much smaller")
        if self._out().exists():
            bits.append(f"replaces the {self._name()} map here -- give it another name to keep both")
        self.size_row.set_subtitle(" · ".join(bits))
        self.go_btn.set_sensitive(bool(map_areas.find_tool()) and not self._busy)

    def _box_error(self):
        try:
            map_areas.parse_box(self.box_row.get_text())
            return ""
        except ValueError as e:
            return str(e)

    # ------------------------------------------------------------ USB

    def _import(self):
        dlg = Gtk.FileDialog(title="Import a map area (.pmtiles)")
        flt = Gtk.FileFilter(name="Map areas (*.pmtiles)")
        flt.add_pattern("*.pmtiles")
        filters = Gio.ListStore.new(Gtk.FileFilter)
        filters.append(flt)
        dlg.set_filters(filters)

        def done(d, res):
            try:
                f = d.open_finish(res)
            except GLib.Error:
                return
            path = f.get_path()
            try:
                size = map_areas.size_text(os.path.getsize(path))
            except OSError:
                size = ""
            self.w.toast(f"Importing {os.path.basename(path)}" + (f" ({size})" if size else "") + "…")

            def work():                  # a big map takes a while to copy: not on the window's time
                try:
                    dest = map_areas.import_file(path)
                    GLib.idle_add(self._imported, dest, None)
                except Exception as e:      # noqa: BLE001
                    GLib.idle_add(self._imported, None, str(e))
            threading.Thread(target=work, daemon=True).start()
        dlg.open(self.w._top_window(), None, done)

    def _imported(self, dest, err):
        if err:
            self.w.alert("Not a map area", f"That file can't be used as a map: {err}")
        else:
            self.w.toast(f"Map area {dest.stem} added")
            self._changed()
        return False

    def _export(self, a):
        dlg = Gtk.FileDialog(title=f"Copy {a['name']} to…")

        def done(d, res):
            try:
                folder = d.select_folder_finish(res)
            except GLib.Error:
                return

            def work():
                try:
                    map_areas.export_file(a["path"], folder.get_path())
                    GLib.idle_add(self.w.toast, f"{a['name']} copied")
                except OSError as e:
                    GLib.idle_add(self.w.alert, "Not copied", str(e))
            threading.Thread(target=work, daemon=True).start()
            self.w.toast(f"Copying {a['name']} ({map_areas.size_text(a['size'])})…")
        dlg.select_folder(self.w._top_window(), None, done)

    def _remove(self, a):
        def go():
            map_areas.remove(a["path"])
            self._changed()
        self.w.confirm(f"Remove {a['name']}?", "The street map for this area goes from this computer (other "
                       "stations keep theirs). The Map page still works as a plot.", go, yes="Remove",
                       destructive=True)

    # ------------------------------------------------------------ the tool

    def _get_tool(self):
        self.tool_btn.set_sensitive(False)
        self.tool_row.set_subtitle("getting it from GitHub (protomaps/go-pmtiles)…")

        def work():
            try:
                req = urllib.request.Request(map_areas.TOOL_RELEASES, headers=UA)
                with urllib.request.urlopen(req, timeout=30) as r:
                    rel = json.loads(r.read())
                url = map_areas.pick_asset(rel)
                if not url:
                    raise ValueError("no build of it for this computer's processor")
                with tempfile.TemporaryDirectory() as td:
                    tar = Path(td) / "pmtiles.tar.gz"
                    req = urllib.request.Request(url, headers=UA)
                    with urllib.request.urlopen(req, timeout=120) as r, open(tar, "wb") as f:
                        f.write(r.read())
                    path = map_areas.install_tool(tar)
                GLib.idle_add(self._tool_done, path, None)
            except Exception as e:      # noqa: BLE001
                GLib.idle_add(self._tool_done, None, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _tool_done(self, path, err):
        self.tool_btn.set_sensitive(True)
        if err:
            self.w.alert("Couldn't get the map tool", f"{err}\n\nIt needs internet. Or put Protomaps' pmtiles "
                         "program in ~/.local/bin by hand (github.com/protomaps/go-pmtiles/releases).")
        else:
            self.w.toast("Map tool installed")
        self.refresh()
        return False

    # ------------------------------------------------------------ downloading

    def _download(self):
        bbox = self._bbox()
        tool = map_areas.find_tool()
        if bbox is None or not tool or self._busy:
            return
        name = self._name()
        _k, label, zoom = self._detail()
        out = self._out()
        self._set_busy(True, "finding the newest map build…")

        def check():
            url = map_areas.latest_build(_exists)
            if not url:
                GLib.idle_add(self._failed, "Couldn't reach Protomaps' map builds (build.protomaps.com). "
                                            "Is this computer on the internet?")
                return
            r = subprocess.run(map_areas.extract_cmd(tool, url, out, bbox, zoom, dry_run=True),
                               capture_output=True, text=True, timeout=300)
            mb = map_areas.parse_size(r.stdout + r.stderr)
            GLib.idle_add(self._confirm, url, mb, out, bbox, zoom, name, label,
                          (r.stdout + r.stderr).strip().splitlines()[-1:] if r.returncode else None)
        threading.Thread(target=check, daemon=True).start()

    def _confirm(self, url, mb, out, bbox, zoom, name, label, err):
        if err is not None:
            self._failed("The size check didn't work: " + " ".join(err))
            return False
        size = f"about {mb:.0f} MB" if mb else f"roughly {map_areas.estimate_mb(bbox, zoom)} MB"
        self._set_busy(False)
        need = (mb or map_areas.estimate_mb(bbox, zoom)) * 1.1
        free = map_areas.free_mb(out.parent)
        if free is not None and free < need:
            self.w.alert("Not enough room", f"{name} at this detail is {size}, and this computer has "
                         f"{free:.0f} MB free. Pick a lower detail or a smaller area, or make room.")
            return False

        def go():
            self._extract(url, out, bbox, zoom, name)
        self.w.confirm(f"Download {name}?", f"{label}: {size}. It goes to {out.parent} and replaces any older "
                       f"copy of this area. From {url.rsplit('/', 1)[-1]} (Protomaps, OpenStreetMap data).", go,
                       yes="Download")
        return False

    def _extract(self, url, out, bbox, zoom, name):
        tool = map_areas.find_tool()
        out.parent.mkdir(parents=True, exist_ok=True)
        part = out.with_name("." + out.name + ".part")
        self._set_busy(True, "downloading…")
        self._pulse = GLib.timeout_add(250, lambda: (self.progress.pulse(), self._busy)[1])

        def work():
            try:
                p = subprocess.Popen(map_areas.extract_cmd(tool, url, part, bbox, zoom), stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, bufsize=1)
                last = ""
                for line in p.stdout:
                    line = line.strip()
                    if line:
                        last = line[-90:]
                        GLib.idle_add(self.go_row.set_subtitle, last)
                rc = p.wait()
                if rc != 0 or not part.exists():
                    raise RuntimeError(last or f"the map tool stopped (code {rc})")
                os.replace(part, out)
                map_areas.write_sidecar(out, name, list(bbox), zoom, url.rsplit("/", 1)[-1])
                GLib.idle_add(self._done, name)
            except Exception as e:      # noqa: BLE001
                try:
                    part.unlink()
                except OSError:
                    pass
                GLib.idle_add(self._failed, str(e))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, name):
        self._set_busy(False)
        self.w.toast(f"{name}: street map ready")
        self._changed()
        return False

    def _failed(self, why):
        self._set_busy(False)
        self.w.alert("Map area not downloaded", why)
        return False

    def _set_busy(self, on, text=None):
        self._busy = on
        self.progress.set_visible(on)
        self.go_btn.set_sensitive(not on and bool(map_areas.find_tool()))
        self.go_row.set_subtitle(text or "Checks the size first, then asks.")
