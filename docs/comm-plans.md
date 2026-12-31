# Comm plans, PACE, templates and location

All optional. Systems > Station > **Comm plans and PACE**.

## Comm plans

A plan is a JSON file in `~/.config/offgrid-comms/plans/`: name, author,
license, source, notes, reminder minutes, "monitor the last N minutes",
its nets and its message templates. Plans come in **switched off**.

```json
{"format": "offgrid-comm-plan/1", "name": "Family check-in", "author": "AG7JC", "license": "",
 "remind_min": 15, "monitor_tail_min": 0,
 "nets": [{"name": "Evening check-in", "freq_mhz": 7.1065, "mode": "JS8",
           "windows": "daily 02:00-02:15", "groups": "@FAMILY", "notes": ""}],
 "templates": [{"name": "All OK", "text": "{call} {time}Z {grid} all OK"}]}
```

- `windows` are UTC: `thu 01:00-03:00, sat 18:00-19:00`, or `daily 12:00-12:30`.
- `mode`: JS8 and FT8 open JS8Call / WSJT-X through OTHER APPS (radio lent,
  tuned); other modes lend the radio and tune it.
- **Import…** reads a plan file (someone else's plan keeps its author and
  license); **Export…** writes one to share. Edit everything in the app.
- The Radio tab shows the next window of the plans that are on, with **Go**,
  and reminds you `remind_min` before it starts.

Plans published by others (a regional net schedule, an ARES plan) come
in through **Import…** with their own author and license -- none are
bundled with the app.

## Templates

The template button in either compose bar: Check-in, POSREP, 5 W's,
2-minute drill, plus the templates of the plans that are on. `{call}
{time} {date} {grid} {latlon} {battery}` are filled in.

## PACE

Your own ordered list (Primary, Alternate, Contingency, Emergency) in
`~/.config/offgrid-comms/pace.json`, shown on the Radio tab. A step's
button can open a conversation (a callsign or contact; empty = New
message), open an app on a frequency (`js8call 7.107`), or go to the next
net of a plan (its name).

## Sharing plans and PACE

**Share…** on a plan (or on the PACE list) in Systems > Comm plans and PACE:

- **Send over HF**: pick the stations; each gets an HF message relayed by
  home (about 2 KB for a plan of a few nets). It goes out the next time mail runs, so
  EMCON applies as for any mail. On the air it's plain: a sentence, then
  the plan as readable JSON -- no codes, no compression.
- **File…**: the plan's JSON file (plans only).

Every save in the plan editor raises the plan's **version** (v1, v2…), so
a station can tell what it gets is newer.

**Receiving.** A shared plan shows in Messages as "📋 Comm plan … v2" with
**Look…**, and waits under **Received** at the top of the Plans window.
Nothing is used by itself: **Look** shows what's in it and how it compares
with yours (new / newer / same / older), then **Use**, **Ignore** or
**Later**. Use on a plan you already have (same name) replaces it and keeps
it on or off as it was; a received PACE list replaces yours.

Not signed yet: a shared plan shows which station home relayed it from,
and nothing applies without you choosing Use. Signed sharing comes with
the FSP (docs/fsp.md).

## Location with messages

Systems > GPS: **Location in HF mail** (off / grid square / exact) and
**Location in email and texts** (off / grid square / exact + map link).
The pin in each compose bar flips it for one message. It uses the fix
OffGrid already has -- no waiting -- and without a GPS the pin is greyed out.

## Attachments (photos and small files)

📎 in a station's or home's conversation attaches a photo or a small file;
whatever is typed in the message box becomes its caption.

- Photos are shrunk before they go (Small 480 px or Medium 800 px JPEG);
  the original never leaves the computer. You see the size on the air and
  the airtime at the current link speed before anything is queued.
- Other files go as they are, gzip-compressed first when that helps (text,
  GPX, CSV, JSON). Limit: 50 KB on the air (`attachments.max_kb`).
- Above EMCON 1 it asks before sending, with the airtime.
- On the air it's plain: a sentence, then the file in base64 between
  `OFFGRID-FILE 1` and `OFFGRID-FILE END`, with name, type, size and a
  checksum. Direct or via home, like any message.
- Received files are kept in ~/.local/share/offgrid-comms/files/<STATION>/.
  Pictures show in the conversation; every file has Save...; Open is offered
  for documents only (pictures, PDF, text, GPX...), never programs or scripts.
