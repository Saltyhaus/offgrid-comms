# First-run setup and station kits

## First-run setup

A new computer (no `mercury.mycall` yet) opens **Set up OffGrid** by itself.
Systems > Station > **Set up…** runs it again any time; nothing changes
until **Finish**.

| page | what |
|---|---|
| Welcome | **Import a station kit…** (below), or Next to set up by hand |
| Callsign | this station, with its SSID (`AG7JC-5`) -> `mercury.mycall`; the base call -> `callsign` |
| Home | home's callsign and a name for it -> `mercury.peers` |
| Radio | which radio; **Radio profiles…** and **TNCs…** for ports and rig control |
| Plan | home's plan from the kit · home's `.fsp` file · **Start my own** (MARSEC, ARES-style, Plain, or three names of your own) · none |
| Features | Basic / Field / Everything (Systems > Features later) |
| Done | a summary, this station's key as six words, **Save the .pub file…** to give home |

Finish saves, logs `[setup]` lines, and restarts OffGrid. A plan that
didn't import (locked with no passphrase, or not signed by a trusted key)
doesn't stop the rest; the closing box says what to finish in Plans.

"Start my own" makes this station the plan's master (its key goes in the
plan), so it can sign and send the plan on to the others.

## Station kit

One file home exports that fills in most of the setup:

    offgrid-station-kit/1   (JSON, <HOME>-station-kit.ogkit)

| part | |
|---|---|
| `home` | `{call, name, key}` -- key is the `.pub` line, `offgrid-key:CALL:<base64>`; must match `call` |
| `stations` | `[{call, name}]` -- the field stations; become `mercury.field_stations` and their names |
| `plan` | optional: the `.fsp` file's text as exported -- signed by home, locked with a passphrase |
| `comm_plans` | optional: `[offgrid-comm-plan/1]` |
| `settings` | optional: an `offgrid-settings/1` document (see settings.md); its `stations` part is ignored -- the kit's own list wins |

Importing shows home's key as six words. Compare them with home's
(HBlinkX: Plans > Security plan > Keys; OffGrid: Systems > Station key) and
tap **Same words** -- home's key is then trusted as master, so the plan
imports as *verified*. A kit that isn't trusted can't be used.

Nothing in a kit is readable private data: keys are public and the plan
stays locked. Still, it goes **by USB or a file share, never over the
air**, and the passphrase is told separately.

### Making one

- **HBlinkX:** Export station kit.
- **OffGrid:** Systems > Station > **Make a kit…** -- this station as home,
  its field stations, the active plan (locked with a passphrase you type),
  comm plans, and the settings parts you tick. Never ports, sound cards,
  Bluetooth addresses, callsign, passwords or private keys.

### In code

```python
import station_kit as sk
kit = sk.build(home_call, home_pub, [(call, name), ...], plan_text=fsp_file_text,
               comm_plan_list=[...], settings=settings_doc, home_name="Shack")
open(sk.file_name(kit), "w").write(sk.dumps(kit))

k = sk.loads(text)            # raises sk.Bad
sk.describe(k); sk.home_words(k)
sk.trust_home(k)              # after the words were compared
sk.apply(k, cfg, my_call)     # -> (changed config keys, notes)
sk.apply_plan(k, passphrase, my_call, my_pub)   # NeedPassphrase / ValueError
```
