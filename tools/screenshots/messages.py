from datetime import datetime, timedelta
import time as _t
now = datetime.now()
def m(mins, body, d="in", typ=None):
    x = {"time": now - timedelta(minutes=mins), "body": body, "direction": d}
    if typ: x["type"] = typ
    return x
w.view.set_visible_child_name("mail")
w._threads = [
    {"key": "N0CALL", "title": "Home", "kind": "home", "note": "", "last": m(12, "Weather update: wind 20 kt from the W after 1500", "in")},
    {"key": "N0CALL-2", "title": "Truck", "kind": "station", "note": "", "last": m(6, "copy, at the trailhead 1430")},
    {"key": "N0CALL-4", "title": "Laptop", "kind": "station", "note": "", "last": m(300, "Net check-in sent")},
    {"key": "c:sam", "title": "sam", "kind": "contact", "note": "Email", "last": m(95, 'Email to sam "Made camp" sent.', "out", "email")},
    {"key": "c:casey", "title": "casey", "kind": "contact", "note": "Text", "last": m(180, "Text to casey: back Sunday", "out", "sms")},
]
w._unread = {"N0CALL-2"}
try:
    w._render_thread_list()
except Exception:
    import traceback; traceback.print_exc()
w.set_msg_band("hf")
w._thread = "N0CALL-2"
w._show_compose()
xs = [
 {"file": "m1", "time": now - timedelta(minutes=52), "direction": "out", "body": "Leaving camp now. Taking the north road, ETA 1430.", "to": "N0CALL-2", "status": "sent"},
 {"file": "m2", "time": now - timedelta(minutes=41), "direction": "in", "body": "Roger. Road is clear to the gate, then soft sand for a mile.", "from": "N0CALL-2", "callsign": "N0CALL-2"},
 {"file": "m3", "time": now - timedelta(minutes=20), "direction": "out", "body": "Copy. Water and fuel topped up. Anything you need?", "to": "N0CALL-2", "status": "sent"},
 {"file": "m4", "time": now - timedelta(minutes=6), "direction": "in", "body": "copy, at the trailhead 1430", "from": "N0CALL-2", "callsign": "N0CALL-2"},
]
def go():
    try:
        w._render_chat(xs, "N0CALL", "Truck")
    except Exception:
        import traceback; traceback.print_exc()
later(500, go)
later(2000, lambda: shot("messages"))
