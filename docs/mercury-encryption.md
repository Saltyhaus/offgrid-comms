# Mercury encryption in OffGrid

Mercury 1.9.27 and later can encrypt an ARQ session (Noise_KK_25519_ChaChaPoly_SHA256). In OffGrid it is
**off by default** and only ever on when you turn it on. HF Contact never uses it: it hangs up on
an encrypted link.

## When it may be used

- **Amateur radio:** encrypted messages are not allowed (47 CFR 97.113(a)(4)), with these exceptions:
  - an emergency, when it's needed for the immediate safety of life or property and normal
    communications aren't available (97.403);
  - testing that puts nothing on the air (see [Testing](#testing)).
- **Other licences** may allow it. Check yours.
- **What stays in the clear:** callsigns and Mercury's frame headers, always, so station
  identification still works. Only the data inside the session is encrypted.

Turning it on in OffGrid shows this as a confirmation every time.

## The setting

Radio settings › **ENCRYPTION (MERCURY)**:

| Switch | Mercury's `[crypto] mode` | What it does |
|---|---|---|
| **OFF** (default) | `off` | Nothing changes: on the air and to the connector, byte for byte what 1.9.26 sent |
| **MIXED** | `optional` | Encrypted with stations you share keys with (and that have it on), in the clear with the rest |
| **ENCRYPTED ONLY** | `required` | Never in the clear: a station without keys can't reach you, and you can't reach it |

Both use the same keys; the difference is only what happens with a station you don't share keys with.

**How long it stays on:**
- **UNTIL HF STOPS** (default): it goes back to OFF by itself when Mercury stops. It also goes
  back to OFF if OffGrid starts and finds it still on.
- **ANY TIME:** it stays on until you turn it off.

OffGrid writes `mode`, `key_file` and `peers_dir` into the mercury.ini Mercury reads, every time it
starts Mercury. Mercury looks in this order: `-C`, the working folder, `~/.config/mercury`,
`/etc/mercury`. A change made while Mercury runs offers **Restart Mercury**.

**Mercury won't start when:**
- encryption is on and this station has no key;
- encryption is on and this Mercury was built without libsodium;
- encryption is OFF here but mercury.ini says otherwise and OffGrid couldn't overwrite it.

**If a link comes up ENCRYPTED while the setting is OFF**, mercury.ini was changed outside OffGrid.
HF stops and an alert says why.

**Never shared:** `[crypto]` is never carried in shared settings or a station kit's settings. Each
station decides for itself.

## Keys

These are Mercury's own keys (X25519), separate from the station's signing key.

```
~/.config/offgrid-comms/keys/mercury/station.key        32 raw bytes, private, mode 600
~/.config/offgrid-comms/keys/mercury/peers/<CALL>.pub   32 raw bytes, one per station you trust
```

- **The same format as Mercury's own tools:** `mercury-keygen new` / `mercury-keygen fp`.
  A `<CALL>.pub` from OffGrid works as is in any Mercury's `peers_dir`, the shack's included.
- **The fingerprint** is Mercury's: the first 8 bytes of SHA-256 of the public key, in hex. OffGrid
  shows it in groups of four (`212d 6687 d3a6 47d1`), and Mercury logs it without spaces
  (`peer key fingerprint 212d6687d3a647d1`) when a link authenticates.
- **Making a key:** Radio settings › Encryption › **Make key**. **New key…** keeps the old one as
  `station.key.old-<time>`.
- **Giving yours out:** **Save my key…** writes `<CALL>.pub`, for USB. Station kits carry it too.
- **Trusting another station:** **Add a station's key…** reads a `<CALL>.pub` and shows its
  fingerprint. Compare it with that station by voice or in person before you trust it.
- **Station kits** (`mercury_keys` in the kit) carry the public key of the station that made the
  kit, plus every station it trusts. A new station takes them on with the rest of the kit, after
  home's six words were compared. Never its own call, and never a private key.
- **Backups:** the private key goes into the station backup, locked with its passphrase, like the
  signing key. A restore puts it back with mode 600.

## How it shows

| Where | Encryption on, no link | Encrypted link | Link went in the clear |
|---|---|---|---|
| Status bar LCD, beside RX/TX | `ENC` (dim amber) | `ENC` (lit amber) | `CLEAR` (lit green) |
| Rig screen tags, after RX/TX | `ENC` (dim) | `ENC` (lit amber) | `CLEAR` (lit green, like RX) |
| Rig screen line | `MERCURY LISTENING` | `MERCURY LINK AG7JC · ENCRYPTED`, in amber | `MERCURY LINK AG7JC · CLEAR` (gray) |
| HF mail link line | | `CONNECTED AG7JC-2 ↔ AG7JC · ENC` | `… · CLEAR` |
| Signal log record | | `"encrypted": true` | `"encrypted": false` |

- **Amber for encrypted:** a "know this is on" state. **Green for clear:** the normal, readable state,
  like RX. CLEAR only shows in MIXED (ENCRYPTED ONLY refuses instead of going clear).
- **The tooltip** names the key the link used: Mercury logs `Session encrypted; peer key fingerprint
  <16 hex>`, and OffGrid matches it to the station it belongs to.
- **Refusals are said in words** (a toast and the HF log), from Mercury's own lines:
  - `Not answering AG7JC-3: encryption is required and there is no key for that station` →
    "AG7JC-3 called and wasn't answered: ENCRYPTED ONLY, and there's no key for it here."
  - `Not calling …`, `Ending the session: encryption is required …` → the same idea, outgoing.
  - `handshake failed: wrong key, tampered or replayed` → "the keys don't match; compare fingerprints".
- **Nothing shows when it's OFF.**
- **Where the words come from:** Mercury's own lines, `ENCRYPTED LINK` / `UNENCRYPTED LINK` after
  `CONNECTED`, and `ENCRYPTION READY` / `DISABLED`. The connector passes them through to its log.

## The record afterwards

Every contact in the signal log (`~/.local/share/offgrid-comms/signals.jsonl`) made while encryption
was on says `"encrypted": true` or `false`, with its start time `t` and length `dur`. From that:

- **Messages:** a message that came in, or was confirmed delivered, during an encrypted link says
  **ENC · came over an encrypted link** (or **delivered over an encrypted link**) under it, in amber.
  The test: the mail file's time (when OffGrid saw it) falls in an encrypted link's
  `t … t + dur`, plus 2 minutes, since OffGrid notices a file a little after the bytes arrive.
- **HF map card:** a station whose position came in during an encrypted link says `12m · ENC`
  in its HEARD column.
- **Systems › Signal history:** the last contact ends `· ENC`, and each band's line counts
  `N encrypted`.

So afterwards you can show which traffic went encrypted and when: for an emergency under 97.403,
or a test.

## Building Mercury with it

Encryption needs Mercury built with **libsodium**:
- **The updater** (Systems › Status and updates › Mercury) now installs `libsodium-dev` and builds
  with it, and the build log says "with encryption built in". With the setting OFF, Mercury behaves
  exactly as before.
- **By hand:** `sudo apt install libsodium-dev`, then `make clean && make` in the Mercury source.
  Check with `ldd ./mercury | grep sodium`.
- **Leaving it out:** `make ARQ_CRYPTO=0` builds Mercury with no encryption at all. It then refuses
  to start with any mode but off.

## Testing

**No RF at all.** Mercury's integration test runs two real Mercury processes through its channel
simulator over FIFOs:

```
cd mercury/tests/integration && go test -run TestMercuryARQEncrypted -v
```

The same session was run with keys and mercury.ini files made by OffGrid's `mercury_crypto.py`:
- `CONNECTED TESTA TESTB 2300`, then `ENCRYPTED LINK`, on both sides;
- each side logged the other's fingerprint, matching what OffGrid shows;
- 570 bytes arrived intact.

**On one computer with real audio:** `mercury/utils/loopsim` runs two Mercurys through the ALSA
loopback (`sudo modprobe snd-aloop`).

**With radios:** two stations into dummy loads at low power, side by side.

## The shack (home's Mercury, not run by OffGrid)

Only if home should take part:

1. Rebuild with libsodium:
   ```
   sudo apt install libsodium-dev
   cd ~/mercury && make clean && make
   ```
2. Make home's key:
   ```
   make -C utils mercury_keygen
   ./utils/mercury_keygen new AG7JC /etc/mercury
   ```
   It writes `station.key` (600) and `AG7JC.pub`, and prints the fingerprint.
3. Put each field station's `<CALL>.pub` in `/etc/mercury/peers/`.
4. In home's mercury.ini:
   ```
   [crypto]
   mode = optional          ; or required, or off
   key_file = /etc/mercury/station.key
   peers_dir = /etc/mercury/peers
   ```
5. Restart `mercury.service`.
6. Give `AG7JC.pub` to the field stations (**Add a station's key…**), or put it in their next kit.

## For HBlinkX

- **Same words and colours** as the table above: `ENC` amber (and the link line amber), `CLEAR` green
  like RX, nothing when off. The switch reads **OFF / MIXED / ENCRYPTED ONLY**.
- **Refusals and the key used:** the same Mercury log lines as above, in the same plain words.
- **Show home's own state** from home's Mercury: `ENCRYPTION READY` / `DISABLED` after `REGISTERED`
  (only when `[crypto]` is on).
- **Show each link's state** from `ENCRYPTED LINK` / `UNENCRYPTED LINK` in the connector's log.
- **HF Desk:** a session that was encrypted gets an `ENC` tag in the history, and the peer's
  fingerprint from Mercury's log (`peer key fingerprint …`).
- **Keys page (read-only):** home's fingerprint and the stations in `peers_dir` with theirs, so
  they can be compared by voice.
- **The record afterwards (same rule as OffGrid):** HBlinkX sees the connector's log, so it can keep
  `encrypted` with each session (start, end, peer), and then:
  - **HF Desk history:** an amber **ENC** chip on each message that came in or went out during an
    encrypted session (the message's time inside the session, plus 2 minutes);
  - **map:** an HF station whose last position came that way gets `ENC` beside its age;
  - **a per-station count:** "12 contacts · 3 encrypted", with the times, for a 97.403 record.
- **Never send keys over the air.** Public keys travel by USB or in kits, like the kits themselves.
