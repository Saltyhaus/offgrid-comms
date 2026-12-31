# Where things are (patch 50)

Four tabs:

| tab | what's on it |
|---|---|
| **Messages** | **HF \| VHF** switch. HF: home, your stations, email/text. VHF: APRS chat and Heard |
| **Radio** | dial and mail buttons, rig and frequency, the **HF** switch (OFF / MERCURY / RETICULUM / OTHER APPS), the **VHF** switch (OFF / APRS / MESH) with the TNC, other apps, signal to home, Mesh (MeshChatX, network status), and -- behind "Show Reticulum-on-HF details" -- modem73 mode, link readouts, HF heard list |
| **Plan** | security plan level and your status, drill, check in, notices, **EMCON**, the comm plan and next net, PACE |
| **Systems** | a list that opens pages: Station (incl. Set up… and Make a kit…) · Radios and TNCs · APRS · Home and relay · GPS and clock · Look · Features · Status and updates ("⚠ packages missing / update waiting" shows on the list) |

The line under the title bar: `HF: Listening · 40m · VHF: APRS 144.390` (tap:
Radio) and on the right `EMCON 1 · Family MARSEC 1` (tap: Plan).

**Systems > Features > Preset**: Basic (HF mail only), Field (plus plan,
comm plans, attachments, direct, relay, email/text, VHF), Everything. The
switches below still say exactly what's on; changing one makes it Custom.
New switch: **VHF / APRS** (the VHF switch, Messages > VHF).

Code: gtk_app.py keeps the window, status line, dialogs, log and polling;
the tabs live in page_messages.py, page_radio.py, page_plan.py and
page_vhf.py (mixins of the same window), helpers in ui_common.py.
