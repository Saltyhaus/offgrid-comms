import json, fsp, comm_plans
from datetime import datetime, timedelta, timezone
now = datetime.now(timezone.utc)
def hm(m): return (now + timedelta(minutes=m)).strftime("%H:%M")
try:
    p = fsp.validate(json.load(open("docs/fsp-example.json")))
    p["name"] = "Neighborhood Plan"
    fsp.save(p); fsp.use(fsp.load_all()[0])
    cp = {"name": "Club nets", "author": "N0CALL", "enabled": True, "remind_min": 15, "nets": [
        {"name": "Morning HF check-in", "freq_mhz": 7.078, "mode": "JS8", "windows": [{"day": "daily", "start": hm(50), "end": hm(65)}]},
        {"name": "2 m simplex", "freq_mhz": 146.52, "mode": "FM", "windows": [{"day": "daily", "start": hm(185), "end": hm(200)}]},
        {"name": "Regional 40 m", "freq_mhz": 7.2, "mode": "Voice", "windows": [{"day": "daily", "start": hm(400), "end": hm(430)}]}]}
    comm_plans.save(comm_plans.validate(cp))
    comm_plans.save_pace(comm_plans.example_pace("N0CALL"))
    w.plans_changed()
except Exception:
    import traceback; traceback.print_exc()
later(600, lambda: w.view.set_visible_child_name("plan"))
later(2500, lambda: shot("plan"))




