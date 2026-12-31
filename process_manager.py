"""
OffGrid Comms - subprocess lifecycle for rigctld, modem73, and MeshChatX.

Ordering matters (learned the hard way getting the anchor/hamshack stable):
rigctld and modem73 need to be up and listening BEFORE MeshChatX starts, so
that when MeshChatX's embedded Reticulum instance reads the Modem73Interface
block from ~/.reticulum/config, modem73's KISS port is already there to
connect to. Use start_all() rather than starting things in your own order.

Each managed process's stdout/stderr is captured line-by-line into a bounded
deque that the UI can poll -- see LogBuffer.
"""

import json
import os
import shutil
import socket
import re
import subprocess
import threading
import time
from collections import deque
from pathlib import Path

import radio_devices
import standin


RIG_OPEN_MAX_S = 60.0    # Mercury may take this long to connect to rigctld for PTT on a slow radio


def mercury_opening_rig(lines):
    """True while Mercury's log says it's connecting to rig control for PTT and hasn't finished."""
    at = max((i for i, ln in enumerate(lines) if "Initializing PTT" in ln), default=None)
    return at is not None and not any("PTT method:" in ln for ln in lines[at:])


class LogBuffer:
    def __init__(self, maxlen=500):
        self._lines = deque(maxlen=maxlen)
        self._lock = threading.Lock()

        self._total = 0  # lines ever appended (the deque drops old ones)

    def append(self, line):
        with self._lock:
            self._lines.append(line.rstrip("\r\n"))
            self._total += 1

    def snapshot(self):
        with self._lock:
            return list(self._lines)

    def since(self, seen):
        """(total, lines appended after the first `seen`) -- keeps working
        after the buffer has wrapped, unlike slicing snapshot()."""
        with self._lock:
            new = self._total - seen
            lines = list(self._lines)
            return self._total, (lines[-new:] if 0 < new <= len(lines) else
                                 lines if new > 0 else [])


class SleepInhibitor:
    """Holds a systemd-logind "block" inhibitor for sleep + idle while an
    HF modem is running, so automatic suspend can't cut a transmission or
    an ARQ session off halfway. It's just a `systemd-inhibit ... sleep
    infinity` child process: releasing it (or the app dying) drops the
    inhibitor. Closing a laptop lid still suspends -- logind ignores
    inhibitors for the lid switch by default (LidSwitchIgnoreInhibited)."""

    def __init__(self):
        self._proc = None

    @property
    def active(self):
        return self._proc is not None and self._proc.poll() is None

    def acquire(self, why):
        if self.active:
            return True, "already held"
        exe = shutil.which("systemd-inhibit")
        if not exe:
            return False, "systemd-inhibit not found"
        try:
            self._proc = subprocess.Popen(
                [exe, "--what=sleep:idle", "--who=OffGrid Comms", f"--why={why}",
                 "--mode=block", "sleep", "infinity"],
                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        except OSError as e:
            return False, str(e)
        time.sleep(0.3)
        if self._proc.poll() is not None:
            err = (self._proc.stderr.read() or "").strip()
            self._proc = None
            return False, err or "systemd-inhibit exited"
        return True, "held"

    def release(self):
        if self.active:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self._proc.kill()
        self._proc = None


class QuietStartup:
    """MeshChatX prints ~30 lines every time it starts, and it restarts with rnsd on every
    APRS <-> MESH switch (Dec 17). Keep the log to what matters: its INFO and startup lines
    dropped, 'ready' once it's up, each warning or error once per OffGrid session (they repeat
    word for word every start), and everything from a traceback on."""

    NOISE = ("INFO:", "Startup stage:", "Starting web server", "======== Running on", "(Press CTRL+C",
             "HTTPS enabled", "MESHCHAT_MEMORY", "Setting up Identity Context", "Aggressively cleaning",
             "Identity Context for", "Deferred setup", "Reticulum Identity <", "Received signal 15")
    KEEP_INFO = ("[Error]", "[Critical]", "Traceback")

    def __init__(self, name):
        self.name, self.seen, self.tb = name, set(), False

    def started(self):
        self.tb = False

    def __call__(self, line):
        """-> the line to log, or None."""
        s = line.strip()
        if not s:
            return None
        if self.tb or s.startswith("Traceback"):
            self.tb = True
            return line
        if s == "Network stack ready":
            return f"[offgrid-comms] {self.name} ready"
        if any(s.startswith(n) for n in self.NOISE) and not any(k in s for k in self.KEEP_INFO):
            return None
        key = re.sub(r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d", "", s.replace(" (deferred)", ""))
        key = re.sub(r"total_bytes=\d+", "", key)
        if key in self.seen:
            return None
        self.seen.add(key)
        return line


MESHCHATX_QUIET = QuietStartup("meshchatx")       # one for the session: a warning shows once, not every start


class RepeatsOnce(QuietStartup):
    """rnsd: an interface that can't come up says so every few seconds, for as long as rnsd runs (Dec 21 on
    -2: ~1000 lines in an hour -- 'No multicast echoes received on wlo1' and the TNC's KISS port missing).
    Each message once per OffGrid session, marked so it's clear the rest were held back."""
    NOISE = ()

    def __call__(self, line):
        out = super().__call__(line)
        if out is None or self.tb:
            return out
        return out.rstrip("\n") + "  (repeats hidden)"


RNSD_QUIET = RepeatsOnce("rnsd")


def serial_denied_why(dev):
    """Why this user can't open a serial port, in words (Dec 30: a new Ubuntu user isn't in dialout)."""
    import grp
    import pwd
    try:
        group = grp.getgrgid(os.stat(dev).st_gid).gr_name
    except (OSError, KeyError):
        group = "dialout"
    try:
        mine = {grp.getgrgid(g).gr_name for g in os.getgroups()}
    except KeyError:
        mine = set()
    try:
        listed = pwd.getpwuid(os.getuid()).pw_name in grp.getgrnam(group).gr_mem
    except KeyError:
        listed = False
    if group in mine:
        return f"something else may have it open, or its permissions changed (ls -l {dev})"
    if listed:
        return f"you were added to {group}, but it only counts from the next login: log out and back in"
    return f"your user isn't in the {group} group: sudo usermod -aG {group} $USER, then log out and back in"


def stale_rigctlds(device, tcp_port, keep=None, proc_dir="/proc"):
    """pids of this user's rigctld processes using `device` (-r) or `tcp_port` (-t), except `keep`."""
    out = []
    try:
        names = os.listdir(proc_dir)
    except OSError:
        return out
    me = os.getuid()
    for n in names:
        if not n.isdigit() or int(n) == keep:
            continue
        d = os.path.join(proc_dir, n)
        try:
            if os.stat(d).st_uid != me:
                continue
            with open(os.path.join(d, "cmdline"), "rb") as f:
                argv = [a.decode("utf-8", "replace") for a in f.read().split(b"\0") if a]
        except OSError:
            continue
        if not argv or os.path.basename(argv[0]) != "rigctld":
            continue
        def opt(flag, long):
            for i, a in enumerate(argv):
                if a == flag and i + 1 < len(argv):
                    return argv[i + 1]
                if a.startswith(long + "="):
                    return a.split("=", 1)[1]
            return None
        r, t = opt("-r", "--rig-file"), opt("-t", "--port")
        same_dev = bool(device) and r is not None and (r == device or os.path.realpath(r) == os.path.realpath(device))
        if same_dev or (t is not None and str(t) == str(tcp_port)):
            out.append(int(n))
    return out


def _end(pid, wait=3.0):
    """SIGKILL, as RigctldProcess.stop does (Hamlib 4.6 crashes in its own shutdown); wait for it to go."""
    import signal
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        return
    end = time.time() + wait
    while time.time() < end and os.path.exists(f"/proc/{pid}"):
        time.sleep(0.1)


class ManagedProcess:
    """Wraps a subprocess.Popen with a background line-reader thread."""

    def __init__(self, name, cmd, env=None, cwd=None, quiet=None):
        self.quiet = quiet                           # QuietStartup: which output lines reach the log
        self.name = name
        self.cmd = cmd
        self.env = env
        self.cwd = cwd
        self.log = LogBuffer()
        self._proc = None
        self._reader = None

    @property
    def is_running(self):
        return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self):
        return self._proc.pid if self.is_running else None

    def start(self):
        if self.is_running:
            return True
        self._stopping = False
        try:
            self._proc = subprocess.Popen(
                self.cmd,
                cwd=self.cwd,
                env=self.env,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except OSError as e:
            self.log.append(f"[offgrid-comms] failed to start {self.name}: {e}")
            return False
        self.log.append(f"[offgrid-comms] started {self.name}: {' '.join(self.cmd)}")
        if self.quiet is not None:
            self.quiet.started()
        self._reader = threading.Thread(target=self._read_output, daemon=True)
        self._reader.start()
        return True

    def _read_output(self):
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        for line in proc.stdout:
            if self.quiet is not None:
                line = self.quiet(line)
                if line is None:
                    continue
            self.log.append(line)
        code = proc.wait() if proc.poll() is None else proc.poll()
        self.log.append(f"[offgrid-comms] {self.name} exited (code {code})")
        cb = getattr(self, "on_exit", None)
        if cb is not None and not getattr(self, "_stopping", False) and proc is self._proc:
            try:
                cb(code)                             # it died by itself (not stop())
            except Exception as e:                   # noqa: BLE001 -- never kill the reader
                self.log.append(f"[offgrid-comms] {self.name}: after exit: {e}")

    def stop(self, timeout=5.0):
        if not self.is_running:
            return
        self._stopping = True
        self._proc.terminate()
        try:
            self._proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            self._proc.wait(timeout=2.0)
        self.log.append(f"[offgrid-comms] stopped {self.name}")



class RigctldProcess(ManagedProcess):
    """rigctld, stopped without its own shutdown. Hamlib 4.6's rig_close() races its CW (morse)
    thread and frees the same memory twice: rigctld aborts on the way out (SIGABRT, "double free or
    corruption", "corrupted size vs. prev_size") and the desktop shows a crash report every time
    OffGrid stops it. So: unkey (nothing is meant to be keyed by now, but never leave it to chance),
    let go of our connection, and end it with SIGKILL -- the kernel gives the serial port back."""

    def port(self):
        try:
            return int(self.cmd[self.cmd.index("-t") + 1])
        except (ValueError, IndexError):
            return None

    def stop(self, timeout=5.0):
        if not self.is_running:
            return
        self._stopping = True
        port = self.port()
        if port:
            import rig_link
            rig_link.ask(port, ["+\\set_ptt 0"], timeout=1.5)
            rig_link.close(port)
        self._proc.kill()
        try:
            self._proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            pass
        self.log.append(f"[offgrid-comms] stopped {self.name}")


def mercury_env(cfg, base=None):
    """Mercury's environment. mercury.rx_acq_fold: Mercury's cheaper search for
    incoming signals (1.9.29, docs/ACQ-FOLD-FINDINGS.md: idle CPU 59 -> 35 % of a
    core on a Pi 3B+, the same detections). Through MERCURY_RX_ACQ_FOLD, which
    wins over mercury.ini and which 1.9.28 simply doesn't read (Dec 26)."""
    env = dict(os.environ if base is None else base)
    env["MERCURY_RX_ACQ_FOLD"] = "1" if (cfg.get("mercury") or {}).get("rx_acq_fold") else "0"
    return env

def tcp_clients(port, tables=("/proc/net/tcp", "/proc/net/tcp6"), side=1):
    """Established TCP connections whose local end is `port`, i.e. clients
    connected to a server listening on it (Linux; 0 where /proc isn't).
    side=2 counts connections whose far end is `port` instead (outgoing)."""
    n = 0
    for path in tables:
        try:
            with open(path) as f:
                rows = f.read().splitlines()[1:]
        except OSError:
            continue
        for row in rows:
            parts = row.split()
            if len(parts) < 4 or parts[3] != "01":       # 01 = ESTABLISHED
                continue
            try:
                if int(parts[side].rsplit(":", 1)[1], 16) == port:
                    n += 1
            except (IndexError, ValueError):
                continue
    return n


WINLINK_TELNET_PORT = 8772          # Winlink CMS over the internet (Pat's telnet transport)
RIG_SETTLE_S = 1.0       # after the DATA check, before a modem connects to rigctld


class OffGridStack:
    """Owns rnsd, rigctld, modem73, and MeshChatX for one radio/mode combination."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.rnsd = None
        self.rigctld = None
        self.before_rigctld = []          # callbacks(radio) run before a rigctld starts (the radio panel lets go)
        self.prepare_radio = []           # callbacks(radio, why) once rigctld is up, before a data app keys it
        self.rigctld_radio = None
        self.rig_quiet = False            # True while Mercury/modem73 connect to rigctld: nobody else opens it
        self.modem73 = None
        self.meshchatx = None
        self.mercury = None
        self.connector = None
        self.mail_paused = False
        self.crypto_running = None        # the encryption mode the running Mercury started with
        self.crypto_keep = False          # a restart to apply a new mode: don't count it as "HF stopped"
        self._paused_last_use = 0.0
        self.pat = None
        self.pat_listening = False      # Pat was started with --listen varahf

    def _venv_bin(self, name):
        vb = Path(self.cfg["venv_bin"])
        candidate = vb / name
        return str(candidate) if candidate.exists() else name

    def start_rnsd(self):
        """rnsd is the base Reticulum transport layer everything else here
        shares via Reticulum's shared-instance mechanism (MeshChatX, the
        Anytone KISS interface, modem73's own interface all connect to
        whichever process is hosting it). Tied to the app's own lifetime --
        started once at app startup, stopped once at quit -- independent of
        the HF Start All/Stop All toggle, since stopping it would drop every
        interface at once, not just the HF stack. Deliberately NOT a
        systemd service: previously ran as an untracked `rnsd &` background
        job that could silently die with nothing to restart it (caught via
        the Network Status panel's health light); this keeps it visible and
        tied to the app instead of adding another independent service to
        keep track of."""
        if self.rnsd and self.rnsd.is_running:
            return True
        cmd = [self._venv_bin("rnsd")]
        # unbuffered: its errors came in bursts of hundreds, minutes late (Dec 21); repeats shown once
        self.rnsd = ManagedProcess("rnsd", cmd, env=dict(os.environ, PYTHONUNBUFFERED="1"), quiet=RNSD_QUIET)
        ok = self.rnsd.start()
        time.sleep(1.0)  # give it a moment to bind the shared instance before anything else starts
        return ok

    def stop_rnsd(self, riders=True, nomadnet=None, cfg=None):
        """Stop rnsd -- and, unless restart_rnsd is about to bring them back, what rides its shared
        instance (Dec 19: MeshChatX kept running after rnsd was stopped, and without rnsd it can start
        a Reticulum of its own, outside EMCON, the VHF switch and the bridge's hold). The NomadNet node
        stops too unless it's set to run with the computer -- the same rule as quitting OffGrid.
        -> lines for the log."""
        said = []
        if riders:
            said = self.stop_riders(nomadnet, cfg, why="rnsd stopped")
        if self.rnsd:
            self.rnsd.stop()
        return said

    def stop_riders(self, nomadnet=None, cfg=None, why="rnsd stopped"):
        said = []
        if self.meshchatx and self.meshchatx.is_running:
            self.meshchatx.stop()
            said.append(f"[mesh] MeshChatX stopped ({why})")
        try:
            if nomadnet is None:
                import nomadnet_svc as nomadnet
            line = nomadnet.on_app_quit(cfg if cfg is not None else self.cfg)
            if line:
                said.append(line.replace("(OffGrid quit)", f"({why})"))
        except Exception:                          # noqa: BLE001 -- never stop rnsd stopping
            pass
        return said

    def orphaned_riders(self):
        """rnsd that OffGrid started has gone (exited, killed by hand) while MeshChatX still runs."""
        return (self.rnsd is not None and not self.rnsd.is_running and not getattr(self, "_restarting", False)
                and bool(self.meshchatx and self.meshchatx.is_running))

    def restart_rnsd(self, nomadnet=None):
        """Stop and start rnsd, and the programs riding its shared instance with it: a MeshChatX
        (or NomadNet node) left running across an rnsd restart keeps talking to the old instance
        and its messages time out -- the tablet's did after VHF went from APRS to MESH, until
        MeshChatX was restarted by hand (Dec 16). -> list of what was restarted."""
        if nomadnet is None:
            import nomadnet_svc as nomadnet
        mc = bool(self.meshchatx and self.meshchatx.is_running)
        try:
            nn = nomadnet.state()
        except Exception:                          # never stop rnsd restarting
            nn = {"installed": False, "active": False}
        nn = nn.get("installed") and nn.get("active")
        self._restarting = True
        try:
            if mc:
                self.meshchatx.stop()
            if nn:
                nomadnet.stop()
            self.stop_rnsd(riders=False)
            self.start_rnsd()
        finally:
            self._restarting = False
        done = ["rnsd"]
        if mc:
            self.start_meshchatx()
            done.append("MeshChatX")
        if nn:
            nomadnet.start()
            done.append("NomadNet")
        return done

    def start_rigctld(self, radio_name):
        for cb in list(self.before_rigctld):
            try:
                cb(radio_name)
            except Exception as e:                 # never stop HF starting
                print(f"[rigctld] before-start hook: {e}")
        radio = self.cfg["radios"][radio_name]
        dev = radio.get("device") or ""
        if dev.startswith("/dev/") and not os.path.exists(dev):
            print(f"[rigctld] {radio_name}: its port isn't there ({dev}) -- plugged in and switched on?")
            return False
        try:
            really_there = dev.startswith("/dev/") and os.stat(dev) is not None
        except OSError:
            really_there = False
        if really_there and not os.access(dev, os.R_OK | os.W_OK):
            print(f"[rigctld] {radio_name}: no permission to open {dev} -- {serial_denied_why(dev)}")
            return False
        cmd = [
            "rigctld",
            "-m", str(radio["hamlib_model"]),
            "-r", radio["device"],
            "-s", str(radio["baud"]),
            "-t", str(radio["rigctld_port"]),
        ]
        cmd += radio_devices.serial_args(radio)
        # Dec 30, the tablet's KX3: two rigctlds on one serial port and one TCP port, and the radio never
        # answered. Ours first, then any left over (an OffGrid that didn't stop it, a crash) on either.
        mine = getattr(self, "rigctld", None)
        if mine is not None and mine.is_running:
            if getattr(self, "rigctld_radio", None) == radio_name and list(mine.cmd[:9]) == cmd[:9]:
                return True                       # already ours, for this radio: whoever uses it keeps it
            print(f"[rigctld] stopping the one already running ({getattr(self, 'rigctld_radio', '?')}) first")
            mine.stop()
        for pid in stale_rigctlds(radio["device"], radio["rigctld_port"]):
            print(f"[rigctld] {radio_name}: an old rigctld (pid {pid}) still had {radio['device']} or port "
                  f"{radio['rigctld_port']} -- stopping it")
            _end(pid)
        import radio_iface
        warn = radio_iface.ptt_warning(radio)
        if warn:
            print(f"[rigctld] {radio_name}: {warn}")
        self.rigctld = RigctldProcess(f"rigctld ({radio_name})", cmd)
        self.rigctld.on_exit = lambda code, r=radio_name: self._rigctld_died(r, code)
        self.rigctld_radio = radio_name
        ok = self.rigctld.start()
        # give rigctld a moment to bind before modem73 tries to connect
        time.sleep(1.0)
        return ok

    RIG_RESTARTS = 3                 # crashes in RIG_RESTART_WINDOW before it stops trying
    RIG_RESTART_WINDOW = 600.0

    def _rigctld_died(self, radio_name, code):
        """rigctld died by itself with HF running (Hamlib 4.6's double free, Dec 21 on the Surface's
        KX3 -- mid-transmission). Mercury can't key or unkey without it, and the radio may be left
        keyed. Start it again at once and unkey the radio first; Mercury reconnects by itself."""
        if not (self.mercury_running or self.modem73_running):
            return                                   # HF is off: the next start brings it back
        old = self.rigctld
        if old is None or self.rigctld_radio != radio_name:
            return
        now = time.time()
        recent = [t for t in getattr(self, "_rig_restarts", []) if now - t < self.RIG_RESTART_WINDOW]
        if len(recent) >= self.RIG_RESTARTS:
            old.log.append(f"[rigctld] {radio_name}: rigctld died {len(recent)} times in "
                           f"{int(self.RIG_RESTART_WINDOW // 60)} min -- not starting it again. Stop HF and "
                           f"check the radio (it may still be transmitting) and its USB cable.")
            self._rig_restarts = recent
            return
        recent.append(now)
        self._rig_restarts = recent
        old.log.append(f"[rigctld] {radio_name}: rigctld died (code {code}) with HF on -- starting it "
                       f"again and unkeying the radio")
        new = RigctldProcess(old.name, list(old.cmd))
        new.log = old.log                              # one log for the window to read...
        new._last_logged_len = getattr(old, "_last_logged_len", 0)   # ...from where it had got to
        new.on_exit = old.on_exit
        if not new.start():
            new.log.append(f"[rigctld] {radio_name}: couldn't start rigctld again -- the radio may still "
                           f"be transmitting: check it")
            return
        self.rigctld = new
        port = new.port()
        import rig_link
        rig_link.close(port)                           # the old connection went with the old rigctld
        reply = ""
        end = time.time() + 8.0
        while time.time() < end:
            reply = rig_link.ask(port, ["+\\set_ptt 0"], timeout=1.5)
            if reply:
                break
            time.sleep(0.5)
        new.log.append(f"[rigctld] {radio_name}: back up" + (", radio unkeyed" if "RPRT 0" in reply else
                       " -- unkeying didn't answer: check the radio isn't still transmitting"))

    def rig_settle(self):
        """Let rigctld finish with the clients that just left (the DATA check, the Radios page's reading)
        before the modem connects. rigctld up to Hamlib 4.7 can close a new client's socket while it is
        still tearing down the last one, and Mercury's rig_open() then waits until rigctld goes away."""
        time.sleep(RIG_SETTLE_S)

    def run_prepare(self, radio_name, why):
        """The DATA setup on start (data_setup.py): after rigctld, before the app. Never stops HF starting."""
        for cb in list(self.prepare_radio):
            try:
                cb(radio_name, why)
            except Exception as e:                 # noqa: BLE001
                print(f"[rigctld] prepare hook: {e}")

    def start_modem73(self, radio_name, mode_name):
        self.rig_quiet = True
        try:
            return self._start_modem73_quiet(radio_name, mode_name)
        finally:
            self.rig_quiet = False

    def _start_modem73_quiet(self, radio_name, mode_name):
        self.run_prepare(radio_name, "reticulum")
        self.rig_settle()
        m73 = self.cfg["modem73"]
        radio = self.cfg["radios"][radio_name]
        mode = self.cfg["modes"][mode_name]

        cmd = [
            self._venv_bin(m73["binary"]),
            "--headless",
            "-c", self.cfg["callsign"],
            "--rigctl", f"127.0.0.1:{radio['rigctld_port']}",
            "-p", str(m73["kiss_port"]),
            "--control-port", str(m73["control_port"]),
        ]
        if radio.get("audio_device"):
            import radio_iface
            dev, note = radio_iface.radio_audio(radio, radio["audio_device"])
            if note:
                print(f"[modem73] {radio_name}: {note}")
            cmd += ["-d", dev]

        if mode.get("modem_type") == 2:
            cmd += ["--modem", "robust", "--robust-mode", _robust_mode_name(mode["robust_mode"])]
        else:
            cmd += ["-m", mode.get("modulation", "QPSK"), "-r", mode.get("code_rate", "1/2")]

        self.modem73 = ManagedProcess("modem73", cmd)
        ok = self.modem73.start()
        time.sleep(1.0)
        return ok

    def start_meshchatx(self):
        mc = self.cfg["meshchatx"]
        cmd = [
            self._venv_bin("meshchatx"),
            "--headless",
            "--host", mc["host"],
            "--port", str(mc["port"]),
            "--storage-dir", mc["storage_dir"],
        ]
        self.meshchatx = ManagedProcess("meshchatx", cmd, quiet=MESHCHATX_QUIET)
        return self.meshchatx.start()

    def start_all(self, radio_name, mode_name):
        if self.mercury_running:
            return False  # the app asks to stop Mercury before calling this
        if self.rigctld and self.rigctld.is_running:
            self.rigctld.stop()
        if not self.start_rigctld(radio_name):
            return False
        if not self.start_modem73(radio_name, mode_name):
            return False
        return self.start_meshchatx()

    def stop_meshchatx(self):
        """Stop MeshChatX alone -- leaves rigctld/modem73 untouched. Safe to
        call whether or not the HF stack is running: MeshChatX is just a
        client of whatever interfaces rnsd already has open (LAN, the
        anchor TCP link, the Anytone KISS TNC), so it doesn't depend on
        modem73/rigctld being up at all."""
        if self.meshchatx:
            self.meshchatx.stop()

    def stop_modem73_and_rigctld(self):
        """Used when switching radios: MeshChatX stays up, only the
        modem73/rigctld pair needs to bounce."""
        if self.modem73:
            self.modem73.stop()
        if self.rigctld and not self.mercury_running:
            self.rigctld.stop()

    def stop_all(self):
        """Stops the Reticulum HF stack. rigctld is left alone while
        Mercury is using it."""
        if self.meshchatx:
            self.meshchatx.stop()
        if self.modem73:
            self.modem73.stop()
        if self.rigctld and not self.mercury_running:
            self.rigctld.stop()

    # -- Mercury HF modem + mercury-connector (HF mail to/from home) ------
    #
    # Mirrors the hamshack's mercury.service:
    #   mercury -G -i plughw:2,0 -o plughw:2,0 -p 8300 -R 2 -A 127.0.0.1:4532
    # -R 2 is Hamlib's NET rigctl model, so Mercury keys the radio through
    # the same rigctld the rest of the app uses. Mercury and modem73 both
    # need the radio's audio and PTT, so the app never runs them together.

    @property
    def modem73_running(self):
        return bool(self.modem73 and self.modem73.is_running)

    @property
    def mercury_running(self):
        return bool(self.mercury and self.mercury.is_running)

    @property
    def connector_running(self):
        return bool(self.connector and self.connector.is_running)

    @property
    def pat_running(self):
        return bool(self.pat and self.pat.is_running)

    def _find_bin(self, configured, fallbacks):
        for cand in [configured] + list(fallbacks):
            if not cand:
                continue
            p = Path(cand).expanduser()
            if p.is_absolute() and p.exists():
                return str(p)
            found = shutil.which(cand)
            if found:
                return found
        return configured

    def mercury_audio_device(self, radio_name):
        radio = self.cfg["radios"].get(radio_name, {})
        saved = radio.get("mercury_audio")
        if not saved:
            return self.cfg["mercury"]["audio_device"]
        import radio_iface
        dev, note = radio_iface.radio_audio(radio, saved)
        if note and getattr(self, "_audio_noted", {}).get(radio_name) != note:
            self.__dict__.setdefault("_audio_noted", {})[radio_name] = note
            print(f"[mercury] {radio_name}: {note}")
        return dev

    def mercury_cmd(self, radio_name):
        mc = self.cfg["mercury"]
        radio = self.cfg["radios"][radio_name]
        audio = self.mercury_audio_device(radio_name)
        cmd = [self._find_bin(mc["binary"], ["~/mercury/mercury", "/usr/bin/mercury"]),
               "-i", audio, "-o", audio,
               "-p", str(mc["base_port"]),
               "-R", "2", "-A", f"127.0.0.1:{radio['rigctld_port']}"]
        return cmd + list(mc.get("extra_args", []))

    def _start_connector(self):
        self.connector = ManagedProcess("mercury-connector", self.connector_cmd())
        return self.connector.start()

    def connector_cmd(self):
        mc = self.cfg["mercury"]
        out_dir = str(Path(mc["outgoing_dir"]).expanduser()).rstrip("/") + "/"
        in_dir = str(Path(mc["incoming_dir"]).expanduser()).rstrip("/") + "/"
        cmd = [self._find_bin(mc["connector_binary"], ["~/mercury-connector/mercury-connector"]),
               "-x", "mercury", "-i", out_dir, "-o", in_dir,
               "-c", mc["mycall"]]
        peers = standin.connector_peers(mc)     # home is left out while standing in for it
        if peers:
            cmd += ["-d", ",".join(peers)]
        cmd += standin.connector_args(mc) + ["-a", "127.0.0.1", "-p", str(mc["base_port"])]
        if mc.get("retry_wait"):
            cmd += ["-w", str(mc["retry_wait"])]
        return cmd

    def connector_has_also(self):
        """True if this mercury-connector takes -A (answer to other callsigns)."""
        try:
            b = self._find_bin(self.cfg["mercury"]["connector_binary"], ["~/mercury-connector/mercury-connector"])
            r = subprocess.run([b, "-h"], capture_output=True, text=True, timeout=3)
        except (OSError, subprocess.SubprocessError, KeyError):
            return False
        return " -A " in (r.stdout + r.stderr)

    @staticmethod
    def port_open(port, host="127.0.0.1", timeout=0.5):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    def start_mercury(self, radio_name, log=print, hold_mail=False):
        """rigctld (reused if it's already up for this radio) -> Mercury ->
        wait for Mercury's control port -> mercury-connector. Returns
        (ok, message). hold_mail: leave the connector off (mail paused),
        for Pat."""
        mc = self.cfg["mercury"]
        if not mc.get("mycall") or not mc.get("peers"):
            return False, "set mercury.mycall and mercury.peers in config.json first"
        if self.modem73_running:
            return False, "modem73 is running -- stop the HF stack first"
        if self.mercury_running:
            return True, "Mercury already running"
        port = int(mc["base_port"])
        if self.port_open(port):
            return False, (f"something is already listening on port {port} "
                           "(Pat's Mercury transport, or a mercury systemd service?)")

        for d in (mc["outgoing_dir"], mc["incoming_dir"]):
            Path(d).expanduser().mkdir(parents=True, exist_ok=True)

        self.rig_quiet = True                 # the Radio page stops reading through rigctld until Mercury is in
        try:
            return self._start_mercury_quiet(radio_name, mc, port, log, hold_mail)
        finally:
            self.rig_quiet = False

    def _start_mercury_quiet(self, radio_name, mc, port, log, hold_mail):
        if not (self.rigctld and self.rigctld.is_running and self.rigctld_radio == radio_name):
            if self.rigctld:
                self.rigctld.stop()
            if not self.start_rigctld(radio_name):
                return False, "rigctld failed to start"
        self.run_prepare(radio_name, "mercury")
        self.rig_settle()

        workdir = Path(mc.get("workdir") or "~/.config/offgrid-comms/mercury").expanduser()
        workdir.mkdir(parents=True, exist_ok=True)  # mercury.ini lives here if you want one
        import mercury_crypto              # writes the encryption setting into mercury.ini, or says why not
        cmd = self.mercury_cmd(radio_name)
        refused = mercury_crypto.check_start(self.cfg, cmd[0])
        if refused:
            return False, refused
        # Mercury reads [crypto] once, at start: remember what this one runs with, so a later
        # change shows as waiting for a restart instead of looking as if it were in force
        self.crypto_running = mercury_crypto.run_mode(self.cfg)
        self.mercury = ManagedProcess("mercury", cmd, env=mercury_env(self.cfg), cwd=str(workdir))
        if not self.mercury.start():
            return False, "Mercury failed to start"

        started = time.time()
        deadline = started + float(mc.get("startup_timeout", 20))
        extended = False
        while time.time() < deadline:
            if not self.mercury.is_running:
                return False, "Mercury exited during startup -- check the audio device"
            if self.port_open(port):
                break
            time.sleep(0.5)
            if time.time() >= deadline and not extended and mercury_opening_rig(self.mercury.log.snapshot()):
                # Mercury is still connecting to rigctld for PTT: a slow radio (the KX3 took 21 s on
                # Dec 12) -- not a failure yet. Wait a while longer instead of giving up at 20 s.
                extended = True
                deadline = started + RIG_OPEN_MAX_S
                print(f"[mercury] still opening the {radio_name}'s rig control (the radio is slow to "
                      f"answer CAT) -- waiting up to {RIG_OPEN_MAX_S:.0f} s")
        else:
            return False, (f"Mercury never opened port {port}" +
                           (f" -- it was still waiting on the {radio_name}'s rig control after "
                            f"{RIG_OPEN_MAX_S:.0f} s: is the radio on and answering CAT?" if extended else ""))

        if hold_mail:
            self.mail_paused = True
            self._paused_last_use = time.monotonic()
            return True, f"Mercury up as {mc['mycall']} for Pat (mail held)"
        self.mail_paused = False
        if not self._start_connector():
            return False, "mercury-connector failed to start"
        return True, f"Mercury up as {mc['mycall']}, mail for {', '.join(mc['peers'])}"

    def stop_mercury(self, keep_pat=False):
        """keep_pat: Pat stays on (Telnet still works without Mercury)."""
        self.mail_paused = False
        if self.pat and not keep_pat:
            self.pat.stop()
            self.pat = None
        if self.connector:
            self.connector.stop()
        if self.mercury:
            self.mercury.stop()
        if self.rigctld and not self.modem73_running:
            self.rigctld.stop()
        self.crypto_running = None
        if self.crypto_keep:                 # restarting to apply a new mode: keep it
            self.crypto_keep = False
        else:
            self.crypto_session_end()

    def crypto_session_end(self):
        """Encryption set to "until HF stops": back to OFF now. Sets
        self.crypto_turned_off so the window can say so."""
        import mercury_crypto
        if not mercury_crypto.end_of_session(self.cfg):
            return False
        try:
            mercury_crypto.apply_ini(self.cfg)
        except OSError:
            pass                         # the next start writes it again
        try:
            import config as cfgmod
            cfgmod.save_config(self.cfg, changed=["mercury"])
        except OSError:
            pass
        self.crypto_turned_off = True
        return True

    # -- lending Mercury to another program ---------------------------------
    #
    # Mercury 1.9.24 and newer serve one program at a time on their TNC
    # ports and turn the rest away, and the connector holds them for as
    # long as it runs. Pausing mail stops only the connector: rigctld and
    # Mercury stay up, so HF Contact, Pat & co. can use this Mercury.

    def mercury_clients(self):
        """How many programs are connected to Mercury's control port now."""
        return tcp_clients(int(self.cfg["mercury"]["base_port"]))

    def pause_mail(self):
        if not self.mercury_running:
            return False, "Mercury isn't running"
        if self.connector:
            self.connector.stop()
        self.mail_paused = True
        self._paused_last_use = time.monotonic()
        return True, "Mail paused: Mercury is free for other programs"

    def resume_mail(self):
        if not self.mercury_running:
            self.mail_paused = False
            return False, "Mercury isn't running"
        if self.connector_running:
            self.mail_paused = False
            return True, "Mail is already on"
        if self.mercury_clients():
            return False, ("another program is using Mercury right now -- "
                           "finish or close it, then resume mail")
        self.mail_paused = False
        if not self._start_connector():
            return False, "mercury-connector failed to start"
        return True, "Mail resumed"

    def restart_connector(self, wait_s=8.0, sleep=time.sleep):
        """Stop the connector and start it again with the current settings (take over /
        hand back). Mercury takes a moment to notice the old one is gone: until then its
        control port still shows a client, which resume_mail would take for another
        program and leave mail paused. So wait for the port to clear first."""
        if not self.mercury_running:
            return False, "Mercury isn't running"
        if self.connector:
            self.connector.stop()
        t = 0.0
        while self.mercury_clients() and t < wait_s:
            sleep(0.2)
            t += 0.2
        if self.mercury_clients():
            self.mail_paused = True
            self._paused_last_use = time.monotonic()
            return False, ("Mercury still has another program connected -- close it (Pat, HF Contact), "
                           "then Resume mail")
        self.mail_paused = False
        if not self._start_connector():
            return False, "mercury-connector failed to start"
        return True, "connector restarted"

    def mail_resume_due(self, idle_s, now=None):
        """True once mail has been paused and nothing has used Mercury for
        idle_s seconds. idle_s 0 or None: only resume by hand. Never while
        Pat is on: you turned it on, you turn it off."""
        if not self.mail_paused or not idle_s or not self.mercury_running or self.pat_running:
            return False
        now = time.monotonic() if now is None else now
        if self.mercury_clients():
            self._paused_last_use = now
            return False
        return now - self._paused_last_use >= idle_s

    # -- Pat on this Mercury ---------------------------------------------------

    def pat_cmd(self, listen=None, config=None):
        """listen: add --listen varahf (default: the config's pat.listen).
        config: Pat config file to use instead of Pat's own."""
        pc = self.cfg.get("pat", {})
        exe = self._find_bin(pc.get("binary") or "pat", ["/usr/bin/pat", "/usr/local/bin/pat"])
        cmd = [str(exe) if exe else (pc.get("binary") or "pat")]
        if config:
            cmd += ["--config", str(config)]
        if pc.get("listen") if listen is None else listen:
            cmd += ["--listen", "varahf"]
        return cmd + ["http", "--addr", pc.get("addr") or "127.0.0.1:8081"]

    def pat_config(self, src=None, dst=None):
        """A copy of Pat's config for OffGrid's Pat: varahf stays on this
        Mercury; every other modem entry pointing at Mercury's ports (varafm,
        …) is aimed at nowhere, so Pat can't keep knocking on Mercury through
        a second door. Written fresh on each start (mode 600: it holds the
        Winlink password). None if Pat has no config of its own yet."""
        cfg_home = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        src = Path(src or cfg_home / "pat" / "config.json")
        dst = Path(dst or cfg_home / "offgrid-comms" / "pat-config.json")
        try:
            pc = json.loads(src.read_text())
        except (OSError, ValueError):
            return None
        base = int(self.cfg.get("mercury", {}).get("base_port", 8300))
        ports = {base, base + 1}
        for name, sec in pc.items():
            if name == "varahf" or not isinstance(sec, dict):
                continue
            addr = str(sec.get("addr", ""))
            port = addr.rpartition(":")[2]
            if (port.isdigit() and int(port) in ports) or sec.get("cmdPort") in ports:
                if "addr" in sec:
                    sec["addr"] = "localhost:1"
                if "cmdPort" in sec:
                    sec["cmdPort"], sec["dataPort"] = 1, 2
        dst.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(dst) + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(pc, f, indent=2)
        os.replace(str(dst) + ".tmp", dst)
        os.chmod(dst, 0o600)
        return dst

    @property
    def pat_has_hf(self):
        """Pat is on and Mercury is up for it (varahf works), not just Telnet."""
        return self.pat_running and self.mercury_running and not self.connector_running

    def pat_listen_wanted(self):
        """Pat should be listening on varahf: only with Mercury there for it."""
        return bool(self.cfg.get("pat", {}).get("listen")) and self.mercury_running

    def pat_needs_restart(self):
        return self.pat_running and self.pat_listening != self.pat_listen_wanted()

    def pat_in_session(self):
        """Pat has a Telnet session open to Winlink right now."""
        return tcp_clients(WINLINK_TELNET_PORT, side=2) > 0

    def _launch_pat(self):
        listen = self.pat_listen_wanted()
        try:
            conf = self.pat_config()
        except OSError:
            conf = None                 # fall back to Pat's own config rather than not starting
        self.pat = ManagedProcess("pat", self.pat_cmd(listen=listen, config=conf))
        if not self.pat.start():
            self.pat = None
            return False
        self.pat_listening = listen
        return True

    def restart_pat(self):
        """Stop and start Pat so its listener matches whether Mercury is up."""
        if self.pat:
            self.pat.stop()
            self.pat = None
        if not self._launch_pat():
            return False, "Pat didn't start again -- is it still installed? (pat version)"
        return True, "Pat restarted " + ("listening on HF" if self.pat_listening else "without the HF listener")

    def pat_url(self):
        addr = self.cfg.get("pat", {}).get("addr") or "127.0.0.1:8081"
        host, _, port = addr.rpartition(":")
        return f"http://{host if host not in ('', '0.0.0.0', '[::]') else '127.0.0.1'}:{port}"

    def start_pat(self):
        """Start Pat. With Mercury up: pause mail and hand Mercury to Pat
        (Telnet + HF). Without: Pat on its own (Telnet only)."""
        if self.pat_running:
            return True, "Pat is already on"
        if self.mercury_running:
            if not self.mail_paused:
                ok, msg = self.pause_mail()
                if not ok:
                    return False, msg
            if self.mercury_clients():
                return False, "another program is using Mercury right now -- close it first"
        if not self._launch_pat():
            return False, "Pat didn't start -- is it installed? (pat version)"
        how = "Telnet + HF" if self.mercury_running else "Telnet only (no Mercury)"
        return True, f"Pat is on, {how}: {self.pat_url()}"

    def stop_pat(self, resume=True):
        """Stop Pat; resume mail unless told not to."""
        if self.pat:
            self.pat.stop()
            self.pat = None
        if resume and self.mail_paused:
            return self.resume_mail()
        return True, "Pat stopped"

    def switch_radio(self, radio_name, mode_name):
        """Stop modem73+rigctld, start them again against the new radio.
        MeshChatX is left running -- its Modem73Interface will show a brief
        reconnect in rnstatus, same self-healing behavior we've already seen
        elsewhere, not a real outage."""
        self.stop_modem73_and_rigctld()
        if not self.start_rigctld(radio_name):
            return False
        return self.start_modem73(radio_name, mode_name)


_ROBUST_NAMES = {
    0: "RDM-1200", 1: "RDM-600", 2: "RDM-300", 3: "RDMN-300", 4: "RDMN-150",
    5: "RDM-1200S", 6: "RDM-600S", 7: "RDM-300S", 8: "RDMN-300S", 9: "RDMN-150S",
    10: "RDM-800", 11: "RDM-800S",
}


def _robust_mode_name(index):
    return _ROBUST_NAMES.get(index, "RDM-600")
