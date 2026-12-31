"""Is the radio's output steady? Judged only while Set drive's tone runs (Dec 28).

The tone is one steady 1000 Hz note, so the radio's output should be steady too.
Mercury's data rises and falls by design, so this never looks at data -- only at
the tone, where a jumping power reading means something else is wrong.

Dec 28 on AG7JC-3's TX-500MP: with the AX-1 screwed onto the radio, the tone gave
3-9.5 W (20 m) and 0-8 W (40 m), reading to reading. The same tone with the AX-1,
a Packtenna or a dummy load on 35 ft of coax gave a steady 3-9.5 W, rising with
the level. The radio's power reads in 0.5 W steps (SM0), so a steady carrier reads
the same number, or one step either side.
"""
SETTLE_S = 0.7        # after keying or a level change, before readings count
MIN_SAMPLES = 8       # about 2.5 s of readings at 0.3 s
MIN_WATTS = 0.5       # below this there's nothing to judge


class Steadiness:
    def __init__(self):
        self.reset(0.0)

    def reset(self, now):
        """A new tone or a new level: start over."""
        self.since = now
        self.w = []

    def add(self, now, watts):
        if watts is None or now - self.since < SETTLE_S:
            return
        self.w.append(float(watts))

    def stats(self):
        if not self.w:
            return None
        return {"n": len(self.w), "avg": round(sum(self.w) / len(self.w), 1),
                "min": min(self.w), "max": max(self.w)}

    def verdict(self):
        """None (not enough yet), "steady" or "unsteady"."""
        s = self.stats()
        if not s or s["n"] < MIN_SAMPLES or s["avg"] < MIN_WATTS:
            return None
        spread = s["max"] - s["min"]
        if spread > max(1.5, 0.5 * s["avg"]):
            return "unsteady"
        return "steady"


UNSTEADY = ("Power unsteady -- RF may be getting back into the radio. Check the antenna setup: "
            "feedline, counterpoise, grounding.")
STEADY = "Power steady at this level."
