# Security plans (FSP) in OffGrid

A security plan says ahead of time what each alert level means: what's
happening, where to go, what to bring, check-ins, and which EMCON fits.
The family's own plan (the FSP) is one; a club or ARES group can use the
same format with its own level names. Everything is optional: with the
**Security plan** feature off (Systems > Features), none of it shows.

## Phases

1. **Built (patch 33):** the plan format, level names (presets or custom), the level
   banner, level and own status on the Radio tab, suggested EMCON, nets that
   only count from a level up, import/export by file (a USB drive works),
   feature switches.
2. **Built (patch 34):** signing -- one Ed25519 key pair per station; the
   plan carries the trusted public keys; signed USB export with a passphrase;
   first-time fingerprint check (see *Keys* below).
3. **Built (patch 35):** notices between stations over HF (direct, or via
   home once home's hf_sync relays category "notice"): level changes and
   station status ("hot zone"), each confirmed on the other end with a
   signed reply; DRILL / REAL on every notice (see *Notices* below).
4. HBlinkX Plans tab: the master copy -- edit, sign, export, print cards.

## Levels

Always three underneath (1-3). What they're called is the plan's own:

| preset  | 1          | 2          | 3          |
|---------|------------|------------|------------|
| marsec  | MARSEC 1   | MARSEC 2   | MARSEC 3   |
| ares    | Standby    | Alert      | Activated  |
| plain   | Normal     | Elevated   | High       |
| custom  | your names and colours                |

Rules, suggestions and notices use the number, so renaming never breaks
anything. On the air a notice will carry both: `LEVEL 2 (Alert)`.

Two levels per station:

- **level** -- the plan's (the family's / group's);
- **my status** -- this station's own situation on the same scale (3 = in a
  hot zone).

A change suggests the tighter of the level's `emcon` and the status's
`my_emcon`; nothing switches by itself. Raising is offered whenever the plan
wants more than you have; lowering only when the change was a step down.
EMCON names can be renamed per plan (`emcon_names`); what each EMCON level
stops transmitting is fixed in the code.

The banner (under the status line) shows while the level or your status is
above 1, or in a drill; the level name is always written out (the Night
theme is all red). Tap it for that level's message.

## The file

JSON, `~/.config/offgrid-comms/fsp/<name>.json`, mode 600 in a 700 folder:
it holds private details (places, people, phone numbers) and never goes on
the air. Example with made-up details: [fsp-example.json](fsp-example.json).

```json
{
 "format": "offgrid-fsp/1",
 "name": "Family Security Plan", "version": 1, "author": "N0CALL",
 "scale": {"preset": "marsec", "title": "Family MARSEC"},
 "levels": [
  {"n": 1, "name": "(from the preset)", "color": "green", "meaning": "Normal",
   "what": "", "where": "", "comms": "", "checkins": "", "rally": "",
   "bring": [], "measures": [], "emcon": 1, "my_emcon": 1},
  {"n": 2, "...": "..."}, {"n": 3, "...": "..."}
 ],
 "emcon_names": ["Routine", "Essential", "Silence", "Blackout"],
 "rally": [{"id": "rally1", "name": "Home", "who": "", "details": ""}],
 "contacts": [{"name": "", "role": "", "phone": "", "radio": "", "notes": ""}],
 "nets": [{"name": "", "freq_mhz": 7.2, "mode": "Voice",
           "windows": "daily 15:00-15:30", "min_level": 2}],
 "remind_min": 15,
 "plans": ["Club nets"]
}
```

- `color`: green, blue, amber, orange, red, purple, gray.
- `nets` use the comm-plan format; `min_level` 2 or 3 = only once the level
  is up (comm plans' nets take it too: Plans > Edit > When).
- `plans`: the comm plans it goes with, by name (for the reader; switch them
  on in Plans).

## Separate on purpose

- **MARSEC and EMCON** move separately; a plan only suggests.
- **An SOS never changes the level.** It keeps its own path in HBlinkX.
- **A hot zone is not an SOS**: it's a station's status.
- Position stays a choice: above EMCON 1 OffGrid asks before attaching one.

## Keys (phase 2)

- **Station key:** made on each computer the first time it's needed,
  `~/.config/offgrid-comms/keys/station.key` (600). Systems > Station key
  shows its six fingerprint words, copies it, or saves `CALL.pub` for a USB
  stick. The private part never leaves the computer.
- **Keys in the plan:** Plans > Look > Keys… -- *Add this station* on the
  master's computer (role master), then each other station from its `.pub`
  (alternate or station). Each change is a new plan version. Removing a key
  (a lost computer) takes effect wherever that version is used.
- **Export:** signed as this station, locked with a passphrase (8+
  characters; AES-256-GCM, scrypt). Saved as `.fsp`. A locked file is
  only for drives and disks, never the air.
- **Import:** a locked file asks for the passphrase. Then:
  - *Verified* -- signed by a key you trust as master/alternate: **Use**.
    Using it also trusts every key in its list.
  - *Doesn't know this key yet* -- **Check the key…**: compare the six
    words with that station's Systems > Station key, once. Then it's verified.
  - *Key changed* -- that callsign's key isn't the one you trusted: warning,
    check the words before anything else.
  - *Station key* / *not signed* -- **Use anyway** only for a file you got by
    hand.
  - Changed after signing -- refused.
- Needs `python3-cryptography` (part of Ubuntu; `sudo apt install
  python3-cryptography` if not).

## Notices (phase 3)

An ordinary HF report, category `notice`, one per station (direct when
that station is set to Direct, else via home) plus, if chosen, one to home
for HF Desk. Plain and readable; the signature only proves who sent it.

```
REAL: Family MARSEC 2 (Heightened) -- set by AG7JC-2. Red flag warning
OFFGRID-NOTICE 1
{"v":1,"kind":"level","from":"AG7JC-2","seq":1,"t":1795285113,"plan":"...","pv":3,"drill":false,"role":"master","level":2}
OFFGRID-SIG <Ed25519 signature, base64>
```

- kinds: `level` (the plan's level), `status` (this station's own, with
  `recommend`: "hold" or a level, optional `grid`), `checkin` (`status`,
  optional `help`: true, `grid`), `home` (`home`: the callsign, `acting`:
  true when a station starts answering as home, false when it hands back --
  see relay.md), `reply` (`answer`: accepted / holding / seen, `ref` = the
  notice's `FROM#seq`, `about`). An OK check-in and a home notice need no
  answer.
- "set by" when the sender's key is master/alternate in the plan, else
  "proposed by". Each receiver decides: **Accept** / **Hold** (level),
  **Seen** / **Go to level N** (status), or **Not now** (stays waiting on the
  banner). An answer goes back as a signed reply.
- Trust: verified (master/alternate key) or station key -- answers allowed;
  an unknown, changed or unsigned notice is shown as UNVERIFIED, can still be
  accepted "anyway", and gets no reply.
- Replays: each station numbers its notices; one not newer than the last
  verified one from that station is set aside.
- Never in a notice: addresses or places. A grid square only when you switch
  it on.
- Plan tab > Security plan > Notices: Send… / Open (history and answers).
  Changing level or status by hand offers "Tell others…".
- The banner lists other stations' statuses above 1 ("AG7JC-3: MARSEC 3",
  "?" if unverified) and how many notices wait for you; tap it to answer.
- Stored in `~/.config/offgrid-comms/notices/notices.json` (600).

**Home (HBlinkX / hf_sync) still to do:** relay category `notice` reports
addressed to another station unchanged (like `plan`), and show only the
first line on HF Desk (never the JSON or signature).

## The rest of the template (patch 37, all optional)

Added so the plan file can hold the whole FSP and HBlinkX can print it
from the data. A file without them is unchanged.

| field | what | in OffGrid |
|---|---|---|
| `levels[].triggers` | what sets the level off | level screen "Set off by" |
| `levels[].checkin_min` | minutes between check-ins at that level (0 = none) | `fsp.checkin_minutes()` -- use it, don't parse `checkins` text; it falls back to the wording ("every 4 hours", "hourly") when the number is 0 |
| `levels[].family`, `levels[].operator` | lists: what the family does / what operators do | level screen |
| `how_heard`, `lowering` | how a change reaches the family; what to say when lowering | Reference; level 1 screen |
| `pace` | P/A/C/E steps (`level`, `title`, `note`, as comm-plan PACE) | level 2-3 screen, Reference |
| `phases` | `[{name, about, items[], from_level}]` -- Muster / Sustain / Support | **Checklists…** (ticked per station, cleared when the level goes back to 1) |
| `standing_orders` | `[{text, rule}]`, rule `battery_below` {value, suggest_emcon} / `home_silent_min` {value} / `note` | battery rule **acts**: below the value and not charging, it suggests that EMCON once per drop; the others are shown |
| `caches` | `[{where, what, checked: YYYY-MM-DD}]` | Reference; "not checked in a year" |
| `kit` | `{name, about, from_level, order[], items[{item, does, notes}]}` | stand-up order in Checklists; items in Reference |
| `disaster` | `{enter[], who, script, marine, ends}` | Reference (the switch itself is still to be built) |
| `drills` | `[{every, what, last}]` | Reference |

The Get Together card is not in the plan: HBlinkX keeps it
(`hblinkx-wallet-card/1`); its phone numbers and rally steps should match
the plan's contacts and rally points.

## Check-ins, drill reports, plan versions (patch 43)

- **Check in** (Plan tab > Security plan): one tap sends a signed
  `checkin` ("AG7JC-4 checked in · OK") to the stations and home; **…**
  adds a note, a grid square, your status, or **Need help**. The row shows
  when the next one is due: every `levels[].checkin_min` minutes from the
  last check-in or level change. When one is due OffGrid asks (Check in · OK
  / Need help… / In 15 min); nothing goes out by itself. A help check-in is put in front of
  every receiver and shows "NEEDS HELP" on the banner for a day.
- **Drill report**: Notices > Open > a notice you sent > **Report** -- who
  answered what and how long it took, and who hasn't answered yet.
  `notices.report()` / `report_text()`.
- **Plan version**: every notice carries the plan's name and version. A
  station on an older version is pointed out in Notices ("their plan v2,
  yours v3"): export the plan to it again. `notices.plan_versions()` /
  `plan_behind()`.
- **Mercury versions**: Systems > Mercury warns when the other end runs a
  version this one can't connect to (1.9.25 doesn't talk to 1.9.24 or
  older), and so does a toast when Mercury's log says a call failed for that
  reason.

## More than one plan (patch 65)

A station can hold several plans -- the family plan, an ARES activation, a
vessel security plan -- and one is active at a time (Plan tab > Plan, or
Plans > Make active).

- **Each plan keeps its own level.** `fsp_state.json` has the active plan's
  level in `level` and the others' in `levels: {plan_id: {level, level_by,
  level_at}}`. Switching (`fsp.switch_active`) puts the old plan's level
  away and brings the new one's back. Your own status, the drill switch and
  check-ins stay: they're about you, not the plan.
- **A raised plan is never hidden.** The status line shows
  "⚑ Family MARSEC: MARSEC 3" for any other plan above level 1, and the Plan
  row says "Also raised: …".
- **Notices go to the plan they name.** A level notice whose `plan` matches
  one of your other plans offers *Accept for <plan>* (that plan's level
  changes, the active one doesn't) or *Switch to <plan> and accept*. A
  notice for a plan you don't have still matches levels by number, as before.

HBlinkX: keep sending the plan's name in each notice's `plan` field -- it's
what routes a notice to the right plan on the stations.
