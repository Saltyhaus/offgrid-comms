"""
Messages tab: HF conversations, compose, attachments, outbox, sharing, outside mail, shack in a box.
Part of OffGridWindow (gtk_app.py); split out of it, unchanged.
"""

from ui_common import *  # noqa: F401,F403
from rig_display_gtk import PAGE_PAD  # noqa: E402
import callhint  # noqa: E402
import enc_hold  # noqa: E402
import mercury_crypto  # noqa: E402


def seen_after(seen, msgs):
    """Inbox file names seen so far, with MSGS (the inbox now) added."""
    return set(seen or ()) | {x["file"] for x in msgs}


def new_incoming(seen, msgs):
    """Received messages not seen before -- judged by the inbox, never by what the chat still shows. A call
    ("check mail") or the held flag is never new mail."""
    return [x for x in msgs if x["file"] not in (seen or ()) and (x.get("type") or "").lower() not in ("poll", "held")]


class MessagesMixin:
    # --------------------------------------------------------------- HF mail

    def _build_mail_page(self):
        """Messages: conversations on the left (home, the stations, your
        email/text contacts), the open one on the right. On a narrow screen
        (the tablet) it's one at a time: the list, then the conversation."""
        mc = self.cfg["mercury"]
        home = mc["peers"][0] if mc.get("peers") else "HOME"
        self._set_mail_dests()
        self._thread = home.upper()
        self._threads = []
        self._unread = set()
        self._seqs = {}
        self._chat_cache = None
        self._outbox_n = 0

        self.mail_radio_label = Gtk.Label(label="", xalign=0, wrap=True, visible=False,
                                          margin_start=PAGE_PAD, margin_end=PAGE_PAD, margin_bottom=4)
        self.mail_radio_label.add_css_class("dimmed")
        self.mail_radio_label.add_css_class("caption")
        # lend Mercury to HF Contact / Pat: stops only the connector
        self.pause_btn = button("Pause mail", self.toggle_mail_pause, "flat",
                                tooltip="Stop HF mail for a while so HF Contact, Pat or another "
                                        "program can use this Mercury. Mercury and the radio stay on.",
                                icon="media-playback-pause-symbolic")
        self.pause_btn.set_sensitive(False)
        # Pat on this Mercury: pauses mail, runs Pat, Pat off brings mail back
        self.pat_btn = button("Pat", self.toggle_pat, "flat",
                              tooltip="Hand Mercury to Pat for Winlink (P2P with home, or an RMS). "
                                      "Mail waits until you turn Pat off.",
                              icon="mail-send-receive-symbolic")
        self.pat_btn.set_sensitive(False)
        self.pat_open_btn = button("Open Pat", self._open_pat, "flat",
                                   tooltip="Pat's own page, in your browser", icon="web-browser-symbolic")
        self.pat_open_btn.set_visible(False)
        # one compact menu for the mail controls -- the 7-inch tablet has no room for a row of them
        self.mail_menu_pop = Gtk.Popover()
        mbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4, margin_start=6, margin_end=6,
                       margin_top=6, margin_bottom=6)
        # Console (Dec 22, tablet): the list's refresh, Mail and + went into this one menu, so the list
        # could be narrower and the conversation wider -- what + offered comes first, filled as it opens
        self._menu_new_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, visible=False)
        mbox.append(self._menu_new_box)
        self.check_mail_btn = button("Check mail", lambda: self._menu_do(self.check_mail), "flat",
                                     tooltip="Call home now to collect any mail waiting for this station",
                                     icon="mail-receive-symbolic")
        for b in (self.check_mail_btn, self.pause_btn, self.pat_btn, self.pat_open_btn):
            b.add_css_class("flat")
            mbox.append(b)
        mbox.append(button("Clear conversation…", lambda: self._menu_do(self.clear_conversation), "flat",
                           tooltip="Remove this conversation's messages from this computer (undo-able)",
                           icon="edit-clear-all-symbolic"))
        mbox.append(Gtk.Separator())
        mbox.append(button("Email / text key…", lambda: self._menu_do(self.outside_settings), "flat",
                           tooltip="This station's outside-mail key and contact names",
                           icon="dialog-password-symbolic"))
        # it scrolls where the screen is short: too tall to fit under the ☰, GTK closed it as it opened (Dec 22)
        self.mail_menu_pop.set_child(Gtk.ScrolledWindow(child=mbox, propagate_natural_height=True,
                                                        propagate_natural_width=True, max_content_height=460,
                                                        hscrollbar_policy=Gtk.PolicyType.NEVER))
        self.mail_menu_btn = Gtk.MenuButton(popover=self.mail_menu_pop, valign=Gtk.Align.CENTER,
                                            tooltip_text="Check mail, pause mail, Pat")
        self.mail_menu_btn.set_child(Adw.ButtonContent(icon_name="mail-unread-symbolic", label="Mail"))
        self._pat_expected = False          # Pat should be running (to notice if it exits)
        self._pat_expected = False          # Pat should be running (to notice if it exits)
        mbox.append(Gtk.Separator())
        mbox.append(button("Clear the outbox…", lambda: self._menu_do(self.clear_mail_queue), "flat",
                           tooltip="Delete everything not sent yet", icon="user-trash-symbolic"))
        mbox.append(button("Open the messages folder", lambda: self._menu_do(self.open_mail_inbox), "flat",
                           icon="folder-open-symbolic"))

        # ---- the list of conversations
        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        head = Gtk.Box(spacing=6, margin_start=12, margin_end=8, margin_top=8, margin_bottom=6)
        ht = Gtk.Label(label="Messages", xalign=0, hexpand=True)
        ht.add_css_class("title-2")
        head.append(ht)
        self._msg_head = head
        self.check_top_btn = Gtk.Button(icon_name="view-refresh-symbolic", tooltip_text="Check mail: call home now",
                                        valign=Gtk.Align.CENTER)
        self.check_top_btn.add_css_class("flat")
        self.check_top_btn.connect("clicked", lambda _b: self.check_mail())
        head.append(self.check_top_btn)
        head.append(self.mail_menu_btn)
        side.append(head)
        side.append(self.mail_radio_label)
        self.thread_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.thread_list.add_css_class("navigation-sidebar")
        self.thread_list.connect("row-activated", lambda _l, r: self.open_thread(r._key))
        ts = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER, child=self.thread_list)
        side.append(ts)
        self.mail_queue_label = Gtk.Label(label="", xalign=0, margin_start=12, margin_end=12, visible=False)
        self.mail_queue_label.add_css_class("caption")
        self.mail_queue_label.set_tooltip_text("Tap to see, re-route or delete what's waiting")
        self.mail_queue_label.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        tap = Gtk.GestureClick()
        tap.connect("released", lambda *_a: self.show_outbox())
        self.mail_queue_label.add_controller(tap)
        side.append(self.mail_queue_label)
        self.clear_outbox_btn = Gtk.Button(visible=False)        # kept for the code that greys it
        nb = button("New message", self.open_outside, "suggested-action pill",
                    tooltip="Email or text someone, via home", icon="list-add-symbolic")
        self.new_msg_btn = nb
        # (no longer in the list: Email… and Text… are on the + menu at the top, with Station…)

        # ---- the open conversation
        conv = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        ch = Gtk.Box(spacing=8, margin_start=6, margin_end=8, margin_top=6, margin_bottom=6)
        self.thread_back = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Back to messages",
                                      valign=Gtk.Align.CENTER, visible=False)
        self.thread_back.add_css_class("flat")
        self.thread_back.connect("clicked", lambda _b: self.mail_split.set_show_content(False))
        ch.append(self.thread_back)
        self.thread_light = Gtk.Box(css_classes=["conv-dot"], valign=Gtk.Align.CENTER, visible=False,
                                    margin_start=6)            # (the other themes: this station's light)
        ch.append(self.thread_light)
        self.thread_badge = Gtk.Box(valign=Gtk.Align.CENTER, visible=False)     # Console: what it is (Dec 20)
        ch.append(self.thread_badge)
        self._conv_head = ch
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
        self.thread_title = Gtk.Label(label="", xalign=0)
        self.thread_title.add_css_class("heading")
        self.thread_sub = Gtk.Label(label="", xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.thread_sub.add_css_class("caption")
        self.thread_sub.add_css_class("dimmed")
        tb.append(self.thread_title)
        tb.append(self.thread_sub)
        import msg_rows
        self.thread_tags = msg_rows.tag_box()            # Console: path, heard, encryption -- under the name
        tb.append(self.thread_tags)
        ch.append(tb)
        ch.append(self.thread_tags)
        clr = Gtk.Button(icon_name="edit-clear-all-symbolic", tooltip_text="Clear this conversation",
                         valign=Gtk.Align.CENTER)
        clr.add_css_class("flat")
        clr.connect("clicked", lambda _b: self.clear_conversation())
        ch.append(clr)
        conv.append(ch)
        conv.append(Gtk.Separator())

        self.chat_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.chat_list.add_css_class("chat")
        self.chat_scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.chat_scroll.set_child(Adw.Clamp(maximum_size=1100, tightening_threshold=900,
                                             child=self.chat_list))
        self.chat_scroll.add_css_class("chat")
        conv.append(self.chat_scroll)

        # compose bar: quick messages, text, GPS, send
        comp = Gtk.Box(spacing=6)
        comp.add_css_class("compose")
        quick_pop = Gtk.Popover()
        qgrid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2,
                            min_children_per_line=2, homogeneous=True, column_spacing=6, row_spacing=6,
                            margin_start=6, margin_end=6, margin_top=6, margin_bottom=6)
        items = [(q, lambda q=q: self.queue_mail(q)) for q in mc.get("quick_messages", [])]
        items += [("Position report", lambda: self.queue_mail("Position report", need_gps=True)),
                  ("WX here", lambda: self.queue_mail(None, wx="WX")),
                  ("Marine WX", lambda: self.queue_mail(None, wx="WXM"))]

        def quick(cb):
            quick_pop.popdown()
            cb()
        for text, cb in items:
            b = button(text, lambda cb=cb: quick(cb))
            if text in ("Position report", "WX here", "Marine WX"):
                b.add_css_class("suggested-action")
            qgrid.append(b)
        quick_pop.set_child(qgrid)
        qb = Gtk.MenuButton(icon_name="view-list-bullet-symbolic", popover=quick_pop,
                            tooltip_text="Quick messages, position, weather", direction=Gtk.ArrowType.UP)
        comp.append(qb)
        self.quick_btn = qb

        self.compose_entry = Gtk.Entry(hexpand=True, placeholder_text="Message…")
        self.compose_entry.connect("activate", lambda _e: self._send_compose())
        self.templ_btn = self._templates_button(self.compose_entry)
        comp.append(self.templ_btn)
        self.attach_btn = button("", self.attach_file, None,
                                 tooltip="Attach a photo or small file (the text is its caption)",
                                 icon="mail-attachment-symbolic")
        comp.append(self.attach_btn)
        # Console (Dec 21, tablet): quick messages, templates and attach under one + -- three buttons squeezed
        # the message box to "…" and pushed the window past the screen's edge
        self.more_btn = self._compose_more(items)
        comp.prepend(self.more_btn)
        comp.append(self.compose_entry)

        self.gps_toggle = Gtk.ToggleButton(icon_name="find-location-symbolic",
                                           tooltip_text="Location with this message (Systems > GPS sets the usual)")
        comp.append(self.gps_toggle)
        # how much location goes with THIS message (Systems > GPS sets the usual)
        self._loc_once = None
        self.loc_level_btn = Gtk.MenuButton(icon_name="pan-down-symbolic", tooltip_text="Grid square or exact, "
                                            "for this message", css_classes=["flat", "loc-level"])
        self.loc_level_btn.set_create_popup_func(lambda mb: self._loc_level_menu(mb))
        comp.append(self.loc_level_btn)
        self.direct_toggle = Gtk.ToggleButton(label="Direct", visible=False,
                                              tooltip_text="Call this station straight over the air instead of "
                                                           "via home. It has to be listening on this frequency.")
        self.direct_toggle.connect("toggled", lambda b: self._set_direct(b.get_active()))
        comp.append(self.direct_toggle)
        # Dec 20: encrypted only -- with MIXED it waits for an encrypted link (enc_hold); shown when encryption is on
        self.enc_toggle = Gtk.ToggleButton(icon_name="ogc-lock-symbolic", visible=False, css_classes=["enc-only"],
                                           tooltip_text="Encrypted only: this message never goes out in the "
                                                        "clear. It waits for an encrypted link with the station.")
        self._enc_tip = self.enc_toggle.get_tooltip_text()
        self.enc_toggle.connect("toggled", lambda b: self._enc_toggled(b))
        comp.append(self.enc_toggle)
        self.send_btn = button("", self._send_compose, "suggested-action", tooltip="Queue for HF",
                               icon="mail-send-symbolic")
        comp.append(self.send_btn)
        self.station_compose = comp
        conv.append(comp)
        conv.append(self._contact_compose())

        # ---- HF | VHF: everything under the title is per band
        hf_side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, vexpand=True)
        child = head.get_next_sibling()
        while child:
            nxt = child.get_next_sibling()
            side.remove(child)
            hf_side.append(child)
            child = nxt
        bands = Gtk.Box(homogeneous=True, hexpand=True)
        bands.add_css_class("linked")
        self._bands_box = bands
        self.band_btns = {}
        self._msg_all = False
        first = None
        for key, label, tip in (("hf", "HF", "Home, your stations, email and text -- over HF"),
                                ("vhf", "VHF · APRS", "APRS chat over the TNC"),
                                ("net", "Net", "The Net: Mercury's public chat on the frequency"),
                                ("all", "All", "Every conversation, HF and VHF, newest first")):
            b = Gtk.ToggleButton(label=label, tooltip_text=tip, active=key == "hf")
            if first:
                b.set_group(first)
            else:
                first = b
            b.connect("toggled", lambda b, k=key: b.get_active() and self.set_msg_band(k))
            bands.append(b)
            self.band_btns[key] = b
        brow = Gtk.Box(spacing=6, margin_start=12, margin_end=12, margin_bottom=6)
        brow.append(bands)
        self._brow = brow
        # Console (Dec 20): APRS's 'Send my position' as a small button in this row, on APRS only
        self.msg_pos_btn = Gtk.Button(label="POSITION", css_classes=["rig-hw", "small"], valign=Gtk.Align.CENTER,
                                      visible=False, tooltip_text="Send my position on APRS -- everyone on "
                                                                  "APRS (and aprs.fi) sees it")
        self.msg_pos_btn.connect("clicked", lambda _b: self.aprs_position_now())
        brow.append(Gtk.Box(hexpand=True))
        brow.append(self.msg_pos_btn)
        self.new_btn = Gtk.MenuButton(icon_name="list-add-symbolic", tooltip_text="New conversation",
                                      valign=Gtk.Align.CENTER, css_classes=["flat", "new-conv"])
        self.new_btn.update_property([Gtk.AccessibleProperty.LABEL], ["New conversation"])
        self.new_btn.set_create_popup_func(lambda mb: mb.set_popover(self._new_menu()))
        brow.append(self.new_btn)
        side.append(brow)
        self.side_stack = Gtk.Stack(vexpand=True)
        self.side_stack.add_named(hf_side, "hf")
        self.all_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["navigation-sidebar"])
        self.all_list.connect("row-activated", lambda _l, r: self._open_from_all(r._band, r._key))
        self.side_stack.add_named(Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=Gtk.PolicyType.NEVER,
                                                     child=self.all_list), "all")
        side.append(self.side_stack)
        self.conv_stack = Gtk.Stack()
        self.conv_stack.add_named(conv, "hf")
        self._band = "hf"

        self.mail_split = Adw.NavigationSplitView(min_sidebar_width=260, max_sidebar_width=340,
                                                  sidebar_width_fraction=0.32)
        self.mail_split.set_sidebar(Adw.NavigationPage(title="Messages", child=side))
        self.mail_split.set_content(Adw.NavigationPage(title="Conversation", child=self.conv_stack))
        self.aprs_panels = aprs_gtk.AprsPanels(self)
        self.side_stack.add_named(self.aprs_panels.side, "vhf")
        self.conv_stack.add_named(self.aprs_panels.content, "vhf")
        import net_gtk
        self.net_panels = net_gtk.NetPanels(self)
        self.side_stack.add_named(self.net_panels.side, "net")
        self.conv_stack.add_named(self.net_panels.content, "net")
        self.mail_split.bind_property("collapsed", self.thread_back, "visible",
                                      GObject.BindingFlags.SYNC_CREATE)
        self._update_mail_radio_label()
        self._show_compose()
        # Console: the slim radio strip across the top (rig_strip_gtk)
        import rig_strip_gtk
        self.msg_strip = rig_strip_gtk.RigStrip(self)          # the Radio page's display feeds it
        self._msg_strip_clamp = Adw.Clamp(maximum_size=1400, child=self.msg_strip.box, margin_top=8,
                                          margin_start=PAGE_PAD, margin_end=PAGE_PAD, margin_bottom=4, visible=False)
        # with the rail (Console, wide): no title or Mail button in the list -- the Mail menu is on the rail
        self._msg_head_bits = [self._msg_head]
        side.add_css_class("msg-card")            # Console draws these as two cards
        self.conv_stack.add_css_class("msg-card")
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        page.append(self._msg_strip_clamp)
        self.mail_split.set_vexpand(True)
        page.append(self.mail_split)
        return page

    def set_msg_band(self, band):
        """HF | VHF · APRS | All at the top of Messages."""
        if band == "all":
            self._msg_all = True
            if self.band_btns["all"].get_active() is False:
                self.band_btns["all"].set_active(True)
            self.side_stack.set_visible_child_name("all")
            self.msg_pos_btn.set_visible(False)
            for wdg in (self.check_top_btn, self.mail_menu_btn):
                wdg.set_visible(not getattr(self, "_rail_on", False))
            if getattr(self, "_console", False):
                self.check_top_btn.set_visible(False)          # in the ☰ menu (Dec 22)
                self.mail_menu_btn.set_visible(True)           # Console: the ☰ always, rail or not (Dec 22)
            self._render_all_list()
            self._fill_menu_new()
            return
        self._msg_all = False
        self._band = band
        if self.band_btns[band].get_active() is False:
            self.band_btns[band].set_active(True)
        self.side_stack.set_visible_child_name(band)
        self.conv_stack.set_visible_child_name(band)
        self.msg_pos_btn.set_visible(getattr(self, "_console", False) and band == "vhf")
        for wdg in (self.check_top_btn, self.mail_menu_btn):
            wdg.set_visible(band == "hf" and not getattr(self, "_rail_on", False))
        if getattr(self, "_console", False):
            self.check_top_btn.set_visible(False)          # in the ☰ menu (Dec 22)
            self.mail_menu_btn.set_visible(True)           # Console: the ☰ always, rail or not (Dec 22)
        if band == "vhf":
            self.aprs_panels.refresh()
        elif band == "net":
            self.net_panels.refresh()
        else:
            self._render_thread()
        self._update_band_dots()
        self._msg_strip_follow()
        self._fill_menu_new()       # filled ahead: filled as it opened, it closed again at once (Dec 22)

    def _msg_strip_follow(self):
        """The strip at the top shows the radio for the chat that's open (Dec 18)."""
        strip = getattr(self, "msg_strip", None)
        if strip is not None and strip.box.get_visible():
            strip.render()

    def _update_band_dots(self):
        if not hasattr(self, "band_btns"):
            return
        hf = bool(self._unread)
        vhf = self.aprs_panels.unread() if hasattr(self, "aprs_panels") else 0
        on_all = getattr(self, "_msg_all", False)
        n = len(self._unread)
        self.band_btns["hf"].set_label(f"HF  ●{n}" if hf and (self._band != "hf" or on_all) else "HF")
        base = "VHF" if getattr(self, "_console", False) else "VHF · APRS"   # Console: short (Dec 22)
        self.band_btns["vhf"].set_label(f"{base}  ●{vhf}" if vhf and (self._band != "vhf" or on_all) else base)
        if "net" in self.band_btns:
            nu = self.net_panels.unread() if hasattr(self, "net_panels") else 0
            nbase = "NET" if getattr(self, "_console", False) else "Net"
            self.band_btns["net"].set_label(f"{nbase}  ●{nu}" if nu and (self._band != "net" or on_all) else nbase)
        if on_all:
            self._render_all_list()

    def _all_items(self):
        """Every conversation, both bands: [(band, key, title, kind, when, preview, unread)], newest first."""
        out = []
        for t in getattr(self, "_threads", []):
            last = t.get("last")
            out.append(("hf", t["key"], t["key"] if t["kind"] == "home" and t["key"] not in ("", "HOME")
                        else t["title"], t["kind"], last["time"] if last else None,
                        threads.preview(last) if last else "No messages yet", t["key"] in self._unread))
        store = getattr(self, "aprs_store", None)
        if store is not None:
            for peer, last, unread in store.conversations():
                out.append(("vhf", peer, peer, "aprs", datetime.fromtimestamp(last["t"]), last.get("text", ""),
                            bool(unread)))
        return sorted(out, key=lambda x: (x[4] is not None, x[4] or datetime.min), reverse=True)

    def _render_thread_list_console(self, lb):
        """Dec 20: two groups -- STATIONS (home and your stations) on top, EMAIL & TEXT under them --
        each row with a badge for what it is (msg_rows)."""
        import msg_rows
        groups = (("STATIONS", [t for t in self._threads if t["kind"] != "contact"]),
                  ("EMAIL & TEXT", [t for t in self._threads if t["kind"] == "contact"]))
        for title, ts in groups:
            if not ts:
                continue
            lb.append(msg_rows.caption_row(title))
            for t in ts:
                row = Gtk.ListBoxRow()
                row._key = t["key"]
                row_menu(row, self._conv_menu(t))
                last = t["last"]
                name = t["key"] if t["kind"] == "home" and t["key"] not in ("", "HOME") else t["title"]
                light = self._thread_light(t)[0] if t["kind"] != "contact" else "gray"
                row.set_child(msg_rows.body(msg_rows.contact_kind(t), name,
                                            threads.preview(last) if last else "No messages yet",
                                            last["time"] if last else None, t["key"] in self._unread,
                                            live=light == "green"))
                lb.append(row)
                if t["key"] == self._thread and not self.mail_split.get_collapsed():
                    lb.select_row(row)

    def _render_all_list(self):
        lb = self.all_list
        child = lb.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt
        console = getattr(self, "_console", False)
        if console:
            import msg_rows
            by_key = {t["key"]: t for t in getattr(self, "_threads", [])}
            store = getattr(self, "aprs_store", None)
            for band, key, title, kind, when, preview, unread in self._all_items():
                row = Gtk.ListBoxRow()
                row._band, row._key = band, key
                if band == "vhf":
                    chat = store is not None and any(it.get("kind") != "pos" for it in store.thread(key))
                    k, live = ("aprs" if chat else "pos"), False
                else:
                    t = by_key.get(key, {"kind": kind})
                    k = msg_rows.contact_kind(t)
                    live = kind != "contact" and key in by_key and self._thread_light(t)[0] == "green"
                row.set_child(msg_rows.body(k, title, preview, when, unread, live=live,
                                            band="VHF" if band == "vhf" else "HF"))
                lb.append(row)
            return
        by_key = {t["key"]: t for t in getattr(self, "_threads", [])}
        for band, key, title, kind, when, preview, unread in self._all_items():
            row = Gtk.ListBoxRow()
            row._band, row._key = band, key
            box = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6)
            dot = Gtk.Box(css_classes=["conv-dot"], valign=Gtk.Align.START, margin_top=6, margin_start=4)
            if band == "hf" and key in by_key:
                self._set_dot(dot, self._thread_light(by_key[key])[0])
            elif band == "vhf":
                dot.add_css_class("vhf")
            if kind == "contact":
                dot.add_css_class("contact")
            box.append(dot)
            mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True)
            top = Gtk.Box(spacing=6)
            name = Gtk.Label(label=title, xalign=0, hexpand=True, ellipsize=Pango.EllipsizeMode.END,
                             css_classes=["heading", "conv-name"])
            top.append(name)
            top.append(Gtk.Label(label="VHF" if band == "vhf" else "HF", css_classes=["conv-band"],
                                 valign=Gtk.Align.CENTER))
            if unread:
                top.append(Gtk.Label(label="NEW", css_classes=["conv-new"], valign=Gtk.Align.CENTER))
            elif when:
                top.append(Gtk.Label(label=when.strftime("%H:%M") if when.date() == datetime.now().date()
                                     else when.strftime("%a"), css_classes=["conv-time"] if console
                                     else ["caption", "dimmed"]))
            mid.append(top)
            pv = Gtk.Label(label=preview, xalign=0, ellipsize=Pango.EllipsizeMode.END, css_classes=["caption"])
            if not unread:
                pv.add_css_class("dimmed")
            mid.append(pv)
            box.append(mid)
            row.set_child(box)
            lb.append(row)

    def _open_from_all(self, band, key):
        """Open a conversation from All: show it, and stay on All."""
        self._band = band
        self.conv_stack.set_visible_child_name(band)
        if band == "vhf":
            self.aprs_panels.open(key)
        else:
            self.open_thread(key)
        self._msg_all = True
        self.side_stack.set_visible_child_name("all")
        self._render_all_list()
        self._msg_strip_follow()

    # ---------------------------------------------------------- + : a new conversation

    def _new_menu(self):
        """What + offers, for the band showing: HF Station…, Email…, Text…; VHF Callsign…; All: all of them."""
        band = "all" if self._msg_all else self._band
        outside = features.on(self.cfg, "outside")
        vhf = features.on(self.cfg, "vhf")
        items = []
        if band in ("hf", "all"):
            items.append(("HF station…" if band == "all" else "Station…",
                          "Chat with another station over HF", self.new_station))
        if band in ("vhf", "all") and vhf:
            items.append(("APRS callsign…" if band == "all" else "Callsign…",
                          "Chat with a station on APRS (VHF)", self.new_aprs_chat))
        if band in ("hf", "all") and outside:
            items.append(("Email…", "To anyone, via home", lambda: self.open_outside(kind="email")))
            items.append(("Text…", "A text message, via home", lambda: self.open_outside(kind="sms")))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_top=4, margin_bottom=4)
        pop = Gtk.Popover(child=box)
        for label, sub_, cb in items:
            b = Gtk.Button(css_classes=["flat"])
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, halign=Gtk.Align.START)
            col.append(Gtk.Label(label=label, xalign=0))
            col.append(Gtk.Label(label=sub_, xalign=0, css_classes=["dim-label", "caption"]))
            b.set_child(col)
            b.connect("clicked", lambda _b, cb=cb: (pop.popdown(), self.mail_menu_pop.popdown(),
                                                    GLib.idle_add(lambda: (cb(), False)[1])))
            box.append(b)
        return pop

    def _fill_menu_new(self):
        nb = self._menu_new_box
        child = nb.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            nb.remove(child)
            child = nxt
        if not getattr(self, "_console", False):
            nb.set_visible(False)
            return
        src = self._new_menu().get_child()          # the + menu's buttons, moved here, one line each
        b = src.get_first_child()
        while b:
            nxt = b.get_next_sibling()
            src.remove(b)
            col = b.get_child()
            title, sub_ = col.get_first_child(), col.get_last_child()
            if sub_ is not title:
                b.set_tooltip_text(sub_.get_label())
                sub_.set_visible(False)
            nb.append(b)
            b = nxt
        nb.append(Gtk.Separator())
        nb.set_visible(True)
        # one clean column: every item of the menu starts at the left (Dec 22)
        w = nb.get_parent().get_first_child()
        while w:
            if isinstance(w, Gtk.Button) and w.get_child() is not None:
                w.get_child().set_halign(Gtk.Align.START)
            w = w.get_next_sibling()

    def new_station(self):
        """Start an HF chat with a station not in the list yet: it's added to this computer's stations
        (Systems › Station names) and the connector's call list, and its conversation opens."""
        mc = self.cfg["mercury"]
        me = (mc.get("mycall") or "").upper()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        call_row = Adw.EntryRow(title="Callsign (e.g. N7CALL-3)")
        name_row = Adw.EntryRow(title="Your name for it (optional)")
        lb.append(call_row)
        lb.append(name_row)
        box.append(lb)
        direct_ok = features.on(self.cfg, "direct")
        how = Gtk.Box(css_classes=["linked"], halign=Gtk.Align.CENTER)
        via = Gtk.ToggleButton(label="Via home", active=True)
        straight = Gtk.ToggleButton(label="Direct", group=via)
        how.append(via)
        how.append(straight)
        if direct_ok:
            box.append(how)
            box.append(Gtk.Label(label="Via home: home relays it (both of you reach home). Direct: you call it "
                                       "yourself -- it has to be listening on your frequency.", wrap=True,
                                 max_width_chars=44, css_classes=["dim-label", "caption"]))

        def done(rid):
            if rid != "add":
                return
            try:
                call = hf_mail.normalize_callsign(call_row.get_text())
            except ValueError:
                self.alert("Not a callsign", f"'{call_row.get_text().strip()}' isn't a callsign, e.g. N7CALL or "
                                             "N7CALL-3.")
                return
            if call == me:
                self.alert("That's this station", f"{call} is this computer's own callsign.")
                return
            self.add_station(call, name_row.get_text().strip(), direct=direct_ok and straight.get_active())
        self.ask("New HF chat", "With a station that isn't in your list yet.", done,
                 [("cancel", "Cancel", None), ("add", "Start chat", "suggested")], default="add", extra=box)

    def add_station(self, call, name="", direct=False):
        mc = self.cfg["mercury"]
        home = self._home().upper()
        if call != home:
            fs = [str(c).upper() for c in mc.get("field_stations") or []]
            if call not in fs:
                mc["field_stations"] = fs + [call]
            if name:
                mc.setdefault("station_names", {})[call] = name
            ds = {c.upper() for c in mc.get("direct_stations") or []}
            mc["direct_stations"] = sorted(ds | {call}) if direct else sorted(ds - {call})
            cfgmod.save_config(self.cfg, changed=["mercury"])
            self._set_mail_dests()
            self._ensure_peer(call)
            self._log(f"[ui] new HF chat with {call}" + (" (direct)" if direct else " (via home)"))
        self.set_msg_band("hf")
        self._mail_sig = None
        self._refresh_mail()
        self.open_thread(call)

    def new_aprs_chat(self):
        e = Gtk.Entry(placeholder_text="e.g. N7CALL-7", activates_default=True)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.append(e)
        box.append(Gtk.Label(label="APRS is public: what you send shows on aprs.fi.", wrap=True,
                             max_width_chars=40, css_classes=["dim-label", "caption"]))

        def done(rid):
            if rid != "go":
                return
            import aprs
            try:
                c = aprs.norm_call(e.get_text())
            except aprs.Bad as err:
                self.alert("Not a callsign", str(err))
                return
            self.set_msg_band("vhf")
            self.aprs_panels.open(c)
            self.mail_split.set_show_content(True)
        self.ask("New APRS chat", "A station on VHF, through the TNC.", done,
                 [("cancel", "Cancel", None), ("go", "Start chat", "suggested")], default="go", extra=box)

    def style_band_switch(self, console):
        """Console (Dec 20): tabs like the Radios page's (HF · VHF · APRS · ALL), with refresh, Mail,
        POSITION and + on the same row and no 'Messages' title; else the switch full width as before."""
        b = self._bands_box
        b.set_homogeneous(not console)
        b.set_hexpand(not console)
        b.set_halign(Gtk.Align.START if console else Gtk.Align.FILL)
        (b.remove_css_class if console else b.add_css_class)("linked")
        b.set_spacing(6 if console else 0)
        (b.add_css_class if console else b.remove_css_class)("rig-tabs")
        for btn in self.band_btns.values():
            (btn.add_css_class if console else btn.remove_css_class)("rig-tab")
        self.band_btns["all"].set_label("ALL" if console else "All")
        # refresh and Mail: in the tab row (Console) or the title row (else)
        want = self._brow if console else self._msg_head
        for wdg in (self.mail_menu_btn, self.check_top_btn):      # (each in after POSITION: refresh, Mail)
            if wdg.get_parent() is not want:
                wdg.get_parent().remove(wdg)
                if console:
                    want.insert_child_after(wdg, self.msg_pos_btn)
                else:
                    want.append(wdg)
        if console:                      # the + stays last
            self._brow.remove(self.new_btn)
            self._brow.append(self.new_btn)
        # Console (Dec 22): refresh and + live in the menu (Check mail, Station…, Email…), the menu's
        # button a ☰ that says PAUSED / PAT ON when it matters
        self.check_top_btn.set_visible(not console)
        self.new_btn.set_visible(not console)
        self.mail_menu_btn.get_child().set_icon_name("open-menu-symbolic" if console else "mail-unread-symbolic")
        self.mail_menu_btn.set_tooltip_text("New conversation, check mail, pause mail, Pat" if console
                                            else "Check mail, pause mail, Pat")
        self._update_band_dots()
        self._mail_menu_label()
        self._fill_menu_new()
        self._msg_head.set_visible(not console and not getattr(self, "_rail_on", False))
        self.msg_pos_btn.set_visible(console and self._band == "vhf" and not getattr(self, "_msg_all", False))

    def _mail_page_showing(self, band, key):
        """True when that conversation is on screen right now."""
        return (self.view.get_visible_child_name() == "mail" and self._band == band
                and getattr(self.aprs_panels, "view", None) == key
                and (self.mail_split.get_show_content() or not self.mail_split.get_collapsed())
                and self.win.is_active())

    def _contact_compose(self):
        """The compose bar in a contact's conversation: Email / Text, subject, text."""
        cc = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, visible=False)
        cc.add_css_class("compose")
        r1 = Gtk.Box(spacing=6)
        kinds = Gtk.Box()
        kinds.add_css_class("linked")
        self.cc_email = Gtk.ToggleButton(label="Email", active=True)
        self.cc_text = Gtk.ToggleButton(label="Text", group=self.cc_email)
        kinds.append(self.cc_email)
        kinds.append(self.cc_text)
        r1.append(kinds)
        self.cc_pin = Gtk.ToggleButton(icon_name="find-location-symbolic",
                                       tooltip_text="Add my location (Systems > GPS sets the usual)")
        r1.append(self.cc_pin)
        self.cc_subject = Gtk.Entry(placeholder_text="Subject", hexpand=True)
        r1.append(self.cc_subject)
        self.cc_count = Gtk.Label(label="")
        self.cc_count.add_css_class("caption")
        self.cc_count.add_css_class("dimmed")
        r1.append(self.cc_count)
        cc.append(r1)
        r2 = Gtk.Box(spacing=6)
        self.cc_entry = Gtk.Entry(hexpand=True, placeholder_text="Message…")
        self.cc_entry.connect("activate", lambda _e: self._send_contact_compose())
        r2.append(self._templates_button(self.cc_entry))
        r2.append(self.cc_entry)
        r2.append(button("", self._send_contact_compose, "suggested-action", tooltip="Queue for HF",
                         icon="mail-send-symbolic"))
        cc.append(r2)

        def update(*_a):
            is_text = self.cc_text.get_active()
            self.cc_subject.set_visible(not is_text)
            n = len(self.cc_entry.get_text().strip())
            self.cc_count.set_label(f"{n} / {outside_field.SMS_MAX}" if is_text else (f"{n} characters" if n else ""))
            set_text_color(self.cc_count, "red" if is_text and n > outside_field.SMS_MAX else None)
        self.cc_entry.connect("changed", update)
        self.cc_text.connect("toggled", update)
        self.contact_compose = cc
        return cc

    def _selected_dest(self):
        """(call, note, to) of the open station conversation; home's for a contact."""
        for d in self.mail_dests:
            if d[0].upper() == self._thread:
                return d
        return self.mail_dests[0]

    def _current_thread(self):
        return next((t for t in self._threads if t["key"] == self._thread), None)

    def open_thread(self, key):
        self._thread = key
        self._unread.discard(key)
        self.mail_split.set_show_content(True)
        self._render_thread_list()
        self._render_thread()
        self._show_compose()

    def _direct_set(self):
        mc = self.cfg["mercury"]
        if standin.acting(mc):        # standing in for home: there's no home to go via
            me = (mc.get("mycall") or "").upper()
            return {c.upper() for c in hf_mail.all_peers(mc) if c.upper() not in (me, standin.acting(mc))}
        if not features.on(self.cfg, "direct"):
            return set()
        return {c.upper() for c in mc.get("direct_stations") or []}

    def _set_direct(self, on):
        if getattr(self, "_syncing_direct", False):
            return
        call = self._thread.upper()
        mc = self.cfg["mercury"]
        cur = self._direct_set()
        if on == (call in cur):
            return
        mc["direct_stations"] = sorted(cur | {call}) if on else sorted(cur - {call})
        cfgmod.save_config(self.cfg, changed=["mercury"])
        self._log(f"[ui] {call}: {'direct' if on else 'via home'}")
        self._show_compose()

    def _show_compose_lock(self, contact):
        """The lock beside SEND (Dec 20): shown with encryption on, for stations and home; lit and fixed on
        ENCRYPTED ONLY; never left lit when the mode changes."""
        on = mercury_crypto.armed(self.cfg) and not contact
        self.enc_toggle.set_visible(on)
        every = on and mercury_crypto.settings(self.cfg)["mode"] == "required"
        if every:
            # ENCRYPTED ONLY: every message is encrypted-only already -- the lock is lit and fixed (Dec 20:
            # it could be toggled, and an unlocked message looked like a clear one)
            self._enc_forced = True
            self.enc_toggle.set_active(True)          # stays lit: a tap can't turn it off (see _enc_toggled)
            self.enc_toggle.set_tooltip_text("ENCRYPTED ONLY: every message goes encrypted -- Mercury refuses "
                                             "links in the clear")
            self._enc_forced = True
        else:
            self.enc_toggle.set_tooltip_text(self._enc_tip if hasattr(self, "_enc_tip") else None)
            if not on or getattr(self, "_enc_forced", False):
                self.enc_toggle.set_active(False)     # Dec 20: it stayed lit after encryption went OFF
            self._enc_forced = False

    def _enc_toggled(self, b):
        if getattr(self, "_enc_forced", False) and not b.get_active():
            b.set_active(True)
            self.toast("ENCRYPTED ONLY: every message goes encrypted")

    def _compose_more(self, items):
        pop = Gtk.Popover()
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, margin_start=8, margin_end=8,
                      margin_top=8, margin_bottom=8)
        pop.set_child(col)

        def done(cb):
            pop.popdown()
            cb()
        att = Gtk.Button(css_classes=["flat"])
        ab = Gtk.Box(spacing=8)
        ab.append(Gtk.Image(icon_name="mail-attachment-symbolic"))
        ab.append(Gtk.Label(label="Attach a photo or file"))
        att.set_child(ab)
        att.connect("clicked", lambda _b: done(self.attach_file))
        col.append(att)
        col.append(Gtk.Label(label="QUICK", xalign=0, css_classes=["caption", "dimmed"]))
        grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=2, min_children_per_line=2,
                           homogeneous=True, column_spacing=6, row_spacing=6)
        for text, cb in items:
            b = button(text, lambda cb=cb: done(cb))
            if text in ("Position report", "WX here", "Marine WX"):
                b.add_css_class("suggested-action")
            grid.append(b)
        col.append(grid)
        thead = Gtk.Label(label="TEMPLATES", xalign=0, css_classes=["caption", "dimmed"])
        col.append(thead)
        tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        col.append(tbox)

        def fill(*_a):
            child = tbox.get_first_child()
            while child:
                nxt = child.get_next_sibling()
                tbox.remove(child)
                child = nxt
            import comm_plans
            ts = comm_plans.templates(getattr(self, "_plans", []))
            thead.set_visible(bool(ts))
            e = self.compose_entry
            for tp in ts:
                b = Gtk.Button(label=tp["name"] + (f"  ·  {tp['plan']}" if tp["plan"] else ""), css_classes=["flat"])
                b.get_child().set_xalign(0)
                b.connect("clicked", lambda _b, tp=tp: (pop.popdown(), e.set_text(self._fill_template(tp["text"])),
                                                        e.grab_focus(), e.set_position(-1)))
                tbox.append(b)
        pop.connect("show", fill)
        return Gtk.MenuButton(icon_name="list-add-symbolic", popover=pop, visible=False,
                              tooltip_text="Attach, quick messages, templates", direction=Gtk.ArrowType.UP)

    def _show_compose(self):
        contact = threads.is_contact(self._thread)
        self.station_compose.set_visible(not contact)
        self.contact_compose.set_visible(contact)
        t = self._current_thread()
        station = self._thread.upper() in {d[0].upper() for d in self.mail_dests[1:]}
        direct = station and self._thread.upper() in self._direct_set()
        self._syncing_direct = True
        self.direct_toggle.set_visible(station and features.on(self.cfg, "direct"))
        # ENC ONLY: with encryption on, for a station or home (not email/text: those leave home in the clear)
        self._show_compose_lock(contact)
        self.direct_toggle.set_active(direct)
        self._syncing_direct = False
        console = getattr(self, "_console", False)
        if hasattr(self, "more_btn"):
            self.more_btn.set_visible(console)
            for b in (self.quick_btn, self.templ_btn, self.attach_btn):
                b.set_visible(not console)
        if t:
            self.thread_title.set_label(f"{t['key']} · home" if console and t["kind"] == "home"
                                        and t["key"] not in ("", "HOME") else t["title"])
            sub = {"home": "Home station · HF mail",
                   "station": "Field station · " + ("HF mail direct" if direct else "HF mail via home"),
                   "contact": f"{t['note']} via home"}.get(t["kind"], "")
            colour, heard = self._thread_light(t)
            if console and heard:
                sub += " · " + heard
            self.thread_sub.set_label(sub)
            self._set_dot(self.thread_light, colour)
            if console:                       # Dec 20: the header as a slim screen -- badge, name, tags
                import msg_rows
                kind = msg_rows.contact_kind(t)
                msg_rows.set_badge(self.thread_badge, kind, live=colour == "green" and t["kind"] != "contact")
                path = {"home": [("HF", "lit-cyan")],
                        "station": [("HF", "lit-cyan"), ("DIRECT" if direct else "VIA HOME", "plain")],
                        "email": [("EMAIL VIA HOME", "lit-amber")],
                        "text": [("TEXT VIA HOME", "lit-amber")]}[kind]
                if t["kind"] != "contact":    # encryption first after HF: a narrow window clips the end
                    path[1:1] = msg_rows.crypto_tags(self.cfg, getattr(self, "_link_state", None),
                                                     getattr(self, "_link_crypto", None),
                                                     getattr(self, "_link_peer", None), t["key"])
                if heard:                     # "heard 25 min ago" -> 25 MIN; "last heard Fri 09:10" -> FRI 09:10
                    h = heard.upper()
                    path.append(("NOT HEARD YET" if "NOT HEARD" in h else
                                 h.replace("LAST HEARD ", "").replace("HEARD ", "").replace(" AGO", ""), "dim"))
                msg_rows.set_tags(self.thread_tags, path)
        self.thread_light.set_visible(False)            # (Console shows the badge instead; the others never did)
        self.thread_badge.set_visible(console and t is not None)
        self.thread_tags.set_visible(console and t is not None)
        self.thread_sub.set_visible(not console)        # Console: the tags say it
        (self._conv_head.add_css_class if console else self._conv_head.remove_css_class)("conv-lcd")
        (self.thread_title.add_css_class if console else self.thread_title.remove_css_class)("conv-lcd-title")
        if hasattr(self, "send_btn"):
            self.send_btn.set_child(Gtk.Label(label="SEND") if console else
                                    Gtk.Image.new_from_icon_name("mail-send-symbolic"))
            (self.send_btn.add_css_class if console else self.send_btn.remove_css_class)("rig-hw")
        else:
            self.thread_title.set_label(self._thread)
            self.thread_sub.set_label("")
        if contact and t and t["last"] is not None:
            last_kind = t["last"].get("type")
            (self.cc_text if last_kind == "sms" else self.cc_email).set_active(True)

    def _thread_light(self, t):
        """(colour, words) for a conversation's light (Console): home as on the status bar; a
        station green when heard from in the last hour; contacts have none."""
        if t["kind"] == "home" and hasattr(self, "_home_status"):
            h = self._home_status()
            return h["colour"], h["detail"].rstrip(".").lower().replace("not heard from yet", "not heard yet")
        if t["kind"] != "station":
            return "gray", ""
        last = t.get("last")
        if not last or last.get("direction") == "out":
            return "gray", ""
        mins = int((datetime.now() - last["time"]).total_seconds() // 60)
        return ("green" if mins <= 60 else "gray"), (f"heard {mins} min ago" if mins <= 90 else
                                                     f"last heard {last['time']:%a %H:%M}")

    @staticmethod
    def _set_dot(dot, colour):
        for c in ("green", "orange", "red"):
            dot.remove_css_class(c)
        if colour in ("green", "orange", "red"):
            dot.add_css_class(colour)

    def _render_thread_list(self):
        lb = self.thread_list
        child = lb.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt
        if getattr(self, "_console", False):
            self._render_thread_list_console(lb)
            self._update_band_dots()
            return
        for t in self._threads:
            row = Gtk.ListBoxRow()
            row._key = t["key"]
            row_menu(row, self._conv_menu(t))
            box = Gtk.Box(spacing=10, margin_top=6, margin_bottom=6)
            if getattr(self, "_console", False):         # Console: a light, not an avatar
                av = Gtk.Box(css_classes=["conv-dot"], valign=Gtk.Align.START, margin_top=6, margin_start=4)
                self._set_dot(av, self._thread_light(t)[0] if t["kind"] != "contact" else "gray")
                if t["kind"] == "contact":
                    av.add_css_class("contact")
            else:
                av = Gtk.Label(label=(t["key"][-1:] if t["kind"] == "station" else t["title"][:1]).upper(),
                               width_request=40, height_request=40)
                av.add_css_class("avatar-" + t["kind"])
            box.append(av)
            mid = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, hexpand=True, valign=Gtk.Align.CENTER)
            top = Gtk.Box(spacing=6)
            name = Gtk.Label(label=t["title"], xalign=0, ellipsize=Pango.EllipsizeMode.END)
            name.add_css_class("heading")
            top.append(name)
            console = getattr(self, "_console", False)
            last = t["last"]
            if console:                     # the mockup: name and time on one line, preview under it
                if t["kind"] == "home" and t["key"] not in ("", "HOME"):
                    name.set_label(t["key"])
                name.set_hexpand(True)
                name.add_css_class("conv-name")
                if t["key"] in self._unread:
                    top.append(Gtk.Label(label="NEW", css_classes=["conv-new"], valign=Gtk.Align.CENTER))
                elif last:
                    when = last["time"]
                    top.append(Gtk.Label(label=when.strftime("%H:%M") if when.date() == datetime.now().date()
                                         else when.strftime("%a"), css_classes=["conv-time"]))
            else:
                tag = Gtk.Label(label=t["note"])
                tag.add_css_class("caption")
                tag.add_css_class("dimmed")
                top.append(tag)
            mid.append(top)
            pv = Gtk.Label(label=threads.preview(last) if last else "No messages yet", xalign=0,
                           ellipsize=Pango.EllipsizeMode.END)
            pv.add_css_class("caption")
            if t["key"] not in self._unread:
                pv.add_css_class("dimmed")
            mid.append(pv)
            box.append(mid)
            if console:
                row.set_child(box)
                lb.append(row)
                if t["key"] == self._thread and not self.mail_split.get_collapsed():
                    lb.select_row(row)
                continue
            right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER, spacing=4)
            if last:
                when = last["time"]
                tl = Gtk.Label(label=when.strftime("%H:%M") if when.date() == datetime.now().date()
                               else when.strftime("%a"))
                tl.add_css_class("caption")
                tl.add_css_class("dimmed")
                right.append(tl)
            if t["key"] in self._unread:
                dot = Gtk.Label(label="●")
                set_text_color(dot, "teal")
                right.append(dot)
            box.append(right)
            row.set_child(box)
            lb.append(row)
            if t["key"] == self._thread and not self.mail_split.get_collapsed():
                lb.select_row(row)
        self._update_band_dots()

    def _send_contact_compose(self):
        t = self._current_thread()
        body = self.cc_entry.get_text().strip()
        if not t or not body:
            return
        kind = "sms" if self.cc_text.get_active() else "email"
        loc = self._location_line() if self.cc_pin.get_active() else None
        subject = self.cc_subject.get_text()

        def go(with_loc):
            if self.queue_outside(kind, t["title"], body, subject, location=loc if with_loc else None):
                self.cc_entry.set_text("")
                self.cc_subject.set_text("")
                self.reset_location_pins()
        self._location_ok(bool(loc), go)

    def _update_mail_radio_label(self):
        self.mail_radio_label.set_visible(self.stack.pat_running or self.stack.mail_paused)
        if self.stack.pat_running:
            if self.stack.pat_has_hf:
                text = f"Pat on, Telnet + HF ({self.stack.pat_url()}). Mail waits until you turn Pat off."
            else:
                text = f"Pat on, Telnet only ({self.stack.pat_url()}). MERCURY to give Pat HF too."
            self.mail_radio_label.set_label(text)
            return
        if self.stack.mail_paused:
            after = int(self.cfg["mercury"].get("resume_mail_after") or 0)
            back = (f" Mail comes back after {after // 60} min unused." if after >= 60 else
                    f" Mail comes back after {after} s unused." if after else "")
            self.mail_radio_label.set_label("Mail paused: Mercury is free for HF Contact, Pat…" + back)
            return
        self.mail_radio_label.set_label(
            f"{self._radio} · audio {self.stack.mercury_audio_device(self._radio)}"
            if self._radio else "no radio configured")

    def _update_pause_button(self):
        paused = self.stack.mail_paused
        content = self.pause_btn.get_child()
        content.set_label("Resume mail" if paused else "Pause mail")
        content.set_icon_name("media-playback-start-symbolic" if paused else "media-playback-pause-symbolic")
        if paused:
            self.pause_btn.add_css_class("suggested-action")
        else:
            self.pause_btn.remove_css_class("suggested-action")
        pat = self.stack.pat_running
        self.pause_btn.set_sensitive(self.stack.mercury_running and not self._hf_busy and not pat)
        content = self.pat_btn.get_child()
        content.set_label("Pat on" if pat else "Pat")
        if pat:
            self.pat_btn.add_css_class("suggested-action")
        else:
            self.pat_btn.remove_css_class("suggested-action")
        self.pat_btn.set_sensitive(not self._hf_busy)
        self.pat_open_btn.set_visible(pat)
        pq = getattr(self, "pat_quick", None)
        if pq is not None:
            pq.set_label("PAT ON" if pat else "PAT")
            (pq.add_css_class if pat else pq.remove_css_class)("current")
            pq.set_sensitive(not self._hf_busy)
        self.check_mail_btn.set_sensitive(self.stack.connector_running and not self._hf_busy)
        self.check_top_btn.set_sensitive(self.stack.connector_running and not self._hf_busy)
        self.radio_check_btn.set_sensitive(self.stack.connector_running and not self._hf_busy)
        self.radio_pause_btn.set_sensitive(self.pause_btn.get_sensitive())
        rc = self.radio_pause_btn.get_child()
        rc.set_label("Resume mail" if paused else "Pause mail")
        rc.set_icon_name("media-playback-start-symbolic" if paused else "media-playback-pause-symbolic")
        self._mail_menu_state = (pat, paused)
        self._mail_menu_label()
        (self.mail_menu_btn.add_css_class if (pat or paused) else self.mail_menu_btn.remove_css_class)("suggested-action")

    def _mail_menu_label(self):
        pat, paused = getattr(self, "_mail_menu_state", (False, False))
        mm = self.mail_menu_btn.get_child()
        if getattr(self, "_console", False):
            mm.set_label("PAT ON" if pat else "PAUSED" if paused else "")
        else:
            mm.set_label("Pat on" if pat else "Paused" if paused else "Mail")

    def _pat_link_label(self):
        self._set_mail_link("paused", "PAT ON · Telnet + HF" if self.stack.pat_has_hf else "PAT ON · Telnet")

    def toggle_pat(self):
        if not self.stack.pat_running and not emcon.allows(self._emcon, "pat"):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, "pat"))
            return
        if self.stack.pat_running:
            self._stop_pat_now()
        elif not self.stack.mercury_running:
            # no Mercury: Telnet works anyway; HF needs Mercury first
            responses = [("no", "Cancel", None)]
            if self._radio:
                responses.append(("merc", "Start Mercury too", None))
            responses.append(("telnet", "Telnet only", "suggested"))
            self.ask("Mercury isn't running",
                     "Pat can still use Telnet (internet). For HF, start Mercury first"
                     + (f" on the {self._radio}." if self._radio else " -- no radio is set up."),
                     self._pat_no_mercury_answer, responses, default="telnet")
        elif self._link_state in ("connected", "calling"):
            self.confirm("A call with home is in progress",
                         "Turning Pat on cuts it off. Anything not delivered stays in the outbox.",
                         self._start_pat_now, yes="Pat on anyway", destructive=True)
        else:
            self._start_pat_now()

    def _pat_no_mercury_answer(self, rid):
        if rid == "telnet":
            self._start_pat_now()
        elif rid == "merc":
            self.start_mercury(for_pat=True)

    def _start_pat_now(self):
        ok, msg = self.stack.start_pat()
        self._log(f"[ui] {msg}" if ok else f"[ui] couldn't start Pat: {msg}")
        if ok:
            self._pat_expected = True
            self._pat_link_label()
            self.toast("Pat is on, Telnet + HF. Open Pat to connect." if self.stack.pat_has_hf
                       else "Pat is on, Telnet only. Open Pat to connect.")
        else:
            self.alert("Pat not started", msg[0].upper() + msg[1:] + ".")
        self._update_mail_radio_label()
        self._update_pause_button()
        self._refresh_mail()

    def _stop_pat_now(self, why=""):
        self._pat_expected = False
        ok, msg = self.stack.stop_pat()
        self._log(f"[ui] Pat off{why}; {msg}" if ok else f"[ui] Pat off{why}; mail not resumed: {msg}")
        if ok and self.stack.mercury_running:
            self._set_mail_link("idle", "IDLE -- listening")
            self.toast(f"Pat off{why}. Mail is back on.")
        elif ok:
            self._set_mail_link("off", "OFF")
            self.toast(f"Pat off{why}.")
        elif self.stack.mercury_running:
            self.alert("Mail not resumed", msg[0].upper() + msg[1:] + ".")
        self._update_mail_radio_label()
        self._update_pause_button()
        self._refresh_mail()

    def _pat_maybe_restart(self):
        """Pat listens on varahf only while Mercury is up for it (and only if
        pat.listen is on): restart it when that changes, asking first if it's
        in the middle of a Telnet session."""
        if not self.stack.pat_needs_restart():
            return
        what = "add" if self.stack.pat_listen_wanted() else "drop"

        def go():
            ok, msg = self.stack.restart_pat()
            self._log(f"[ui] {msg}")
            if not ok:
                self._pat_expected = False
                self.alert("Pat didn't come back", msg)
            self._pat_link_label() if self.stack.pat_running else None
            self._update_mail_radio_label()
            self._update_pause_button()

        if self.stack.pat_in_session():
            self.ask("Pat is in a Telnet session",
                     f"Restart Pat now to {what} its HF listener? That ends the session; anything not "
                     "sent stays in Pat's outbox.",
                     lambda rid: go() if rid == "yes" else self._log(
                         f"[ui] Pat left as it was (HF listener not {what}ed)"),
                     [("no", "Not now", None), ("yes", "Restart Pat", "destructive")], default="no")
        else:
            go()

    def _open_pat(self):
        try:
            Gio.AppInfo.launch_default_for_uri(self.stack.pat_url(), None)
        except GLib.Error as e:
            self.alert("Couldn't open Pat", f"{e.message}\n\nOpen {self.stack.pat_url()} in a browser.")

    def toggle_mail_pause(self):
        if self.stack.mail_paused:
            self._resume_mail_now()
        elif self._link_state in ("connected", "calling"):
            self.confirm("A call with home is in progress",
                         "Pausing mail now cuts it off. Anything not delivered stays in the outbox.",
                         self._pause_mail_now, yes="Pause anyway", destructive=True)
        else:
            self._pause_mail_now()

    def _pause_mail_now(self):
        ok, msg = self.stack.pause_mail()
        self._log(f"[ui] {msg}" if ok else f"[ui] couldn't pause mail: {msg}")
        if ok:
            self._set_mail_link("paused", "MAIL PAUSED")
            self.toast("Mail paused. HF Contact or Pat can use Mercury now.")
        self._update_mail_radio_label()
        self._update_pause_button()
        self._refresh_mail()

    def _resume_mail_now(self, why=""):
        ok, msg = self.stack.resume_mail()
        self._log(f"[ui] {msg}{why}" if ok else f"[ui] couldn't resume mail: {msg}")
        if ok:
            self._set_mail_link("idle", "IDLE -- listening")
            self.toast(f"{msg}{why}")
        elif self.stack.mercury_running:
            self.alert("Mail not resumed", msg[0].upper() + msg[1:] + ".")
        self._update_mail_radio_label()
        self._update_pause_button()
        self._refresh_mail()

    # ------------------------------------------------------ composing / queue

    def _send_compose(self):
        text = self.compose_entry.get_text().strip()
        if not text:
            return
        self._enc_only_next = self.enc_toggle.get_visible() and self.enc_toggle.get_active()
        self.queue_mail(text, from_compose=True)

    # -- attachments: a photo or small file in an HF message --------------

    def _link_bps(self):
        """The link speed for airtime estimates: now, else recent contacts, else 600."""
        if self._signal.get("bps"):
            return int(self._signal["bps"])
        try:
            seen = [r["bps"] for r in self.signal_log.records()[-30:] if r.get("bps")]
        except Exception:
            seen = []
        return int(sorted(seen)[len(seen) // 2]) if seen else 600

    def attach_file(self):
        if threads.is_contact(self._thread):
            self.alert("Not for email or texts", "Attachments go to your stations and home over HF. "
                       "Email and text from the field stay text only for now.")
            return
        dlg = Gtk.FileDialog(title="Attach a photo or file")
        pics = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_PICTURES)
        if pics and os.path.isdir(pics):
            dlg.set_initial_folder(Gio.File.new_for_path(pics))

        def picked(d, res):
            try:
                path = d.open_finish(res).get_path()
            except GLib.Error:
                return
            self._attach_path(path)
        dlg.open(self.win, None, picked)

    def _attach_path(self, path):
        import attachments as at
        caption = self.compose_entry.get_text().strip()
        name = os.path.basename(path)
        mime = at.guess_type(name)
        limit = int((self.cfg.get("attachments") or {}).get("max_kb", at.DEFAULT_MAX_KB)) * 1024
        bps = self._link_bps()
        if at.is_image(mime):
            options = []
            for size in ("small", "medium"):
                try:
                    data, w, h = at.shrink_photo(path, size)
                except ValueError as e:
                    self.alert("Can't attach that picture", str(e))
                    return
                body = at.pack(os.path.splitext(name)[0] + ".jpg", data, "image/jpeg", caption)
                options.append((size, w, h, body))
            rows = []
            for size, w, h, body in options:
                n = at.on_air_size(body)
                over = " -- over the limit" if n > limit else ""
                rows.append(f"{size.capitalize()}: {w}x{h}, {at.human(n)} on the air, "
                            f"{at.airtime_text(at.airtime_s(n, bps))}{over}")
            resp = [("cancel", "Cancel", None)]
            for size, _w, _h, body in options:
                if at.on_air_size(body) <= limit:
                    resp.append((size, size.capitalize(), "suggested" if size == "small" else None))
            if len(resp) == 1:
                self.alert("Too big for HF", "\n".join(rows) + f"\n\nThe limit is {at.human(limit)} "
                           "(attachments.max_kb in config.json).")
                return
            self.ask(f"Send {name}?", "A smaller copy goes, never the original.\n\n" + "\n".join(rows)
                     + f"\n\nAt {bps} bps." + (f"\nCaption: {caption}" if caption else ""),
                     lambda rid: rid in ("small", "medium") and self._attach_go(
                         next(b for s, _w, _h, b in options if s == rid), name),
                     resp, default="small")
            return
        try:
            size = os.path.getsize(path)
            if size > limit * 4:                 # don't even read something hopeless
                raise ValueError(f"{at.human(size)}")
            data = Path(path).read_bytes()
        except (OSError, ValueError) as e:
            self.alert("Too big for HF", f"{name} is {e if isinstance(e, ValueError) else 'unreadable'}. "
                       f"The limit is {at.human(limit)} on the air (attachments.max_kb in config.json).")
            return
        body = at.pack(name, data, mime, caption)
        n = at.on_air_size(body)
        if n > limit:
            self.alert("Too big for HF", f"{name}: {at.human(n)} on the air, "
                       f"{at.airtime_text(at.airtime_s(n, bps))} at {bps} bps. The limit is {at.human(limit)} "
                       "(attachments.max_kb in config.json).")
            return
        self.ask(f"Send {name}?", f"{at.human(len(data))} file, {at.human(n)} on the air"
                 + (" (compressed)" if "gzip+base64" in body else "")
                 + f", {at.airtime_text(at.airtime_s(n, bps))} at {bps} bps."
                 + (f"\nCaption: {caption}" if caption else ""),
                 lambda rid: rid == "yes" and self._attach_go(body, name),
                 [("cancel", "Cancel", None), ("yes", "Send", "suggested")], default="yes")

    def _attach_go(self, body, name, dest=None):
        import attachments as at
        if self._emcon >= 2:
            secs = at.airtime_s(at.on_air_size(body), self._link_bps())
            self.ask("Send it at this EMCON?",
                     f"{emcon.label(self._emcon)}: {name} is {at.airtime_text(secs)} on the air.",
                     lambda rid: rid == "yes" and self._queue_attachment(body, name, dest),
                     [("cancel", "Cancel", None), ("yes", "Send", "suggested")], default="cancel")
            return
        self._queue_attachment(body, name, dest)

    def _queue_attachment(self, body, name, dest=None):
        """dest: (station or None for home) -- else the open conversation's."""
        mc = self.cfg["mercury"]
        if not mc.get("mycall"):
            self.alert("No callsign", "Set this station up first: Systems > Station > Set up…")
            return
        home = (mc.get("peers") or [""])[0]
        if dest is not None:
            to = dest[0] or None
        else:
            _call, _note, to = self._selected_dest()
        direct = bool(to and to.upper() in self._direct_set())
        try:
            content = hf_mail.build_message(mc["mycall"], body, category="attachment", to=to, direct=direct)
        except ValueError as e:
            self.alert("Not queued", str(e))
            return
        peer = to if direct else home
        self._ensure_peer(peer)
        path = hf_mail.queue_message(mc["outgoing_dir"], peer, content, mc["sent_dir"])
        try:
            hf_mail.save_sent_copy(mc["sent_dir"], path, content)
        except OSError as e:
            self._log(f"[ui] couldn't keep a copy for the message list: {e}")
        dest_was_compose = dest is None
        dest = f"{to} directly" if direct else f"{to} via {home}" if to else home
        self._log(f"[ui] queued attachment {name} for {dest} ({path.name}, {len(content)} bytes)")
        self.toast(f"{name} queued for {dest}")
        if dest_was_compose:
            self.compose_entry.set_text("")
        self._refresh_mail(scroll=True)

    def _attachment_widget(self, x, body):
        """A received or sent file in a bubble: the picture, or a file card,
        with Save... and Open (documents only, never programs)."""
        import attachments as at
        cache = self.__dict__.setdefault("_att_cache", {})
        key = (x.get("direction"), x["file"])
        if key not in cache:
            att = at.find(body)
            p = None
            if att:
                who = x.get("callsign") if x.get("direction") != "out" else f"sent-{x.get('to') or 'home'}"
                try:
                    p = at.store(att, who, x["file"])
                except OSError as e:
                    self._log(f"[ui] couldn't keep {att['name']}: {e}")
            cache[key] = (att and {k: v for k, v in att.items() if k != "data"}, p)
        att, p = cache[key]
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        if not att:
            box.append(Gtk.Label(label="📎 file damaged on the way -- ask for it again", xalign=0))
            return box
        if p and at.is_image(att["type"]):
            pic = Gtk.Picture.new_for_filename(str(p))
            pic.set_can_shrink(True)
            pic.set_content_fit(Gtk.ContentFit.CONTAIN)
            pic.set_size_request(240, 180)
            box.append(pic)
        row = Gtk.Box(spacing=6)
        lab = Gtk.Label(label=f"📎 {att['name']} · {at.human(att['size'])}", xalign=0, hexpand=True,
                        ellipsize=Pango.EllipsizeMode.MIDDLE)
        row.append(lab)
        if p:
            sv = Gtk.Button(label="Save…")
            sv.add_css_class("pill")
            sv.connect("clicked", lambda _b: self._save_attachment(p, att["name"]))
            row.append(sv)
            if att["name"].endswith(settings_share.EXT) and x.get("direction") != "out":
                ib = Gtk.Button(label="Import…")
                ib.add_css_class("pill")
                ib.add_css_class("suggested-action")
                ib.connect("clicked", lambda _b: self.import_settings(p, frm=x.get("callsign", "")))
                row.append(ib)
            elif at.can_open(att["name"], att["type"]):
                op = Gtk.Button(label="Open")
                op.add_css_class("pill")
                op.connect("clicked", lambda _b: Gio.AppInfo.launch_default_for_uri(
                    Gio.File.new_for_path(str(p)).get_uri(), None))
                row.append(op)
        box.append(row)
        if att.get("caption"):
            cap = Gtk.Label(label=att["caption"], wrap=True, xalign=0, max_width_chars=42)
            box.append(cap)
        return box

    # -- Share settings: radios, setups, Mercury... as a file or over HF ----------

    def export_settings(self):
        import plans_gtk
        mc = self.cfg["mercury"]
        me = (mc.get("mycall") or "").upper()
        have = settings_share.available(self.cfg)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        checks, rchecks = {}, {}
        for pid, title, about in settings_share.PARTS:
            c = Gtk.CheckButton(active=False)               # nothing goes unless you tick it
            lab = Gtk.Label(xalign=0, wrap=True, max_width_chars=48)
            lab.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>\n<small>"
                           f"{GLib.markup_escape_text(about)} -- {GLib.markup_escape_text(have[pid])}</small>")
            c.set_child(lab)
            checks[pid] = c
            box.append(c)
            if pid == "radios" and len(self.cfg["radios"]) > 1:
                sub = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=4,
                                  margin_start=28)
                for n in self.cfg["radios"]:
                    rc = Gtk.CheckButton(label=n, active=True)
                    rchecks[n] = rc
                    sub.append(rc)
                box.append(sub)
                c.connect("toggled", lambda b, s=sub: s.set_sensitive(b.get_active()))
        where = [("file", "Save to a file (USB)", None)]
        for st in [self._home()] + [s.upper() for s in mc.get("field_stations") or []]:
            if st != me:
                where.append(("hf", f"Send over HF to {mc.get('station_names', {}).get(st) or st}",
                              None if st == self._home() else st))
        dd = Gtk.DropDown.new_from_strings([w[1] for w in where])
        box.append(Gtk.Label(label="Where", xalign=0, margin_top=6))
        box.append(dd)
        note = Gtk.Label(label=settings_share.NEVER, xalign=0, wrap=True, max_width_chars=48)
        note.add_css_class("dim-label")
        box.append(note)

        def go(rid):
            if rid != "go":
                return
            parts = [pid for pid, c in checks.items() if c.get_active()]
            radios = [n for n, c in rchecks.items() if c.get_active()] if rchecks else None
            try:
                doc = settings_share.collect(self.cfg, parts, radios=radios, call=me)
            except settings_share.Bad as e:
                self.alert("Nothing to export", str(e).capitalize())
                return
            text = settings_share.dumps(doc)
            name = settings_share.file_name(me)
            kind, _label, st = where[dd.get_selected()]
            if kind == "file":
                dlg = Gtk.FileDialog(title="Save settings", initial_name=name)
                usb = plans_gtk._usb_folder()
                if usb:
                    dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))

                def saved(d, res):
                    try:
                        dest = d.save_finish(res).get_path()
                    except GLib.Error:
                        return
                    try:
                        Path(dest).write_text(text)
                    except OSError as e:
                        self.alert("Not saved", str(e))
                        return
                    self._log(f"[settings] exported {', '.join(doc['parts'])} to {dest}")
                    self.toast(f"Settings saved: {os.path.basename(dest)}")
                dlg.save(self._top_window(), None, saved)
                return
            import attachments as at
            body = at.pack(name, text.encode(), "application/json", caption="OffGrid settings: "
                           + ", ".join(t for p_, t, _d in settings_share.PARTS if p_ in doc["parts"]))
            limit = int((self.cfg.get("attachments") or {}).get("max_kb", at.DEFAULT_MAX_KB)) * 1024
            n = at.on_air_size(body)
            if n > limit:
                self.alert("Too big for HF", f"{at.human(n)} on the air; the limit is {at.human(limit)}. "
                           "Pick fewer parts, or save it to a file.")
                return
            self._log(f"[settings] sending {', '.join(doc['parts'])} to {st or self._home()} ({at.human(n)})")
            self._attach_go(body, name, (st,))

        self.ask("Export settings", "Pick what goes in, and where it goes.", go,
                 [("cancel", "Cancel", None), ("go", "Export", "suggested")], default="go", extra=box)

    def open_settings_file(self):
        import plans_gtk
        dlg = Gtk.FileDialog(title="Import settings")
        usb = plans_gtk._usb_folder()
        if usb:
            dlg.set_initial_folder(Gio.File.new_for_path(str(usb)))
        flt = Gtk.FileFilter()
        flt.set_name("OffGrid settings")
        flt.add_pattern("*" + settings_share.EXT)
        flt.add_pattern("*.json")
        fl = Gio.ListStore.new(Gtk.FileFilter)
        fl.append(flt)
        dlg.set_filters(fl)

        def picked(d, res):
            try:
                path = d.open_finish(res).get_path()
            except GLib.Error:
                return
            self.import_settings(path)
        dlg.open(self._top_window(), None, picked)

    def import_settings(self, path, frm=""):
        try:
            text = Path(path).read_text()[:2_000_000]
            doc = settings_share.loads(text)
        except (OSError, UnicodeDecodeError, settings_share.Bad) as e:
            self.alert("Can't import", str(e).capitalize())
            return
        rows = settings_share.describe(doc, self.cfg)
        if not rows:
            self.alert("Nothing in it", "That file has no settings this version knows.")
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.append(Gtk.Label(label="Each part shows exactly what it changes here.",
                             xalign=0, wrap=True, max_width_chars=48))
        checks = {}
        for pid, title, _what, _replaces in rows:
            diff = settings_share.changes(doc, self.cfg, pid)
            c = Gtk.CheckButton(active=False)               # nothing is taken unless you tick it
            lab = Gtk.Label(xalign=0, wrap=True, max_width_chars=48)
            if diff:
                shown = diff[:6] + ([f"… and {len(diff) - 6} more"] if len(diff) > 6 else [])
                body = "\n".join(GLib.markup_escape_text(x) for x in shown)
            else:
                body = "Nothing different from yours"
                c.set_sensitive(False)
            lab.set_markup(f"<b>{GLib.markup_escape_text(title)}</b>\n<small>{body}</small>")
            c.set_child(lab)
            checks[pid] = c
            box.append(c)
        note = Gtk.Label(label="This computer keeps its own serial ports, sound cards and callsign.",
                         xalign=0, wrap=True, max_width_chars=48)
        note.add_css_class("dim-label")
        box.append(note)
        who = doc.get("from") or frm or "another station"
        when = datetime.fromtimestamp(doc["made"]).strftime("%b %d %H:%M") if doc.get("made") else ""

        def go(rid):
            if rid != "go":
                return
            parts = [pid for pid, c in checks.items() if c.get_active()]
            if not parts:
                self.toast("Nothing ticked -- nothing changed")
                return
            for pid in parts:                            # what changes, in the log, before it changes
                for line in settings_share.changes(doc, self.cfg, pid):
                    self._log(f"[settings] from {who}: {line}")
            try:
                changed, notes, need = settings_share.apply(doc, self.cfg, parts)
            except (OSError, ValueError) as e:
                self.alert("Not imported", str(e))
                return
            if changed:
                cfgmod.save_config(self.cfg, changed=changed)
            for n in notes:
                self._log(f"[settings] from {who}: {n}")
            if "radios" in changed:
                self.refresh_radio_list()
            self._mail_sig = None
            self._refresh_mail()
            busy = self.stack.mercury_running or self.stack.modem73_running
            msg = "Imported" + (" -- Mercury settings apply the next time HF starts" if busy and
                                ("mercury" in changed or "radios" in changed) else "")
            if need:
                self.confirm("Pick the ports", f"{', '.join(need)} {'is' if len(need) == 1 else 'are'} new here: "
                             "pick the serial port and sound card in Radio profiles before using "
                             f"{'it' if len(need) == 1 else 'them'}.", self.open_profiles, yes="Radio profiles")
            self.toast(msg)

        self.ask(f"Import settings from {who}?", (f"Made {when}. " if when else "") + "Tick what to take.",
                 go, [("cancel", "Cancel", None), ("go", "Import", "suggested")], default="go", extra=box)

    def _save_attachment(self, src, name):
        dlg = Gtk.FileDialog(title="Save the file", initial_name=name)
        dl = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD)
        if dl and os.path.isdir(dl):
            dlg.set_initial_folder(Gio.File.new_for_path(dl))

        def done(d, res):
            try:
                dest = d.save_finish(res).get_path()
            except GLib.Error:
                return
            try:
                shutil.copyfile(src, dest)
                self.toast(f"Saved {os.path.basename(dest)}")
            except OSError as e:
                self.alert("Not saved", str(e))
        dlg.save(self.win, None, done)

    def _location_ok(self, has_location, go):
        """Above EMCON 1, ask before a position goes on the air: go(True) to
        include it, go(False) to send without. At EMCON 1 it just goes."""
        if not has_location or self._emcon < 2:
            go(has_location)
            return
        self.ask("Send your position?",
                 f"{emcon.label(self._emcon)}: your position would go on the air in plain text with this "
                 "message. Send it without, unless the other end needs to know where you are.",
                 lambda rid: rid in ("with", "without") and go(rid == "with"),
                 [("cancel", "Cancel", None), ("with", "Include position", None),
                  ("without", "Send without", "suggested")], default="without")

    def queue_mail(self, body, need_gps=False, wx=None, from_compose=False, pin=None):
        mc = self.cfg["mercury"]
        if not mc.get("mycall"):
            self.alert("No callsign", "Set this station up first: Systems > Station > Set up…")
            return
        if pin is None:
            pin = bool(from_compose and self.gps_toggle.get_active())
            if pin and not (wx or need_gps) and self._emcon >= 2:
                self._location_ok(True, lambda ok: self.queue_mail(body, need_gps, wx, from_compose, pin=ok))
                return
        _call, _note, to = self._selected_dest()
        if wx:
            to = None   # home answers WX requests; it would relay one addressed elsewhere
        direct = bool(to and to.upper() in self._direct_set())
        g = self.systems.gps or {}
        cached = (g["lat"], g["lon"]) if g.get("lat") is not None else None
        if pin and not (wx or need_gps):
            level = getattr(self, "_loc_once", None) or (self.cfg.get("gps") or {}).get("loc_hf") or "exact"
            if level == "grid" and g.get("grid"):
                body = f"{body} [{g['grid']}]"
                cached = None
            # no waiting and no nagging: the fix OffGrid already has, or none
            self.event_q.put(("mail_ready", (body, to, wx, need_gps, cached if level != "grid" else None,
                                             from_compose, direct)))
            return
        want_gps = bool(wx or need_gps)
        if want_gps and cached:
            self.event_q.put(("mail_ready", (body, to, wx, need_gps, cached, from_compose, direct)))
            return
        self._log("[ui] getting a GPS fix…" if want_gps else "[ui] preparing message")
        if want_gps:
            self.toast("Getting a GPS fix…")

        def work():
            fix = hf_mail.gps_fix() if want_gps else None
            self.event_q.put(("mail_ready", (body, to, wx, need_gps, fix, from_compose, direct)))
        threading.Thread(target=work, daemon=True).start()

    def _mail_ready(self, body, to, wx, need_gps, fix, from_compose, direct=False):
        mc = self.cfg["mercury"]
        if (wx or need_gps) and not fix:
            self.alert("No GPS fix",
                       "gpsd has no position, so this message can't be built. Try near a window or outside.")
            return
        lat, lon = fix if fix else (None, None)
        if wx:
            body = f"{wx} {lat:.4f} {lon:.4f}"
        home = (mc.get("peers") or [""])[0]
        try:
            g = self.systems.gps or {}
            acc = g.get("acc") if fix and g.get("lat") is not None and (round(g["lat"], 5), round(g["lon"], 5)) == \
                (round(lat, 5), round(lon, 5)) else None
            content = hf_mail.build_message(mc["mycall"], body, category=mc.get("category", "status"),
                                            to=to, lat=lat, lon=lon, direct=direct, acc=acc,
                                            aprs_ok=hf_mail.aprs_ok(self.cfg))
        except ValueError as e:
            self.alert("Message not queued", str(e))
            return
        peer = to if direct else home
        dest = f"{to} directly" if direct else f"{to} (relayed by {home})" if to else home
        when = (f"The connector calls {to} straight away -- it has to be listening on this frequency. "
                "If it doesn't answer, the message offers to go via home instead."
                if direct and self.stack.connector_running else
                "The connector will call it on the air right away."
                if self.stack.connector_running else
                "Mail is paused: it goes out when mail resumes." if self.stack.mail_paused else
                "It goes out on the air next time you start Mercury.")
        pos = f"\nPosition: {lat:.5f}, {lon:.5f}" if fix else ""

        enc_only = bool(from_compose and getattr(self, "_enc_only_next", False))
        self._enc_only_next = False
        mode = mercury_crypto.settings(self.cfg)["mode"]
        if enc_only:
            when = (f"Encrypted only: it waits until a link with {peer} comes up encrypted, then goes on that "
                    f"link -- never in the clear. OffGrid calls {peer} now to try."
                    if enc_hold.needs_hold(mode) else
                    "Encrypted only: encryption is ENCRYPTED ONLY, so Mercury won't send it in the clear."
                    if mode == "required" else
                    "Encrypted only, but encryption is OFF here: it waits, held, until you turn encryption on "
                    "(Radio settings) and a link comes up encrypted -- never in the clear.") + \
                (f"\n\nVia {home}: only the link to {home} is guaranteed; {home}'s link onward follows its own "
                 "setting." if to and not direct else "")

        def do_queue():
            self._ensure_peer(peer)
            # held unless Mercury itself refuses clear links: with encryption OFF it waits too (Dec 20: a lock
            # left lit after turning encryption off sent the message in the clear)
            mode_now = mercury_crypto.settings(self.cfg)["mode"]
            held = enc_only and mode_now != "required"
            text = enc_hold.mark(content) if enc_only else content
            if held:
                path = enc_hold.hold(mc, peer, text, mc["sent_dir"])
            else:
                path = hf_mail.queue_message(mc["outgoing_dir"], peer, text, mc["sent_dir"])
            try:
                hf_mail.save_sent_copy(mc["sent_dir"], path, text)
            except OSError as e:
                self._log(f"[ui] couldn't keep a copy for the message list: {e}")
            if held:
                if mercury_crypto.on_demand(self.cfg):
                    self._enc_need_check(call_after=True)   # encryption on, then the call (Dec 21)
                elif mode_now == "optional":
                    enc_hold.call_for(mc, peer)
                self._log(f"[crypto] {path.name} for {dest} held until a link with {peer} is encrypted"
                          + (" (encryption is OFF here)" if mode_now == "off" else "") + f": {body}")
                self.enc_toggle.set_active(False)
            else:
                self._log(f"[ui] queued {path.name} for {dest}: {body}")
            if from_compose:
                self.compose_entry.set_text("")
                self.reset_location_pins()
            self._refresh_mail(scroll=True)

        self.ask(f"Queue HF message to {dest}?" if not enc_only else f"Encrypted only, to {dest}?",
                 f"{body}{pos}\n\n{when}",
                 lambda rid: do_queue() if rid == "yes" else self._log("[ui] message not queued"),
                 [("no", "Cancel", None), ("yes", "Queue", "suggested")], default="yes")

    # -- sharing plans over HF (relayed by home) ------------------------------

    def share_over_hf(self, kind, data, stations, direct=False):
        import plan_share
        mc = self.cfg["mercury"]
        home = (mc.get("peers") or [""])[0]
        body = plan_share.share_body(kind, data, mc.get("mycall", ""))
        n = 0
        mine_direct = self._direct_set()
        how = []
        for st in stations:
            go_direct = direct or st.upper() in mine_direct      # the station's own Direct setting counts
            try:
                content = hf_mail.build_message(mc["mycall"], body, category="plan", to=st, direct=go_direct)
            except ValueError as e:
                self.alert("Not queued", str(e))
                return
            peer = st if go_direct else home
            self._ensure_peer(peer)
            path = hf_mail.queue_message(mc["outgoing_dir"], peer, content, mc["sent_dir"])
            how.append(f"{st} {'direct' if go_direct else 'via ' + home}")
            try:
                hf_mail.save_sent_copy(mc["sent_dir"], path, content)
            except OSError as e:
                self._log(f"[ui] couldn't keep a copy for the message list: {e}")
            n += 1
        what = data["name"] if kind == "plan" else "PACE list"
        self._log(f"[plans] queued {what}: {', '.join(how)}")
        self.toast(f"{what} queued for {n} station{'s' if n != 1 else ''} -- goes out next time mail runs")
        self._refresh_mail(scroll=True)

    def _ensure_peer(self, call):
        """The connector only calls the stations it was started with: add a new
        one to the list (kept in config) and restart mail so it's included."""
        mc = self.cfg["mercury"]
        call = call.upper()
        if call not in hf_mail.all_peers(mc):
            mc["direct_peers"] = sorted({c.upper() for c in mc.get("direct_peers") or []} | {call})
            cfgmod.save_config(self.cfg, changed=["mercury"])
        cmd = getattr(self.stack.connector, "cmd", None) if self.stack.connector else None
        if self.stack.connector_running and cmd and "-d" in cmd and \
                call not in cmd[cmd.index("-d") + 1].upper().split(","):
            self.stack.pause_mail()
            ok, msg = self.stack.resume_mail()
            self._log(f"[mail] restarted the connector so it can call {call}: {msg}")

    def _other_routes(self, x):
        """Where an unanswered message to a station could go instead: home,
        and this station's relay -- never the way it's already going."""
        mc = self.cfg["mercury"]
        me, home = (mc.get("mycall") or "").upper(), self._home().upper()
        to = (x.get("to") or "").upper()
        now = "direct" if (x.get("route") or "").lower() == "direct" else (x.get("relay") or "").upper() or home
        out = []
        if now != home:
            out.append(home)
        r = (mc.get("relay_station") or "").upper()
        if features.on(self.cfg, "relay") and r and r not in (me, to, now):
            out.append(r)
        return out

    def _msg_reroute(self, x, via):
        """A message nobody answered: send it via home, or via the relay."""
        mc = self.cfg["mercury"]
        sent, q = self._msg_paths(x)
        try:
            content = q.read_text()
        except (OSError, AttributeError):
            self.toast("It already went out")
            return
        home = self._home()
        new = hf_mail.without_direct(content)
        if via.upper() == home.upper():
            head, sep, body = new.partition("\n\n")
            new = "\n".join(l for l in head.splitlines() if l.partition(":")[0].strip().lower() != "relay") + sep + body
        else:
            new = hf_mail.via_relay(content, via)
        self._ensure_peer(via)
        path = hf_mail.queue_message(mc["outgoing_dir"], via, new, mc["sent_dir"])
        try:
            hf_mail.save_sent_copy(mc["sent_dir"], path, new)
        except OSError as e:
            self._log(f"[ui] couldn't keep a copy for the message list: {e}")
        for f in (q, sent):
            try:
                f.unlink()
            except OSError:
                pass
        self._log(f"[ui] {x['file']}: no answer -- sent via {via} instead ({path.name})")
        self.toast(f"Sending via {via} instead")
        self._refresh_mail(scroll=True)

    def _msg_via_home(self, x):
        self._msg_reroute(x, self._home())

    def _note_held_flags(self, quiet):
        """Another station said (on a link in the clear) it holds encrypted-only messages for this one:
        say what's likely missing here, and offer to call it back (Dec 20). Seen ones are remembered."""
        mc = self.cfg["mercury"]
        try:
            flags = [m for m in hf_mail.inbox(mc["incoming_dir"], 40) if enc_hold.is_flag(m)]
        except OSError:
            return
        # keyed by name and time: home writes its flag under one name (held_flag.txt) each time (Dec 21)
        key = lambda m: (m.get("file"), m.get("time"))
        seen = getattr(self, "_held_flags_seen", None)
        self._held_flags_seen = {key(m) for m in flags}
        if seen is None or quiet:
            return                               # at start: old flags, nothing to say
        for m in flags:
            if key(m) in seen:
                continue
            call = (m.get("callsign") or "?").upper()
            try:
                n = int(m.get("held") or 0)
            except ValueError:
                n = 0
            mode = mercury_crypto.settings(self.cfg)["mode"]
            try:
                keys = [c for c, _p, _f in mercury_crypto.peers()]
            except OSError:
                keys = []
            what = f"{n} message{'s' if n != 1 else ''}" if n else "messages"
            if mercury_crypto.on_demand(self.cfg):
                # links run in the clear here until a message needs it: the clear link says nothing about
                # keys (Dec 21: -4 was told to compare fingerprints when its keys were fine)
                advice = "This station's links run in the clear until a message needs it."
            else:
                advice = enc_hold.flag_advice(mode, call, keys)
            self._log(f"[crypto] {call} holds {what} for this station that need an encrypted link. {advice}")

            def call_back(rid, call=call):
                if rid == "call":
                    enc_hold.call_for(mc, call)
                    self._log(f"[crypto] calling {call} for its held messages")
                    self.toast(f"Calling {call}")
                elif rid == "mixed":
                    self._enc_on_and_call(call)
            if mercury_crypto.on_demand(self.cfg):
                # MIXED, clear unless needed: no question -- encryption on, call it back, off again after
                self._log(f"[crypto] turning encryption on to collect what {call} holds")
                self.toast(f"{call} holds {what} for you -- encrypting and calling")
                self._enc_need_check(pull=call)
                continue
            off = mode == "off"
            short = ("Your encryption is OFF." if off else advice)
            self.ask(f"{call} holds {what} for you",
                     f"Encrypted only -- the last link was in the clear. {short}" +
                     (f"\n{mercury_crypto.CONFIRM_SHORT}" if off else ""), call_back,
                     [("later", "Later", None)] +
                     ([("mixed", "Turn on MIXED and call", "suggested")] if off else
                      [("call", f"Call {call}", "suggested")]), default="later")

    # -- MIXED, clear unless a message needs it (Dec 21) ------------------------

    ENC_PULL_S = 1800              # a station's "held for you" is chased this long at most

    def _enc_wanted(self):
        """Stations encryption is wanted for now: those this station holds locked mail for, and those
        that said they hold some for it (pulls, until collected or ENC_PULL_S)."""
        mc = self.cfg["mercury"]
        now = time.time()
        pulls = {c: t for c, t in (getattr(self, "_enc_pulls", None) or {}).items() if now - t < self.ENC_PULL_S}
        self._enc_pulls = pulls
        try:
            held = [p for p, ps in enc_hold.held(mc).items() if ps]
        except OSError:
            held = []
        return held + [c for c in pulls if c not in held]

    def _enc_need_check(self, pull=None, call_after=False):
        """MIXED with links clear unless needed: Mercury runs with encryption off until a locked message
        waits (here, or held for this station elsewhere), then restarts with it on and calls; once nothing
        locked is left, it restarts in the clear again. Never mid-link: that waits for the link to end."""
        import config as cfgmod
        due = getattr(self, "_connector_restart_due", None)
        if due:
            self._restart_connector(due)          # put off until the link ended (runs again if still busy)
        if pull:
            self._enc_pulls = dict(getattr(self, "_enc_pulls", None) or {}, **{pull.upper(): time.time()})
            call_after = True
        if call_after:
            # kept until the call goes: a restart put off till the link's end must still call (Dec 21: -4 got
            # the note mid-link, restarted after it, and never called -2 back)
            self._enc_call_due = True
        if not mercury_crypto.on_demand(self.cfg):
            if mercury_crypto.set_needed(self.cfg, False):
                cfgmod.save_config(self.cfg, changed=["mercury"])
            if mercury_crypto.settings(self.cfg)["mode"] != "off":
                self._home_key_likeliest()
            return
        want = self._enc_wanted()
        s = mercury_crypto.settings(self.cfg)
        busy = getattr(self, "_link_state", None) in ("connected", "calling") or self._hanging_up()
        changed = False
        if want and not s["needed"]:
            if not self._enc_can_encrypt():
                return
            mercury_crypto.set_needed(self.cfg, True)
            changed = True
            self._log(f"[crypto] encryption on for now (MIXED, clear unless needed): locked mail waits for "
                      f"{', '.join(want)}")
            self._enc_call_due = True
        elif not want and s["needed"] and not busy:
            mercury_crypto.set_needed(self.cfg, False)
            self._enc_call_due = False
            changed = True
            self._log("[crypto] nothing locked waiting: links back in the clear (MIXED, clear unless needed)")
        if changed:
            cfgmod.save_config(self.cfg, changed=["mercury"])
            try:
                mercury_crypto.apply_ini(self.cfg)
            except OSError as e:
                self._log(f"[crypto] mercury.ini not written: {e}")
            self._update_status_line()
            rs = getattr(self, "radio_settings", None)
            if rs is not None and rs.is_open():
                rs.fill_enc()
        if not self.stack.mercury_running:
            return                                   # it starts with the right setting
        running = getattr(self.stack, "crypto_running", None)
        if mercury_crypto.pending(self.cfg, running):
            if busy or time.time() < getattr(self, "_enc_restart_until", 0):
                return                               # after this link (the link end runs this again)
            self._enc_restart_until = time.time() + 30
            self._log(f"[mercury] restarting Mercury: encryption {'on' if mercury_crypto.run_mode(self.cfg) != 'off' else 'off'} "
                      "(MIXED, clear unless needed)")
            self.stack.crypto_keep = True
            self.stop_mercury()
            GLib.timeout_add(1500, lambda: (self.start_mercury(restart=True), False)[1])
            if want and getattr(self, "_enc_call_due", False):
                self._enc_call_due = False
                GLib.timeout_add(9000, lambda w=list(want): (self._enc_call(w), False)[1])
        elif want and getattr(self, "_enc_call_due", False) and not busy:
            self._enc_call_due = False
            self._enc_call(want)

    def _home_key_likeliest(self):
        """Encryption on for every link (ENCRYPTED ONLY, or MIXED encrypting every link it can): calls to
        home's callsign go out with the likeliest stand-in's key, as the on-demand call does (_enc_call).
        Dec 22: in ENCRYPTED ONLY every call to AG7JC went with home's key while -4 stood in."""
        import home_key
        import standin
        mc = self.cfg["mercury"]
        if getattr(self, "_link_state", None) in ("connected", "calling") or self._hanging_up():
            return                               # Mercury reads the key at CONNECT: not mid-call
        try:
            if not home_key.applies(mc, self.cfg) or not hasattr(self, "_home_key_prefer"):
                return
            before = home_key.current(mc)
            who = home_key.use_likeliest(mc, self._home_key_prefer())
        except OSError:
            return
        home = standin.home_call(mc)
        if who and who != before and who != home:
            self._log(f"[crypto] calls to {home} use {who}'s key: it said it is answering as {home}")

    def _hanging_up(self):
        """Mercury is still hanging up on the air (the session ended, TNC: DISCONNECTED not yet seen).
        Restarts wait for it, up to hf_mail.HANGUP_MAX; a check then runs anyway."""
        since = getattr(self, "_hangup_since", None)
        if not since:
            return False
        if time.time() - since >= hf_mail.HANGUP_MAX:
            self._hangup_since = None
            return False
        if not getattr(self, "_hangup_check_set", False):
            self._hangup_check_set = True

            def later():
                self._hangup_check_set = False
                self._enc_need_check()
                return False
            GLib.timeout_add_seconds(int(hf_mail.HANGUP_MAX - (time.time() - since)) + 1, later)
        return True

    def _enc_can_encrypt(self):
        try:
            binary = self.stack.mercury_cmd(self._radio)[0]
        except Exception:          # noqa: BLE001
            binary = None
        if binary and mercury_crypto.has_crypto(binary) is False:
            if not getattr(self, "_enc_nosodium_said", False):
                self._enc_nosodium_said = True
                self.alert("This Mercury can't encrypt",
                           "Locked mail is waiting, but this Mercury was built without libsodium, so encryption "
                           "can't come on. Install it (sudo apt install libsodium-dev pkg-config), then Update "
                           "Mercury in Systems > Status and updates.")
            self._log("[crypto] locked mail waits, but this Mercury was built without encryption (libsodium)")
            return False
        return True

    def _enc_call(self, calls):
        """Call each station encryption is wanted for (a poll: the link carries the rest). Home's callsign
        first gets the key most likely to answer it (a stand-in that said so, home_key)."""
        import home_key
        import standin
        mc = self.cfg["mercury"]
        home = standin.home_call(mc)
        for c in calls:
            if c.upper() == home and hasattr(self, "_home_key_prefer"):
                try:
                    who = home_key.use_likeliest(mc, self._home_key_prefer())
                    if who and who != home:
                        self._log(f"[crypto] calling {home} with {who}'s key: it said it is answering as {home}")
                except OSError:
                    pass
            enc_hold.call_for(mc, c)
            self._log(f"[crypto] calling {c} for an encrypted link")
        return False

    def _enc_pull_done(self, peer):
        """An encrypted link with PEER ended: what it held for this station came over it."""
        pulls = dict(getattr(self, "_enc_pulls", None) or {})
        if pulls.pop((peer or "").upper(), None) is not None:
            self._enc_pulls = pulls

    def _standin_tell(self, peer):
        """Standing in for home, a station linked: tell it so, once per take-over (a signed notice on this
        link, in the clear is fine), so its next encrypted call to home's callsign uses this station's key
        straight away (Dec 21)."""
        import standin
        mc = self.cfg["mercury"]
        if not standin.acting(mc) or not peer:
            return
        peer = peer.upper()
        me = (mc.get("mycall") or "").upper()
        home = standin.home_call(mc)
        fields = {c.upper() for c in mc.get("field_stations") or []}
        if peer in (me, home) or peer not in fields:
            return
        told = getattr(self, "_standin_told", None)
        key = (home, mc.get("acting_since") or "")
        if told is None or told[0] != key:
            told = (key, set())
        if peer in told[1] or not self._my_key():
            self._standin_told = told
            return
        n = self._send_notice("home", [peer], to_home=False, routes={peer: "direct"}, home=home, acting=True)
        if n is not None:
            told[1].add(peer)
            self._log(f"[home] told {peer} on this link that this station is answering as {home}")
        self._standin_told = told

    def _enc_on_and_call(self, call):
        """From the held flag (Dec 21): encryption to MIXED, Mercury restarted so it's in force, then a call
        to the station holding the mail -- the link comes up encrypted if it has this station's key."""
        import config as cfgmod
        mc = self.cfg["mercury"]
        # Dec 21: -3's Mercury had been built without libsodium -- switching to MIXED stopped Mercury and it
        # wouldn't start again. Check first, and change nothing if it can't encrypt.
        try:
            binary = self.stack.mercury_cmd(self._radio)[0]
        except Exception:          # noqa: BLE001
            binary = None
        if binary and mercury_crypto.has_crypto(binary) is False:
            self.alert("This Mercury can't encrypt",
                       "It was built without libsodium, so encryption can't be turned on here -- nothing was "
                       "changed. Install it (sudo apt install libsodium-dev pkg-config), then Update Mercury in "
                       "Systems > Status and updates, and call again.")
            self._log("[crypto] not turned on: this Mercury was built without encryption (libsodium)")
            return
        mercury_crypto.set_mode(self.cfg, "optional")
        cfgmod.save_config(self.cfg, changed=["mercury"])
        if mercury_crypto.on_demand(self.cfg):
            self._log(f"[mercury] encryption: MIXED, clear unless needed (to collect what {call} holds)")
            if hasattr(self, "_show_compose"):
                self._show_compose()
            self._update_status_line()
            self._enc_need_check(pull=call)
            return
        try:
            mercury_crypto.apply_ini(self.cfg)
        except OSError as e:
            self.alert("Not turned on", f"mercury.ini not written: {e}")
            return
        self._log(f"[mercury] encryption: MIXED (to collect what {call} holds)")
        if hasattr(self, "_show_compose"):
            self._show_compose()
        rs = getattr(self, "radio_settings", None)
        if rs is not None:
            rs.fill_enc()
        self._update_status_line()

        def call_now():
            enc_hold.call_for(mc, call)
            self._log(f"[crypto] calling {call} for its held messages")
            self.toast(f"Encryption MIXED -- calling {call}")
            return False
        if self.stack.mercury_running:
            self._log("[mercury] restarting Mercury for encryption MIXED")
            self.stack.crypto_keep = True
            self.stop_mercury()
            GLib.timeout_add(1500, lambda: (self.start_mercury(restart=True), False)[1])
            GLib.timeout_add(9000, call_now)        # once Mercury and the connector are back up
        else:
            call_now()                              # it goes when HF starts

    def _relay_incoming(self, msgs, queued_names):
        """With 'Relay for other stations' on: pass on what asks for it.
        Standing in for home: relay as home does, and hold home's mail."""
        mc = self.cfg["mercury"]
        self._queued_names = queued_names
        self._inbox_msgs = msgs
        self._relay_log = relay.load_log(mc["incoming_dir"])
        if standin.acting(mc):
            self._standin_now(msgs)
            self._check_home_back(msgs)
        elif features.on(self.cfg, "relay") and mc.get("relay_for_others"):
            self._relay_now(msgs)

    def _standin_now(self, msgs):
        mc = self.cfg["mercury"]
        log = relay.load_log(mc["incoming_dir"])
        try:
            moved = standin.sweep_root(mc)
            done = standin.pass_on(msgs, mc.get("mycall", ""), mc, log,
                                   crypto_mode=mercury_crypto.settings(self.cfg)["mode"])
        except (OSError, ValueError) as e:
            self._log(f"[home] couldn't pass mail on: {e}")
            return
        if moved:
            self._log(f"[home] {moved} message(s) in the outbox root moved to {standin.acting(mc)}'s folder (held)")
        if not done:
            return
        relay.save_log(mc["incoming_dir"], log)
        self._relay_log = log
        for m, to, path, held in done:
            if not held:
                self._ensure_peer(to)
            enc = " (encrypted only: waits for an encrypted link)" if log.get(m.get("file"), {}).get("enc_only") else ""
            self._log(f"[home] {m.get('callsign', '?')} -> {to}: {'held for home' if held else 'relaying'} {path.name}{enc}")
        r = sum(1 for d in done if not d[3])
        h = len(done) - r
        bits = ([f"relaying {r} to {', '.join(sorted({d[1] for d in done if not d[3]}))}"] if r else []) + \
               ([f"holding {h} for home"] if h else [])
        self.toast("As home: " + ", ".join(bits))
        if h:
            self._home_ui()
        self._mail_sig = None
        GLib.idle_add(lambda: (self._refresh_mail(), False)[1])

    def home_state(self):
        """Who answers as home, seen from here (standin.home_state): the signed claim,
        its 6-hour lease, and what was actually heard from home and the stand-in."""
        claims = notices.standing_in(self._notices, with_time=True) if getattr(self, "_notices", None) else {}
        st = standin.home_state(self.cfg["mercury"], claims, getattr(self, "_inbox_msgs", None) or [])
        # home answered on its own key after the claim: it is back, whatever the claim said (Dec 22)
        import home_key
        try:
            home_at = home_key.home_answered_at()
        except OSError:
            home_at = 0
        if home_at and st["state"] in ("standin", "lapsed") and home_at >= (st.get("claimed") or 0):
            st = dict(st, state="home", who=None, claimed=None, renewed=None,
                      home_heard=max(st.get("home_heard") or 0, home_at))
        elif home_at and st["state"] == "unknown":
            st = dict(st, state="home", home_heard=home_at)
        # no notice, but a call to home was answered with a stand-in's own key (home_key.py, Dec 21):
        # that proves who answered as well as a signed claim does
        ans = getattr(self, "_home_answered", None)
        if ans and st["state"] in ("home", "unknown", "lapsed") and time.time() - ans[1] <= standin.LEASE_S \
                and not (st.get("home_heard") and st["home_heard"] >= ans[1]):
            st = dict(st, state="standin", who=ans[0], claimed=ans[1], renewed=ans[1], drill=False)
        return st

    def _standing_now(self):
        """{HOME: CALL}: who is answering as home -- a stand-in whose claim still holds,
        or this station, while it stands in."""
        st = self.home_state()
        return {st["home"]: st["who"]} if st["state"] in ("standin", "self") and st["who"] else {}

    def _check_home_back(self, msgs):
        """Standing in, and a message just came from home itself: the shack is on the
        air again. Ask once to hand back -- two stations answering as home step on
        each other."""
        mc = self.cfg["mercury"]
        home = standin.acting(mc)
        since = mc.get("acting_since") or 0
        if not home or getattr(self, "_home_back_asked", None) == since:
            return
        m = standin.home_heard(msgs, home, since, must_sign=bool(mc.get("home_must_sign")))
        if not m:
            return
        self._home_back_asked = since
        self._log(f"[home] heard from {home} itself ({m.get('file', '')}) while answering as it -- handing back")
        # automatic: two stations answering as home split the mail between them, and there may be
        # nobody here to answer a question. Held mail goes to home; the others are told (signed).
        n = len(standin.held(mc))
        self._do_hand_back(home, None, f"{home} heard on the air again", True, n)
        self.alert(f"Handed {home} back",
                   f"A message from {home} itself arrived, so the shack is on the air again. This station "
                   f"stopped answering as {home}" + (f" and {n} held message{'s' if n != 1 else ''} go to it "
                                                     "the next time mail runs" if n else "") +
                   ". The other stations were told.\n\nIf that's wrong, Take over again from the radio's "
                   "settings or Systems.")

    # -- Shack in a box: answering as home -------------------------------------

    def take_over_home(self):
        """Ask, then answer as home: connector -A HOME, hold home's mail,
        relay for the others, and tell them (signed 'home' notice)."""
        mc = self.cfg["mercury"]
        home, me = standin.home_call(mc), (mc.get("mycall") or "").upper()
        if not me or me == home:
            self.alert("Not from home", "This is home. Take over is for a field station.")
            return
        if not self.stack.connector_has_also():
            self.alert("Update the connector first",
                       "This mercury-connector can't answer to a second callsign (-A). Apply the connector "
                       "patch, rebuild it, then try again.")
            return
        last = standin.last_from_home(getattr(self, "_inbox_msgs", None) or hf_mail.inbox(mc["incoming_dir"]), home)
        recent = bool(last and (datetime.now() - last).total_seconds() < 6 * 3600)
        if last is None:
            heard = f"Nothing from {home} is in this station's inbox."
        else:
            hrs = (datetime.now() - last).total_seconds() / 3600
            heard = (f"{home} was last heard {self._ago(hrs)} ago." +
                     ("\n\n⚠ That's recent. If the shack is still on the air, two stations answering as "
                      f"{home} will step on each other." if recent else ""))
        others = sorted(c for c, _x, _y in notices.standing_in(self._notices).values()) \
            if getattr(self, "_notices", None) else []
        warn = f"\n\n⚠ {', '.join(others)} said it is already answering as home." if others else ""
        body = (f"{heard}{warn}\n\nThis station will also answer calls to {home}, pass station mail on as home "
                f"does, and hold mail for home until you hand back. Calls it makes still go out as {me}. "
                "It doesn't touch the home repeater or anything at the shack.")

        picker, chosen = self._notify_picker(home, acting=True)

        def go():
            tell, note, to_home = chosen()
            mc["acting_home"] = home
            mc["acting_since"] = int(time.time())
            cfgmod.save_config(self.cfg, changed=["mercury"])
            self._log(f"[home] {me} now answering as {home}")
            self._restart_connector("to answer as " + home)
            self._tell_home_change(True, home, tell, note, to_home)
            self._mail_sig = None
            self._refresh_mail()
            self._home_ui()
            self.toast(f"Answering as {home}")

        self.ask(f"Take over as {home}?", body, lambda rid: rid == "yes" and go(),
                 [("no", "Cancel", None), ("yes", f"Answer as {home}", "destructive" if recent or others else "suggested")],
                 default="yes", extra=picker)

    def hand_back_home(self):
        mc = self.cfg["mercury"]
        home = standin.acting(mc)
        if not home:
            return
        n = len(standin.held(mc))

        picker, chosen = self._notify_picker(home, acting=False)

        def go():
            tell, note, to_home = chosen()
            self._do_hand_back(home, tell, note, to_home, n)

        self.ask(f"Hand {home} back?", f"Stop answering as {home}. {n} message{'s' if n != 1 else ''} held "
                 f"for home will go to it the next time mail runs. Hand back once {home} is on the air again.",
                 lambda rid: rid == "yes" and go(), [("no", "Cancel", None), ("yes", "Hand back", "suggested")],
                 default="yes", extra=picker)

    def _restart_connector(self, why):
        """Take over / hand back: the connector has to restart for its call list and -A.
        Loud if it doesn't: a station that thinks it answers as home but isn't would
        leave every call to home unanswered."""
        if not (self.stack.connector_running or self.stack.mercury_running):
            return                                  # HF off: the next start uses the new settings
        if getattr(self, "_link_state", None) in ("connected", "calling") or self._hanging_up():
            # Dec 22: -4 handed back while home's link was up; restarting the connector cut it, and the
            # new connector's call waited 2 min for the old session's teardown. After the link instead.
            if not getattr(self, "_connector_restart_due", None):
                self._log(f"[mail] the connector restarts {why} once this link ends")
            self._connector_restart_due = why
            return
        self._connector_restart_due = None
        ok, msg = self.stack.restart_connector()
        self._log(f"[mail] restarted the connector {why}: {msg}")
        if not ok:
            self.alert("Mail didn't restart", f"The connector didn't start again {why}: {msg}.\n\n"
                       "Until it does, nothing answers calls. Resume mail (Messages), or turn HF off and on.")

    def _do_hand_back(self, home, tell, note, to_home, n):
        """tell None: every other field station."""
        mc = self.cfg["mercury"]
        mc.pop("acting_home", None)
        mc.pop("acting_since", None)
        cfgmod.save_config(self.cfg, changed=["mercury"])
        self._log(f"[home] handed {home} back; {n} held message(s) go next time mail runs")
        self._restart_connector("after hand back")
        self._tell_home_change(False, home, tell, note, to_home)
        self._mail_sig = None
        self._refresh_mail()
        self._home_ui()
        self.toast(f"Handed {home} back" + (f" -- {n} held message{'s' if n != 1 else ''} will go to it" if n else ""))

    def _loc_level_menu(self, mb):
        pop = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        usual = (self.cfg.get("gps") or {}).get("loc_hf") or "exact"
        cur = self._loc_once or (usual if self.gps_toggle.get_active() else "off")
        for key, label in (("off", "No location"), ("grid", "Grid square"), ("exact", "Exact position")):
            b = Gtk.Button(label=label + ("  ✓" if key == cur else ""), css_classes=["flat"])
            b.connect("clicked", lambda _b, k=key: (pop.popdown(), self._set_loc_once(k)))
            box.append(b)
        box.append(Gtk.Label(label="This message only. Systems > GPS sets the usual.", xalign=0,
                             css_classes=["caption", "dimmed"], margin_top=4))
        pop.set_child(box)
        mb.set_popover(pop)

    def _set_loc_once(self, level):
        has = bool(self.systems.grid())
        if level != "off" and not has:
            self.toast("No GPS fix yet")
            return
        self._loc_once = None if level == "off" else level
        self.gps_toggle.set_active(level != "off")
        self.gps_toggle.set_tooltip_text({"off": "No location with this message", "grid": "Grid square with this "
                                          "message", "exact": "Exact position with this message"}[level])

    def _notify_picker(self, home, acting):
        """For the take-over / hand-back dialog: which stations to tell (all ticked),
        on hand back also home (for HF Desk), and an optional note. -> (widget, chosen)
        where chosen() -> (stations, note, to_home)."""
        mc = self.cfg["mercury"]
        me = (mc.get("mycall") or "").upper()
        sts = [c.upper() for c in mc.get("field_stations") or [] if c.upper() != me]
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        checks = {}
        if self._my_key():
            box.append(Gtk.Label(label="Tell (a signed notice, sent direct):", xalign=0, css_classes=["heading"]))
            for s in sts:
                cb = Gtk.CheckButton(label=s, active=True)
                box.append(cb)
                checks[s] = cb
            home_cb = None
            if not acting:
                home_cb = Gtk.CheckButton(label=f"{home} (a copy for HF Desk)", active=True)
                box.append(home_cb)
            if not sts and acting:
                box.append(Gtk.Label(label="No other field stations in the plan to tell.", xalign=0,
                                     css_classes=["dim-label"]))
            note = Gtk.Entry(placeholder_text="Add a note (optional), e.g. \"shack has no power, back by 18:00\"",
                             max_length=200)
            box.append(note)
        else:
            home_cb, note = None, None
            box.append(Gtk.Label(label="No station key, so nobody is told (Systems > Station key).", xalign=0,
                                 wrap=True, css_classes=["dim-label"]))

        def chosen():
            tell = [s for s, cb in checks.items() if cb.get_active()]
            return tell, (note.get_text().strip() if note else ""), bool(home_cb and home_cb.get_active())
        return box, chosen

    def _tell_home_change(self, acting, home, stations=None, note="", to_home=None):
        """Signed 'home' notice to the stations picked (direct), and on hand back a
        copy to home for HF Desk if picked. Nobody picked: the change still happens,
        just untold. Without a station key the same."""
        mc = self.cfg["mercury"]
        me = (mc.get("mycall") or "").upper()
        if stations is None:
            stations = [c.upper() for c in mc.get("field_stations") or [] if c.upper() != me]
        if to_home is None:
            to_home = not acting
        if not (stations or to_home) or not self._my_key():
            self._log(f"[home] {'taking over' if acting else 'hand back'}: nobody told")
            return
        fields = dict(home=home, acting=acting)
        if note:
            fields["note"] = note
        self._send_notice("home", stations, to_home=to_home, routes={s: "direct" for s in stations}, **fields)

    def _home_ui(self):
        sp = getattr(self, "systems", None)
        if sp and hasattr(sp, "refresh_home_row"):
            sp.refresh_home_row()
        rs = getattr(self, "radio_settings", None)
        if rs is not None and rs.is_open():
            rs.fill_home()
        self._refresh_banner()

    @staticmethod
    def _ago(hrs):
        if hrs < 1:
            return f"{max(1, int(hrs * 60))} min"
        if hrs < 48:
            return f"{int(hrs)} h"
        return f"{int(hrs // 24)} days"

    def _relay_now(self, msgs):
        mc = self.cfg["mercury"]
        log = relay.load_log(mc["incoming_dir"])
        try:
            done = relay.relay_all(msgs, mc.get("mycall", ""), mc, log,
                                   crypto_mode=mercury_crypto.settings(self.cfg)["mode"])
        except (OSError, ValueError) as e:
            self._log(f"[relay] couldn't relay: {e}")
            return
        if not done:
            return
        relay.save_log(mc["incoming_dir"], log)
        self._relay_log = log
        for m, to, path in done:
            self._ensure_peer(to)
            enc = log.get(m.get("file"), {}).get("enc_only")
            self._log(f"[relay] {m.get('callsign', '?')} -> {to}: "
                      + (f"encrypted only -- held for an encrypted link {path.name}" if enc else f"queued {path.name}"))
        tos = sorted({to for _m, to, _p in done})
        self.toast(f"Relaying {len(done)} message{'s' if len(done) != 1 else ''} to {', '.join(tos)}")
        self._mail_sig = None
        GLib.idle_add(lambda: (self._refresh_mail(), False)[1])

    def _note_shared(self, msgs, quiet):
        """Plans/PACE lists other stations shared: kept under Received in
        the Plans window until you Use or Ignore them. Never applied here."""
        import plan_share
        for x in msgs:
            body = x.get("body") or ""
            if plan_share.PLAN_MARK not in body and plan_share.PACE_MARK not in body:
                continue
            got = plan_share.detect(body)
            if not got:
                continue
            it = plan_share.note_received(got[0], got[1], x.get("callsign", ""), x["file"])
            if it and not quiet:
                what = plan_share.plan_summary(got[1]) if got[0] == "plan" else plan_share.pace_summary(got[1])
                self._log(f"[plans] {x.get('callsign', '?')} shared {what}")
                self.toast(f"{x.get('callsign', '?')} shared a {'comm plan' if got[0] == 'plan' else 'PACE list'} "
                           "-- Systems > Plans to look")

    # -- Mail menu, Check mail, outside mail (email / text via home) ------------

    def _menu_do(self, fn):
        self.mail_menu_pop.popdown()
        fn()

    def _home(self):
        mc = self.cfg["mercury"]
        return mc["peers"][0] if mc.get("peers") else "HOME"

    def _enc_held_peer(self, x):
        for peer, files in enc_hold.held(self.cfg["mercury"]).items():
            if any(p.name == x["file"] for p in files):
                return peer
        return None

    def _enc_call_again(self, x):
        mc = self.cfg["mercury"]
        peer = self._enc_held_peer(x)
        if not peer:
            self._refresh_mail()
            return
        if not self.stack.connector_running:
            self.alert("Mail isn't running", "Switch HF to MERCURY first (and Resume mail if it's paused).")
            return
        put = enc_hold.call_for(mc, peer)
        self._log(f"[crypto] calling {peer} again for an encrypted link" + ("" if put else " (already calling)"))
        self.toast(f"Calling {peer} -- it goes if the link comes up encrypted")
        self._refresh_mail()

    def _enc_send_clear(self, x):
        peer = self._enc_held_peer(x)
        if not peer:
            self._refresh_mail()
            return

        def go(rid):
            if rid != "send":
                return
            if enc_hold.send_clear(self.cfg["mercury"], x["file"]):
                self._log(f"[crypto] {x['file']} to {peer}: sent without waiting for encryption (your choice)")
                self.toast("Queued -- it goes on the next link, encrypted or not")
            self._refresh_mail()
        self.ask("Send it in the clear?",
                 f"This message was marked encrypted only. Sent now, it goes on the next link with {peer} "
                 "whether that link is encrypted or not -- anyone listening can read it.",
                 go, [("keep", "Keep waiting", None), ("send", "Send in the clear", "destructive")], default="keep")

    def check_mail(self):
        """Call home now: home sends whatever is waiting for us in that same
        session. A tiny 'poll' file is what makes the connector call."""
        mc = self.cfg["mercury"]
        if not emcon.allows(self._emcon, "mail_manual"):
            self.alert("Not at this EMCON", emcon.blocked_text(self._emcon, "mail_manual"))
            return
        if not emcon.allows(self._emcon, "mail_auto") and not self.stack.connector_running:
            home = self._home()
            if not hf_mail.queued(mc["outgoing_dir"], hf_mail.all_peers(mc)).get(home):
                hf_mail.queue_message(mc["outgoing_dir"], home, hf_mail.build_poll(mc["mycall"]))
            self.emcon_send_now()
            return
        if not self.stack.connector_running:
            self.alert("Mail isn't running", "Switch HF to MERCURY first (and Resume mail if it's paused).")
            return
        home = self._home()
        if hf_mail.queued(mc["outgoing_dir"], hf_mail.all_peers(mc)).get(home):
            self.toast(f"Already calling {home} -- your outbox has mail for it")
            return
        hf_mail.queue_message(mc["outgoing_dir"], home, hf_mail.build_poll(mc["mycall"]))
        self._log(f"[ui] check mail: calling {home}")
        self.toast(f"Calling {home} to collect mail…")
        self._refresh_mail()

    def outside_settings(self, then=None):
        st = outside_field.Store()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        key = Adw.PasswordEntryRow(title="Station key" + (" (set -- paste to replace)" if st.has_key else ""))
        lb.append(key)
        names = Adw.EntryRow(title="Contact names, comma separated")
        names.set_text(", ".join(st.contacts))
        lb.append(names)
        box.append(lb)
        mc = self.cfg["mercury"]
        body = (f"Make the key at home:  outside_mail.py key new {mc.get('mycall') or callhint.ex(mc, 'n')}\n"
                "and paste it here once. Contact names must match home's address book; "
                "addresses and numbers stay at home and never go over the air.")

        def done(rid):
            if rid != "save":
                return
            if key.get_text().strip():
                try:
                    st.set_key(key.get_text())
                except ValueError as e:
                    self.alert("That key didn't work", str(e))
                    return
                self._log("[ui] outside-mail key saved")
            st.set_contacts(names.get_text().split(","))
            self.toast("Saved")
            if then and st.has_key:
                then()
        self.ask("Email / text from the field", body, done,
                 [("cancel", "Cancel", None), ("save", "Save", "suggested")], default="save", extra=box)

    def _conv_menu(self, t):
        """Right-click / long-press on a conversation (Dec 20): an email/text one can be saved as a contact
        (an address you wrote to) or taken off your contacts; any can be deleted."""
        items = []
        if t["kind"] == "contact":
            try:
                st = outside_field.Store()
            except OSError:
                st = None
            kind = "sms" if t.get("note") == "Text" else "email"
            if st is not None and st.has_contact(t["title"]):
                items.append(("Edit contact…", lambda t=t: self.edit_contact(t["title"]), False))
                items.append(("Remove from contacts…", lambda t=t: self.remove_contact(t["title"]), False))
            elif outside_field.is_address(kind, t["title"]):
                items.append(("Save to contacts…", lambda t=t, k=kind: self.save_contact(t["title"], k), False))
        items.append(("Delete conversation…", lambda k=t["key"], n=t["title"]: self.delete_thread(k, n), True))
        return items

    def save_contact(self, address, kind):
        """Give an address you've written to a name. The name shows here now; home learns it with the next
        email/text to it (save-as), as the address book lives at home."""
        entry = Adw.EntryRow(title="Name")
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        lb.append(entry)

        def go(rid):
            if rid != "save":
                return
            name = " ".join(entry.get_text().split())
            try:
                outside_field.Store().save_alias(name, address, kind)
            except (ValueError, OSError) as e:
                self.alert("Not saved", str(e))
                return
            self._log(f"[ui] {address} saved as contact {name} (home learns it with the next "
                      f"{'text' if kind == 'sms' else 'email'})")
            self.toast(f"Saved as {name}")
            self._reopen_contact(threads.contact_key(address), name)
        self.ask(f"Save {address} as a contact?",
                 "The name shows here now. Home keeps the address book: it saves this contact when your next "
                 f"{'text' if kind == 'sms' else 'email'} to the name goes (with the address, once). Owner stations "
                 "only -- from another station home holds it for you to approve.",
                 go, [("cancel", "Cancel", None), ("save", "Save", "suggested")], default="save", extra=lb)

    def _reopen_contact(self, old_key, name):
        """After a contact's name changes, its messages move to another conversation key: redraw with the
        new names first, then follow them if that conversation was open (Dec 23: it showed 'No messages
        yet' until clicked again)."""
        try:
            threads.set_aliases(outside_field.Store().aliases)
        except OSError:
            pass
        was_open = getattr(self, "_thread", None) == old_key
        self._mail_sig = None
        self._refresh_mail()
        if was_open:
            new_key = threads.contact_key(name) if name else None
            if not new_key:                          # removed: the messages go back under the address/name
                new_key = old_key
            self.open_thread(new_key)

    def edit_contact(self, name):
        """Rename a contact on this station (Dec 23). Home keeps its own name for it (it never changes a
        contact it has), and mail to the new name still reaches it; the address is home's to change."""
        try:
            st = outside_field.Store()
        except OSError as e:
            self.alert("Can't edit", str(e))
            return
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["boxed-list"])
        entry = Adw.EntryRow(title="Name on this station", text=name)
        lb.append(entry)
        have = st.addresses(name)
        home_as = st.home_name(name)
        unknown = "kept at home -- not sent over the air"
        lb.append(Adw.ActionRow(title="Email", subtitle=have["email"] or unknown, activatable=False,
                                css_classes=["property"]))
        lb.append(Adw.ActionRow(title="Phone", subtitle=have["sms"] or unknown, activatable=False,
                                css_classes=["property"]))
        email_row = Adw.EntryRow(title="New email (optional)", text="")
        phone_row = Adw.EntryRow(title="New phone, +country code (optional)", text="",
                                 input_purpose=Gtk.InputPurpose.PHONE)
        lb.append(email_row)
        lb.append(phone_row)
        known_at_home = not st.pending(name)
        home_too = Adw.SwitchRow(title="Rename it at home too", active=known_at_home, visible=known_at_home,
                                 subtitle="Asks home; it changes after your OK on HBlinkX")
        lb.append(home_too)
        sub = (f"Home has it as '{home_as}'. " if home_as else "") + \
              "A new email or phone goes to home as a signed request, and home holds it until you approve " \
              "it on HBlinkX. Until then mail keeps going to the old one."
        lb.append(Adw.ActionRow(title="Changes", subtitle=sub, subtitle_lines=0, activatable=False))

        def go(rid):
            if rid != "save":
                return
            new = " ".join(entry.get_text().split())
            changes = []
            for kind, row in (("email", email_row), ("sms", phone_row)):
                want = row.get_text().strip()
                if not want:
                    continue
                try:
                    changes.append(outside_field.oa.norm_change(f"{kind}={want}"))
                except ValueError as e:
                    self.alert("Not changed", str(e)[0].upper() + str(e)[1:] + ".")
                    return
            try:
                st.rename_contact(name, new)
            except (ValueError, OSError) as e:
                self.alert("Not renamed", str(e))
                return
            for change in changes:
                field, _, value = change.partition("=")
                if st.pending(new):                     # home hasn't learnt this contact yet: just use the new one
                    st.save_alias(new, value, field)
                    self._log(f"[ui] {new}: {'phone' if field == 'sms' else 'email'} now {value} "
                              f"(home learns it with the next {'text' if field == 'sms' else 'email'})")
                    continue
                ask = st.home_name(new) or new          # the contact as home has it
                self.queue_outside("contact", ask, f"Change {ask}'s {'number' if field == 'sms' else 'email'} "
                                   f"to {value}.", change=change)
            if new != name and home_too.get_active() and home_too.get_visible():
                ask = st.home_name(new) or name         # home still has the old name until it approves
                if ask.lower() != new.lower():
                    self.queue_outside("contact", ask, f'Rename "{ask}" to "{new}".',
                                       change=outside_field.oa.norm_change(f"name={new}"))
            if new != name:
                self._log(f"[ui] contact {name} is now {new} on this station"
                          + (f" (home still knows it as {st.home_name(new)})" if st.home_name(new) else ""))
                self.toast(f"Renamed to {new}")
                self._reopen_contact(threads.contact_key(name), new)
        self.ask(f"Edit {name}", "", go, [("cancel", "Cancel", None), ("save", "Save", "suggested")],
                 default="save", extra=lb)

    def remove_contact(self, name):
        def go(rid):
            if rid != "remove":
                return
            try:
                st = outside_field.Store()
                addr = st.address_of(name)               # its messages go back under the address
                st.forget_contact(name)
            except OSError as e:
                self.alert("Not removed", str(e))
                return
            self._log(f"[ui] {name} taken off this station's contacts")
            self._reopen_contact(threads.contact_key(name), addr)
        self.ask(f"Remove {name} from contacts?",
                 "Off this station's list. The messages stay (delete the conversation for those), and home's "
                 "address book keeps the address -- remove it there if it should go everywhere.",
                 go, [("cancel", "Cancel", None), ("remove", "Remove", "destructive")], default="cancel")

    def delete_thread(self, key, title=None):
        """Delete an HF conversation (chat_delete.py): received messages and sent copies go aside,
        Undo for a few seconds puts them back. Unsent ones keep going unless you cancel them too."""
        import chat_delete
        mc = self.cfg["mercury"]
        stations = [d[0] for d in self.mail_dests]
        chat_delete.purge(mc)                      # deleted ones older than a week go for good
        got_in, got_sent, unsent = chat_delete.files_for(key, mc, stations)
        title = title or key.lstrip("@")
        try:
            saved = threads.is_contact(key) and outside_field.Store().has_contact(title)
        except OSError:
            saved = False
        if not (got_in or got_sent):
            if saved:                    # Dec 20: a contact with no messages left -- what Delete means here
                self.remove_contact(title)
            else:
                self.toast(f"Nothing to delete in {title}")
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        cancel = None
        if unsent:
            cancel = Gtk.CheckButton(label=f"Also cancel {len(unsent)} unsent message{'s' if len(unsent) != 1 else ''} "
                                           "(otherwise they still go out)")
            box.append(cancel)
        forget = None
        if saved:                        # otherwise the empty conversation stays in EMAIL & TEXT (Dec 20)
            forget = Gtk.CheckButton(label=f"Also remove {title} from contacts on this station", active=True)
            box.append(forget)
        n = len(got_in) + len(got_sent)

        def go():
            path, moved, kept = chat_delete.delete(key, mc, stations, cancel_unsent=bool(cancel and cancel.get_active()))
            if forget is not None and forget.get_active():
                try:
                    outside_field.Store().forget_contact(title)
                    self._log(f"[ui] {title} taken off this station's contacts")
                except OSError as e:
                    self._log(f"[ui] {title}: couldn't take it off the contacts: {e}")
            self._log(f"[ui] deleted conversation {title}: {moved} file(s)" + (f", {kept} unsent kept" if kept else ""))
            self._mail_sig = None
            if self._thread == key:
                self._thread = None
            self._refresh_mail()

            def undo():
                back = chat_delete.undo(path) if path else 0
                self._log(f"[ui] conversation {title} back ({back} file(s))")
                self._mail_sig = None
                self._refresh_mail()
            if path:
                self.toast_undo(f"{title} deleted" + (f" -- {kept} unsent still going out" if kept else ""), undo)
        self.ask(f"Delete the conversation with {title}?",
                 f"{n} message{'s' if n != 1 else ''} on this station only -- nothing is sent, and the other end "
                 "keeps its copy.", lambda rid: rid == "yes" and go(),
                 [("no", "Cancel", None), ("yes", "Delete", "destructive")], default="no",
                 extra=box if (unsent or saved) else None)

    def open_outside(self, to=None, subject=None, kind="email"):
        if not self.cfg["mercury"].get("mycall"):
            self.alert("No callsign", "Set this station up first: Systems > Station > Set up…")
            return
        st = outside_field.Store()
        if not st.has_key:
            self.outside_settings(then=lambda: self.open_outside(to, subject, kind))
            return
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        kinds = Gtk.Box(homogeneous=True)
        kinds.add_css_class("linked")
        email_b = Gtk.ToggleButton(label="Email", active=True)
        text_b = Gtk.ToggleButton(label="Text", group=email_b)
        kinds.append(email_b)
        kinds.append(text_b)
        box.append(kinds)
        if kind == "sms":
            GLib.idle_add(lambda: (text_b.set_active(True), False)[1])     # after its handlers are connected
        lb = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")
        to_row = Adw.EntryRow(title="To (contact name, or an address)")
        if to:                         # empty otherwise: a filled-in first contact read as a fixed choice (Dec 23)
            to_row.set_text(to)
        if st.contacts:
            pick = Gtk.MenuButton(icon_name="contact-new-symbolic", valign=Gtk.Align.CENTER,
                                  tooltip_text="Contacts")
            pick.add_css_class("flat")
            pop = Gtk.Popover()
            pb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            for n in st.contacts:
                b = Gtk.Button(label=n)
                b.add_css_class("flat")
                b.connect("clicked", lambda _b, n=n: (to_row.set_text(n), pop.popdown()))
                pb.append(b)
            pop.set_child(pb)
            pick.set_popover(pop)
            to_row.add_suffix(pick)
        lb.append(to_row)
        subj = Adw.EntryRow(title="Subject")
        if subject:
            subj.set_text(subject)
        lb.append(subj)
        # a real address (owner stations): goes over the air; optionally saved as a contact at home
        save_row = Adw.EntryRow(title="Save as contact (optional name)", visible=False)
        lb.append(save_row)
        has_fix = bool(self.systems.grid())
        loc_row = Adw.SwitchRow(title="Add my location", visible=has_fix,
                                subtitle="Grid square or exact position: Systems > GPS",
                                active=has_fix and (self.cfg.get("gps") or {}).get("loc_outside", "off") != "off")
        lb.append(loc_row)
        addr_note = Gtk.Label(wrap=True, xalign=0, visible=False,
                              label="Not a contact: home sends straight to this address (owner stations only; "
                                    "a few new addresses a day). The address goes over the air.")
        addr_note.add_css_class("caption")
        set_text_color(addr_note, "orange")
        box.append(lb)
        box.append(addr_note)
        tv = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, top_margin=6, bottom_margin=6,
                          left_margin=8, right_margin=8)
        sw = Gtk.ScrolledWindow(min_content_height=110, hscrollbar_policy=Gtk.PolicyType.NEVER, child=tv)
        sw.add_css_class("card")
        box.append(sw)
        count = Gtk.Label(xalign=1)
        count.add_css_class("caption")
        count.add_css_class("dimmed")
        box.append(count)

        def text():
            b = tv.get_buffer()
            return b.get_text(b.get_start_iter(), b.get_end_iter(), False)

        def update(*_a):
            is_text = text_b.get_active()
            subj.set_visible(not is_text)
            n = len(text().strip())
            count.set_label(f"{n} / {outside_field.SMS_MAX}" if is_text else f"{n} characters · keep it short")
            set_text_color(count, "red" if is_text and n > outside_field.SMS_MAX else None)
            addr = outside_field.is_address("sms" if is_text else "email", to_row.get_text())
            save_row.set_visible(addr)
            addr_note.set_visible(addr)
        tv.get_buffer().connect("changed", update)
        to_row.connect("changed", update)
        text_b.connect("toggled", update)
        update()

        def done(rid):
            if rid != "queue":
                return
            kind = "sms" if text_b.get_active() else "email"
            to = " ".join(to_row.get_text().split())
            save_as = save_row.get_text() if outside_field.is_address(kind, to) else ""
            loc = self._location_line() if loc_row.get_active() else None
            body, subject = text(), subj.get_text()

            def go(with_loc):
                if self.queue_outside(kind, to, body, subject, save_as=save_as,
                                      location=loc if with_loc else None):
                    # saved as a contact: the conversation is under that name (threads.out_name)
                    self.open_thread(threads.contact_key(" ".join(save_as.split()) or to))
            self._location_ok(bool(loc), go)
        self.ask("Email or text via home", "It goes to home over HF; home sends it on and tells you.", done,
                 [("cancel", "Cancel", None), ("queue", "Queue", "suggested")], default="queue", extra=box)

    def queue_outside(self, kind, to, body, subject="", save_as="", location=None, change=""):
        """Sign and queue an email/text request to home. True if queued."""
        if location:
            body = f"{body.rstrip()}\n\n{location}"
        mc = self.cfg["mercury"]
        if not mc.get("mycall"):
            self.alert("No callsign", "Set this station up first: Systems > Station > Set up…")
            return False
        st = outside_field.Store()
        if not st.has_key:
            self.outside_settings()
            return False
        name = to
        pend = st.pending(to) if not save_as and kind != "contact" else None
        if pend and pend[1] == kind:          # a name you saved here that home doesn't know yet (Dec 20)
            to, save_as = pend[0], name
        elif not save_as and st.home_name(to):  # renamed here, or home saved it under its own name (Dec 23)
            to = st.home_name(to)
        try:
            content, seq = st.build(mc["mycall"], kind, to, body,
                                    subject="" if kind != "email" else subject, save_as=save_as, change=change)
        except ValueError as e:
            self.alert("Not queued", str(e))
            return False
        if pend and pend[1] == kind:
            st.taught(name)
            self._log(f"[ui] {name}: this {kind} carries the address so home saves the contact")
        home = self._home()
        path = hf_mail.queue_message(mc["outgoing_dir"], home, content, mc["sent_dir"])
        try:
            hf_mail.save_sent_copy(mc["sent_dir"], path, content)
        except OSError as e:
            self._log(f"[ui] couldn't keep a copy for the message list: {e}")
        what = {"sms": "Text", "email": "Email", "contact": "Contact change"}[kind]
        self._log(f"[ui] queued outside {kind} #{seq} {'for' if kind == 'contact' else 'to'} {to} via {home}"
                  + (f" ({change})" if change else ""))
        self.toast(f"Contact change for {name} queued -- home holds it for your OK" if kind == "contact"
                   else f"{what} to {to} queued -- home sends it on")
        self._refresh_mail(scroll=True)
        return True

    def clear_mail_queue(self):
        mc = self.cfg["mercury"]
        q = hf_mail.queued(mc["outgoing_dir"], hf_mail.all_peers(mc))
        files = [p for paths in q.values() for p in paths]
        if not files:
            return

        def do_clear():
            for p in files:
                try:
                    p.unlink()
                except OSError as e:
                    self._log(f"[ui] could not delete {p}: {e}")
            hf_mail.delete_sent_copies(mc["sent_dir"], [p.name for p in files])
            self._log(f"[ui] outbox cleared ({len(files)} message(s))")
            self._refresh_mail()
        self.confirm("Clear the outbox?", f"Delete {len(files)} unsent message(s)? They won't go out.",
                     do_clear, yes="Delete", destructive=True)

    def open_mail_inbox(self):
        path = Path(self.cfg["mercury"]["incoming_dir"]).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        Gtk.FileLauncher.new(Gio.File.new_for_path(str(path))).launch(self.win, None, None, None) \
            if hasattr(Gtk, "FileLauncher") else \
            subprocess.Popen(["xdg-open", str(path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def _refresh_mail(self, scroll=False):
        mc = self.cfg["mercury"]
        merc, conn = self.stack.mercury_running, self.stack.connector_running
        self.lights["mercury"].set_color("green" if merc else "gray")
        self.lights["connector"].set_color("green" if conn else "gray")
        if not merc and not self.stack.pat_running and self.mail_link_label.get_label() not in ("OFF", "STARTING…"):
            self._set_mail_link("off", "OFF")
        if self._rxmsg_until and time.time() > self._rxmsg_until:
            self._rxmsg_until = 0.0
            self.lights["rxmsg"].set_color("gray")
        if not self._hf_busy:
            self._update_hf_selector()
        if self.stack.mail_paused and not merc:
            self.stack.mail_paused = False
        self._update_pause_button()
        self._update_mail_radio_label()

        if mercury_crypto.settings(self.cfg)["mode"] != "required":
            # encrypted-only mail never waits in the outbox unless it's riding the encrypted link up now
            # (Dec 20: queued on ENCRYPTED ONLY, then the mode went back to MIXED -- it would have gone clear)
            moved = enc_hold.secure_outbox(mc, keep=getattr(self, "_enc_released", ()))
            if moved:
                self._log(f"[crypto] encryption isn't ENCRYPTED ONLY now: {len(moved)} encrypted-only "
                          f"message{'s' if len(moved) != 1 else ''} moved from the outbox to wait for an "
                          "encrypted link")
        q = hf_mail.queued(mc["outgoing_dir"], hf_mail.all_peers(mc))
        queued_names = {p.name for paths in q.values() for p in paths}
        # held for an encrypted link (enc_hold) is still waiting -- moving between the held folder and
        # the outbox must never read as delivered (Dec 20)
        held_names = enc_hold.held_names(mc)
        queued_names |= held_names
        if self._last_queued is not None:
            for name in self._last_queued - queued_names:
                if hf_mail.mark_delivered(mc["sent_dir"], name):
                    self._log(f"[ui] HF mail delivered: {name}")
        self._last_queued = queued_names
        n = sum(len(v) for v in q.values())
        nh = len(held_names)
        self._outbox_n = n + nh
        if n or nh:
            per = ", ".join(f"{len(v)} for {k}" for k, v in q.items() if v)
            enc = f"{nh} waiting for encryption" if nh else ""
            self.mail_queue_label.set_label("Outbox: " + " · ".join(x for x in (per, enc) if x) + " ›")
            set_text_color(self.mail_queue_label, "orange")
        self.mail_queue_label.set_visible(bool(n or nh))
        self.clear_outbox_btn.set_sensitive(bool(n))

        msgs = hf_mail.inbox(mc["incoming_dir"])
        self._outside_status = outside_field.statuses(msgs)
        chat = hf_mail.conversation(mc["incoming_dir"], mc["sent_dir"], queued_names)
        enc = self.signal_log.enc_windows() if hasattr(self, "signal_log") else []
        for x in chat:
            # came in, or was delivered, during an encrypted link (signal log)
            if enc and (x.get("direction") == "in" or x.get("status") == "sent"):
                x["enc"] = signal_log.in_windows(x["time"].timestamp(), enc)
            if x.get("direction") == "out" and x.get("type") in threads.OUTSIDE_TYPES:
                x["status"] = outside_field.status_of(x, self._outside_status)
            if x.get("direction") == "out" and x.get("status") == "queued":
                x["age"] = (datetime.now() - x["time"]).total_seconds()
                if x["file"] in held_names:
                    x["held"] = True
                elif x.get("type") not in threads.OUTSIDE_TYPES and (
                        enc_hold.is_marked(x) or mercury_crypto.settings(self.cfg)["mode"] == "required"):
                    x["enc_wait"] = True          # goes out, but only on an encrypted link (Dec 20)
            elif x.get("direction") == "out" and x.get("status") == "sent" and enc_hold.is_marked(x):
                x["enc"] = True                   # marked ones are only ever released onto an encrypted link
        # redraw as messages age: hourly, or every 10 min for a direct message still waiting
        # (so "No answer? Send via home" turns up when it's due)
        rl = relay.load_log(mc["incoming_dir"])
        sig = tuple((x["file"], x["time"], x.get("status"), bool(x.get("enc")), bool(x.get("held")),
                     bool(x.get("enc_wait")),
                     int(x.get("age", 0) // (600 if x.get("to") and x.get("status") != "sent" else 3600)),
                     relay.status(rl[x["file"]], queued_names) if x["file"] in rl else "")
                    for x in chat)
        # Dec 21: a held flag isn't a chat message, so it never changes sig -- checked before the early
        # return, or it was never seen (home's flag reached the tablet and nothing showed)
        self._note_held_flags(quiet=self._mail_sig is None)
        self._enc_need_check()                    # MIXED, clear unless needed: on while something locked waits
        if sig == self._mail_sig:
            if scroll:
                self._chat_to_end()
            return
        first = self._mail_sig is None
        # what came in before, by the inbox itself: the chat shows only the last 40 both ways, so a received
        # message that scrolled out of it but is still among the inbox's 30 looked new every redraw (Dec 22:
        # November's MARSEC notices from home announced as new HF mail)
        old_in = getattr(self, "_seen_in", None) or set()
        self._seen_in = seen_after(old_in, msgs)
        self._mail_sig = sig
        home = mc["peers"][0] if mc.get("peers") else "HOME"
        self._chat_cache = (chat, home)
        try:
            _st = outside_field.Store()
            for theirs, mine in outside_field.learn_home_names(chat, _st):
                self._log(f"[ui] home saved the contact {mine} as '{theirs}': replies from {theirs} "
                          f"go to the {mine} conversation")
            for who, addr in outside_field.apply_contact_changes(chat, _st, self._outside_status):
                self._log(f"[ui] home changed {who} to {addr}")
            threads.set_aliases(_st.aliases)                     # before anything keys a conversation
        except OSError:
            pass
        self._seqs = threads.outside_seqs(chat)
        try:
            _st = outside_field.Store()
            contacts = _st.contacts
        except OSError:
            contacts = []
        self._threads = threads.build(chat, home, [d[0] for d in self.mail_dests], contacts,
                                      names=mc.get("station_names"))
        # a call ("check mail") or the held flag is never new mail: home signs its polls, and they were
        # announced and flashed as messages (Dec 21)
        new_in = new_incoming(old_in, msgs)
        self._note_shared(msgs, quiet=first)
        self._note_notices(msgs, quiet=first)
        self._relay_incoming(msgs, queued_names)
        if not first and new_in:
            self._log(f"[ui] HF mail: {hf_mail.format_inbox_line(new_in[0])}")
            self._flash_new_message()
            looking = (self.view.get_visible_child_name() == "mail" and
                       (self.mail_split.get_show_content() or not self.mail_split.get_collapsed()))
            for x in new_in:
                t = self._thread_of(x, home)
                if t != self._thread or not looking:
                    self._unread.add(t)
        self._render_thread_list()
        self._render_thread()
        self._show_compose()

    # -- one conversation per destination ----------------------------------
    #
    # Home thread: what we sent home, home's replies/forecasts, and anything
    # from a station we don't have a button for. A field station's thread:
    # what we sent "to:" it (relayed by home) and what it sent us via home.

    def _thread_of(self, x, home):
        return threads.thread_key(x, home, [d[0] for d in self.mail_dests], self._seqs)

    def _render_thread(self, scroll=True):
        if not self._chat_cache:
            return
        chat, home = self._chat_cache
        t = self._current_thread()
        self._render_chat([x for x in chat if self._thread_of(x, home) == self._thread], home,
                          t["title"] if t else self._thread)

    def _render_chat(self, chat, home, thread=None):
        lb = self.chat_list
        child = lb.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            lb.remove(child)
            child = nxt
        if not chat:
            lb.append(wrap_label(
                f"No messages with {thread} yet." if thread and thread not in (home.upper(), "HOME") else
                "No messages yet. Reports you send and replies from home show up here.", xalign=0.5))
        last_day = None
        for x in chat:
            day = x["time"].date()
            if day != last_day:
                sep = Gtk.Label(label=x["time"].strftime("%a %b %d"))
                sep.add_css_class("caption")
                sep.add_css_class("dimmed")
                sep.set_margin_top(8)
                row = Gtk.ListBoxRow(activatable=False, selectable=False, child=sep)
                lb.append(row)
                last_day = day
            lb.append(self._bubble(x, home))
        self._chat_to_end()

    def _map_share_widget(self, x):
        """A shared map marker, or a forwarded position, as a small card with SHOW ON MAP."""
        import markers
        import positions
        mp = getattr(self, "map_page", None)
        m = markers.from_message(x)
        f = markers.forwarded_from(x) if m is None else None
        if m is None and f is None:
            return None
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3,
                       css_classes=["map-shared"] + ([] if m else ["forwarded"]))
        if m:
            top = f"📍 {markers.KIND_NAME[m['kind']]} · {m['name']}"
            lines = [m["note"]] if m.get("note") else []
            lines.append(f"{m['lat']:.5f}, {m['lon']:.5f}")
            if m.get("exp"):
                lines.append("until " + time.strftime("%H:%M %a", time.localtime(m["exp"])))
        else:
            when = time.strftime("%H:%M", time.localtime(f["t"])) if f["t"] else "?"
            via = {"hf": "HF", "aprs": "APRS", "me": "GPS"}.get(f["via"], f["via"].upper() or "?")
            top = f"📍 {f['call']} at {when}"
            lines = [f"heard by {f['by']} on {via} · not live",
                     f"{f['lat']:.5f}, {f['lon']:.5f}" + (f" · ±{f['acc']:.0f} m" if f.get("acc") else "")]
        card.append(Gtk.Label(label=top, xalign=0, wrap=True, css_classes=["heading"]))
        p = m or f
        if mp is not None and mp.me:
            here = (mp.me["lat"], mp.me["lon"])
            km = positions.distance_km(here, (p["lat"], p["lon"]))
            lines.append(f"{positions.dist_text(km)} · bearing {positions.bearing_deg(here, (p['lat'], p['lon'])):03.0f}° "
                         "from you")
        for ln in lines:
            card.append(Gtk.Label(label=ln, xalign=0, wrap=True, max_width_chars=40, css_classes=["rs-note"]))
        if mp is not None:
            b = Gtk.Button(label="SHOW ON MAP", halign=Gtk.Align.START, css_classes=["pill"], margin_top=4)
            if m:
                b.connect("clicked", lambda _b, m=m: mp.show_marker(m))
            else:
                def as_marker(_b, f=f):
                    mk = markers.new("note", f"{f['call']} at {time.strftime('%H:%M', time.localtime(f['t']))}",
                                     f"forwarded by {f['by']}, not live", f["lat"], f["lon"], f["by"],
                                     24 * 3600, now=f["t"] or None)
                    mk["id"] = f"POS-{f['call']}-{int(f['t'])}"
                    mk["from"] = f["by"]
                    mp.show_marker(mk)
                b.connect("clicked", as_marker)
            card.append(b)
        return card

    def _bubble(self, x, home):
        out = x.get("direction") == "out"
        body = x.get("body", "")
        t = x["time"].strftime("%H:%M")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.add_css_class("bubble")
        who_lbl = None
        short_who = None        # Console (Dec 21): a short sender line; the full route goes in the tooltip
        foot = None             # ... and a short status under the text, where there is one
        if out and x.get("type") in threads.OUTSIDE_TYPES:
            st = x.get("status", "queued")
            box.add_css_class("queued" if st == "queued" else "out")
            what = {"email": "✉ Email", "sms": "💬 Text", "contact": "📇 Contact change"}[x["type"]]
            subj = f' · "{x["subject"]}"' if x.get("subject") else ""
            if x["type"] == "contact":
                subj = f' · {x.get("change", "")}'
            head = Gtk.Label(label=f"{what} {'for' if x['type'] == 'contact' else 'to'} {x.get('to', '?')}{subj}",
                             xalign=1, wrap=True)
            head.add_css_class("who")
            box.append(head)
            who_lbl = head
            meta = f"{t} · via {home} · " + outside_field.STATUS_TEXT.get(st, st)
            if st == "queued" and x.get("age", 0) >= 3600:
                meta = f"{t} · via {home} · ⏳ queued {hf_mail.age_text(x['age'])}"
            foot = meta.split(" · ", 2)[-1]
        elif out:
            sent = x.get("status") == "sent"
            box.add_css_class("out" if sent else "queued")
            dest = x.get("to") or home
            direct = (x.get("route") or "").lower() == "direct"
            rly = (x.get("relay") or "").upper()
            via = " · direct" if direct else f" via {rly}" if rly else f" via {home}" if x.get("to") else ""
            wait = (f"⏳ queued {hf_mail.age_text(x['age'])} -- goes out next link" if x.get("age", 0) >= 3600
                    else "⏳ queued -- goes out next link")
            if direct and not sent:
                wait = f"⏳ calling {dest} directly" + (f" ({hf_mail.age_text(x['age'])})"
                                                       if x.get("age", 0) >= 600 else "")
            if x.get("held"):                     # encrypted only, not in the outbox (enc_hold)
                wait = "held · goes only on an encrypted link"
            elif x.get("enc_wait") and not sent:
                wait = "⏳ queued -- goes on the next encrypted link"
            # the connector only drops a file from the outbox once the other end has it (Mercury ARQ)
            if not sent:
                done = wait
            elif direct:
                done = f"✓✓ delivered to {dest}"
            elif rly:
                done = f"✓ delivered to {rly} · relaying to {dest}"
            elif x.get("to"):
                done = f"✓ delivered to {home} · relaying to {dest}"
            else:
                done = "✓✓ delivered"
            meta = f"{t} · to {dest}{via} · " + done
            if x.get("held") or (x.get("enc_wait") and not sent):
                foot = None                       # the lock tag under it says it
            elif not sent:
                foot = (f"⏳ calling {dest} direct" if direct else
                        f"⏳ queued {hf_mail.age_text(x['age'])} · next link" if x.get("age", 0) >= 3600
                        else "⏳ queued · next link")
            elif direct or not (rly or x.get("to")):
                foot = "✓✓ delivered"
            else:
                foot = f"✓ at {rly or home} · relaying"
        elif outside_field.from_outside(x):
            # an email answer home relayed over HF
            box.add_css_class("in")
            rs = outside_field.reply_subject(x.get("outside-subject"))
            subj = f' · "{rs}"' if rs else ""
            who = Gtk.Label(label=f"✉ {outside_field.from_outside(x)} · email via {home}{subj}", xalign=0, wrap=True)
            who.add_css_class("who")
            box.append(who)
            who_lbl = who
            meta = t
        elif x.get("type") in ("email", "sms"):
            # a station's email/text for the outside that came to this station: standing in for home
            box.add_css_class("in")
            what = "✉ Email" if x["type"] == "email" else "💬 Text"
            subj = f' · "{x["subject"]}"' if x.get("subject") else ""
            who = Gtk.Label(label=f"{standin.who_label(x, home, self._standing_now())} · {what} to "
                                  f"{x.get('to', '?')}{subj}", xalign=0, wrap=True)
            who.add_css_class("who")
            box.append(who)
            who_lbl = who
            meta = t
            rl = getattr(self, "_relay_log", {}).get(x["file"])
            if rl and rl.get("held"):
                st = relay.status(rl, getattr(self, "_queued_names", set()))
                meta = f"{t} · " + (f"⏸ held for {rl['to']} until hand back" if st == "relaying"
                                    else f"✓ passed to {rl['to']}")
                foot = meta.split(" · ", 1)[1]
            elif standin.acting(self.cfg["mercury"]):
                meta = f"{t} · for {standin.acting(self.cfg['mercury'])} to send out"
                foot = meta.split(" · ", 1)[1]
        else:
            box.add_css_class("in")
            if x.get("type") == "reply":
                who_text = "HOME" + (f" · relayed by {x['relayed_by']}" if x.get("relayed_by") else "")
                short_who = "HOME" + (f" · via {x['relayed_by']}" if x.get("relayed_by") else "")
            else:
                who_text = standin.who_label(x, home, self._standing_now())
                short_who = standin.who_short(x, home, self._standing_now())
            who = Gtk.Label(label=who_text, xalign=0, wrap=True)
            who.add_css_class("who")
            box.append(who)
            who_lbl = who
            meta = t
            rl = getattr(self, "_relay_log", {}).get(x["file"])
            if rl:
                st = relay.status(rl, getattr(self, "_queued_names", set()))
                meta = f"{t} · " + (f"↪ relaying to {rl['to']}" if st == "relaying" else f"✓ relayed to {rl['to']}")
                foot = meta.split(" · ", 1)[1]
        att_box = None
        if notices.MARK in body:
            body = "📣 " + notices.first_line(body)
        if "OFFGRID-FILE 1" in body:
            att_box = self._attachment_widget(x, body)
            body = ""
        shared = None
        if "OFFGRID-PLAN 1" in body or "OFFGRID-PACE 1" in body:
            import plan_share
            shared = plan_share.detect(body)
            if shared:
                body = "📋 " + (plan_share.plan_summary(shared[1]) if shared[0] == "plan"
                               else plan_share.pace_summary(shared[1]))
        pin_box = self._map_share_widget(x) if (x.get("mark") or x.get("pos-of")) else None
        if att_box:
            box.append(att_box)
        elif pin_box is not None:
            box.append(pin_box)
        else:
            lbl = Gtk.Label(label=body, wrap=True, xalign=0, selectable=False, max_width_chars=42)
            lbl.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            box.append(lbl)
        if getattr(self, "_console", False):
            # Dec 21 (tablet): one short line on top -- who, then time and a lock at the right -- the text, and a
            # short status under it. The full route ("relayed by AG7JC-4 (standing in for AG7JC)", "delivered
            # to AG7JC · relaying to AG7JC-2") is the bubble's tooltip; the amber edge says encrypted.
            full = (f"{who_lbl.get_label()} · {meta}" if who_lbl is not None else
                    ("You · " if out else "") + meta)
            if who_lbl is not None:
                box.remove(who_lbl)
            top = Gtk.Box(spacing=10, css_classes=["bubble-top"])
            name = Gtk.Label(label=short_who or (who_lbl.get_label() if who_lbl is not None else
                                                  ("You" if out else "")),
                             xalign=0, hexpand=True, wrap=True, css_classes=["who"])
            top.append(name)
            right = Gtk.Box(spacing=4, valign=Gtk.Align.START)
            right.append(Gtk.Label(label=t, css_classes=["who", "bubble-time"]))
            if x.get("enc"):
                right.append(Gtk.Image(icon_name="ogc-lock-symbolic", css_classes=["bubble-lock"]))
            top.append(right)
            box.prepend(top)
            if foot:
                box.append(Gtk.Label(label=foot, xalign=1 if out else 0, wrap=True, css_classes=["bubble-foot"]))
            tip = full + (" · encrypted link" if x.get("enc") else "")
            box.set_tooltip_text(tip)
            if x.get("enc"):
                box.add_css_class("enc")
        else:
            m = Gtk.Label(label=meta + (" · ENC" if x.get("enc") else ""), xalign=1 if out else 0, wrap=True)
            m.add_css_class("meta")
            if x.get("enc"):
                m.add_css_class("enc-meta")
                m.set_tooltip_text("Came in or was delivered over an encrypted Mercury link")
            box.append(m)
        if shared and not out:
            look = Gtk.Button(label="Look…", halign=Gtk.Align.START)
            look.add_css_class("pill")
            look.connect("clicked", lambda _b: self.open_plans())
            box.append(look)
        if out and x.get("held"):
            # Dec 20: encrypted only, waiting -- say so, and offer to call again or send it in the clear
            box.add_css_class("held")
            tag = Gtk.Box(spacing=4, halign=Gtk.Align.END, css_classes=["enc-tag", "waiting"])
            tag.append(Gtk.Image.new_from_icon_name("ogc-lock-symbolic"))
            tag.append(Gtk.Label(label="WAITING FOR AN ENCRYPTED LINK"))
            box.append(tag)
            row_b = Gtk.Box(spacing=6, halign=Gtk.Align.END)
            again = Gtk.Button(label="Call again", css_classes=["pill"])
            again.connect("clicked", lambda _b, x=x: self._enc_call_again(x))
            clear = Gtk.Button(label="Send in the clear…", css_classes=["pill"])
            clear.connect("clicked", lambda _b, x=x: self._enc_send_clear(x))
            row_b.append(again)
            row_b.append(clear)
            box.append(row_b)
        elif out and x.get("enc_wait") and x.get("status") != "sent":
            # in the outbox, but it can only leave on an encrypted link: say so, so it doesn't read as clear
            box.add_css_class("enc-wait")
            tag = Gtk.Box(spacing=4, halign=Gtk.Align.END, css_classes=["enc-tag"],
                          tooltip_text="Goes out only on an encrypted Mercury link")
            tag.append(Gtk.Image.new_from_icon_name("ogc-lock-symbolic"))
            tag.append(Gtk.Label(label="GOES ENCRYPTED"))
            box.append(tag)
        if out and x.get("type") not in threads.OUTSIDE_TYPES and x.get("to") \
                and x.get("status") != "sent" and x.get("age", 0) >= 600 and not x.get("held"):
            for via in self._other_routes(x):
                vh = Gtk.Button(label=f"No answer? Send via {via} instead", halign=Gtk.Align.END)
                vh.add_css_class("pill")
                vh.connect("clicked", lambda _b, x=x, via=via: self._msg_reroute(x, via))
                box.append(vh)
        if not out and x.get("file") not in getattr(self, "_relay_log", {}) and features.on(self.cfg, "relay") \
                and relay.wants_relay(x, self.cfg["mercury"].get("mycall", "")) \
                and (x.get("relay") or "").upper() == (self.cfg["mercury"].get("mycall") or "").upper():
            rb = Gtk.Button(label=f"Asks to be relayed to {x['to']} -- relay it", halign=Gtk.Align.START)
            rb.add_css_class("pill")
            rb.connect("clicked", lambda _b, x=x: self._relay_now([x]))
            box.append(rb)
        if out and x.get("status") == "noanswer":
            again = Gtk.Button(label="Ask home again", halign=Gtk.Align.END)
            again.add_css_class("pill")
            again.add_css_class("suggested-action")
            again.connect("clicked", lambda _b, x=x: self._msg_ask_again(x))
            box.append(again)
        # long-press (tablet) or right-click (laptop): the message menu
        lp = Gtk.GestureLongPress()
        lp.connect("pressed", lambda _g, _x, _y, x=x, w=box: self._msg_menu(w, x))
        box.add_controller(lp)
        rc = Gtk.GestureClick(button=3)
        rc.connect("pressed", lambda _g, _n, _x, _y, x=x, w=box: self._msg_menu(w, x))
        box.add_controller(rc)
        holder = Gtk.Box(margin_start=10 if not out else 60, margin_end=10 if out else 60,
                         margin_top=3, margin_bottom=3)
        box.set_halign(Gtk.Align.END if out else Gtk.Align.START)
        box.set_hexpand(True)
        holder.append(box)
        return Gtk.ListBoxRow(activatable=False, selectable=False, child=holder)

    # -- the message menu: delete (undo), cancel, copy, ask home again --------

    def _msg_paths(self, x):
        mc = self.cfg["mercury"]
        if x.get("direction") == "out":
            sent = Path(mc["sent_dir"]).expanduser() / x["file"]
            q = hf_mail.outbox_path(mc["outgoing_dir"], x["file"])
            return sent, q
        return Path(mc["incoming_dir"]).expanduser() / x["file"], None

    def _msg_menu(self, widget, x):
        pop = Gtk.Popover()
        pop.set_parent(widget)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin_start=4, margin_end=4,
                      margin_top=4, margin_bottom=4)
        out = x.get("direction") == "out"
        queued = out and x.get("status") == "queued"
        items = []
        if out and x.get("type") in threads.OUTSIDE_TYPES and x.get("status") in ("noanswer", "sent", "failed"):
            items.append(("Ask home again", "mail-send-receive-symbolic", lambda: self._msg_ask_again(x)))
        if not out and outside_field.from_outside(x) not in (None, "unlisted sender"):
            name = outside_field.from_outside(x)
            items.append((f"Reply to {name}", "mail-reply-sender-symbolic",
                          lambda: self.open_outside(to=name, subject=outside_field.reply_subject(
                              x.get("outside-subject")))))
        if queued and not x.get("held") and not enc_hold.is_marked(x) and x.get("type") not in threads.OUTSIDE_TYPES \
                and mercury_crypto.armed(self.cfg):
            items.append(("Send encrypted only…", "ogc-lock-symbolic", lambda: self._msg_make_enc(x)))
        if queued:
            items.append(("Cancel sending", "process-stop-symbolic", lambda: self._msg_cancel(x)))
        items.append(("Copy text", "edit-copy-symbolic", lambda: self._msg_copy(x)))
        items.append(("Delete" + (" (and cancel)" if queued else ""), "user-trash-symbolic",
                      lambda: self._msg_delete(x)))
        for label, icon, fn in items:
            b = Gtk.Button(child=Adw.ButtonContent(icon_name=icon, label=label))
            b.add_css_class("flat")
            if label.startswith("Delete"):
                b.add_css_class("destructive-action")
            b.connect("clicked", lambda _b, fn=fn: (pop.popdown(), fn()))
            box.append(b)
        pop.set_child(box)
        pop.connect("closed", lambda p: GLib.idle_add(p.unparent))
        pop.popup()

    def _msg_make_enc(self, x):
        """A queued message, encrypted only after all (Dec 20): marked, and held for an encrypted link unless
        the station is on ENCRYPTED ONLY. Asks first if a link with its station is up -- it may be going now."""
        mc = self.cfg["mercury"]
        _p, q = self._msg_paths(x)
        if not q or not Path(q).exists():
            self.toast("It's already gone")
            self._after_change()
            return
        peer = Path(q).parent.name
        mode = mercury_crypto.settings(self.cfg)["mode"]

        def go():
            try:
                new, held = enc_hold.lock_queued(mc, q, mode, mc["sent_dir"])
            except OSError as e:
                self.alert("Not changed", str(e))
                return
            self._log(f"[crypto] {new.name} to {peer}: now encrypted only" +
                      (" -- held until a link with it is encrypted" if held else " (ENCRYPTED ONLY: it goes as it is)"))
            self.toast("Encrypted only -- it waits for an encrypted link" if held else "Encrypted only")
            self._after_change()
        busy = getattr(self, "_link_state", None) in ("connected", "calling") and \
            (getattr(self, "_link_peer", None) or "").upper() == peer.upper()
        if busy:
            self.confirm("It may be going out right now", f"Linked with {peer}: this message may already be on its "
                         "way, in the clear if the link is. Make it encrypted only anyway?", go, yes="Encrypted only")
        else:
            go()

    def _after_change(self):
        self._mail_sig = None
        self._refresh_mail()

    def _msg_delete(self, x):
        p, q = self._msg_paths(x)
        moves = hf_mail.to_trash([p] + ([q] if q else []))
        self._log(f"[ui] deleted {x['file']}" + (" (cancelled sending)" if q else ""))
        self._after_change()
        self.toast_undo("Message deleted" + (" -- it won't be sent" if q else ""),
                        lambda: (hf_mail.restore(moves), self._after_change()))

    def _msg_cancel(self, x):
        _p, q = self._msg_paths(x)
        if not q:
            self.toast("It has already gone out")
            self._after_change()
            return
        sent, _ = self._msg_paths(x)
        moves = hf_mail.to_trash([q, sent])
        self._log(f"[ui] cancelled {x['file']}")
        self._after_change()
        self.toast_undo("Cancelled -- it won't be sent", lambda: (hf_mail.restore(moves), self._after_change()))

    def _msg_copy(self, x):
        text = x.get("body", "")
        if x.get("subject"):
            text = f"{x['subject']}\n\n{text}"
        Gdk.Display.get_default().get_clipboard().set(text)
        self.toast("Copied")

    def _msg_ask_again(self, x):
        """Send the very same request again (same number, same tag): home
        answers it if it never got it, or repeats its earlier answer -- it
        never sends the email/text twice."""
        mc = self.cfg["mercury"]
        try:
            hf_mail.requeue(mc["outgoing_dir"], self._home(), mc["sent_dir"], x["file"])
        except OSError as e:
            self.alert("Couldn't ask again", str(e))
            return
        self._log(f"[ui] asking {self._home()} again about {x.get('type')} #{x.get('seq')}")
        self._after_change()
        self.toast(f"Asking {self._home()} again -- goes out next link")

    def clear_conversation(self):
        if not self._chat_cache:
            return
        chat, home = self._chat_cache
        t = self._current_thread()
        current = t["title"] if t else self._thread
        items = [x for x in chat if self._thread_of(x, home) == self._thread and x.get("status") != "queued"]
        if not items:
            self.toast("Nothing to clear (queued messages stay)")
            return

        def done(rid):
            if rid != "clear":
                return
            moves = hf_mail.to_trash([self._msg_paths(x)[0] for x in items])
            self._log(f"[ui] cleared {len(moves)} message(s) with {current}")
            self._after_change()
            self.toast_undo(f"Cleared {len(moves)} message(s)", lambda: (hf_mail.restore(moves), self._after_change()))
        self.ask(f"Clear the conversation with {current}?",
                 f"{len(items)} message(s) on this computer only. Anything still queued is kept. "
                 "You can undo, and they stay in the trash for 30 days.", done,
                 [("cancel", "Cancel", None), ("clear", "Clear", "destructive")], default="cancel")

    def _chat_to_end(self):
        def go():
            adj = self.chat_scroll.get_vadjustment()
            adj.set_value(adj.get_upper() - adj.get_page_size())
            return False
        GLib.timeout_add(60, go)
