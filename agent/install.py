"""katana installer: install folder, where the model runs (Strata on this PC by default / another local server /
another PC on the network by IP / custom URL / cloud), model and context, connection.json, Python packages, shortcut
and PATH (katana from any folder).

  python install.py                     interactive wizard: arrow keys + Enter
  python install.py --configure         only change server/model (configs/connection.json)
  python install.py --yes               no questions: Strata on this PC (http://127.0.0.1:8080/v1), model and context auto
  python install.py --yes --dir D:\\Katana --base-url 192.168.0.10:1234 --model qwen3   no questions, another server

The model server does not have to be running during setup: the address is saved and checked when the agent starts.
The server address can be typed in any form: 192.168.0.10, 192.168.0.10:1234, http://pc-name:8080,
https://api.example.com/v1, .../v1/chat/completions; the installer finds the port and /v1 itself.

Linux / macOS: the program goes to <dir>/program (default ~/.local/share/katana) with its own virtual
environment program/.venv (PEP 668: the system Python takes no packages), the launcher program/bin/katana (a shell
script, linked as ~/.local/bin/katana), README.txt, and the app menu entries (Linux: ~/.local/share/applications) or
~/Applications/katana.app (macOS). Everything Windows-only (.lnk shortcuts, the registry PATH, .bat launchers)
is skipped there.

The app window is the same everywhere: desktop/electron, drawn by Electron, which setup downloads once for this
computer (katana/webapp/electron.py).
"""
import argparse
import concurrent.futures as cf
import ipaddress
import json
import os
import re
import shlex
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from contextlib import suppress
from pathlib import Path

try:
    import msvcrt
except ImportError:
    msvcrt = None
try:                        # Linux / macOS: arrow keys in a raw terminal
    import select as _select
    import termios
    import tty
except ImportError:
    termios = None

WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from katana.models import servers  # noqa: E402  (stdlib only: works before the packages are installed)
from katana.settings import configs, sections, texts  # noqa: E402  (stdlib only: works before the packages are installed)

# the program: <root>\program; next to it <root>\configs, every setting a person may change (katana/settings/configs.py);
# root has only the two launchers, README.txt, program\ and configs\. The data (sessions, memory) is in DATA_DIR,
# as always: an update or another install folder never touches it.
# Linux / macOS: $XDG_DATA_HOME/katana (~/.local/share/katana)
DEFAULT_DIR = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Programs" / "katana" \
    if WINDOWS else Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "katana"
DATA_DIR = Path(os.environ.get("AGENT_HOME") or Path.home() / ".katana")     # as config.HOME
# the app window's files: next to this file in an install / the setup zip, ../desktop in the git repository
SRC_DESKTOP = HERE / "desktop" if (HERE / "desktop" / "electron").is_dir() else HERE.parent / "desktop"
DEPS = ["openai>=2.0", "ddgs>=3.0", "textual>=2.0", "mcp>=2", "pillow", "rich"]
CHECK_IMPORTS = "import openai, ddgs, textual, rich, PIL, mcp"
PORTS = {8080: "Strata / llama.cpp", 1234: "LM Studio", 11434: "Ollama", 8000: "vLLM", 5001: "KoboldCpp",
         5000: "text-generation-webui"}
# cloud APIs: label -> OpenAI-compatible base URL (servers.CLOUD: OpenAI, Claude, Gemini, DeepSeek, Groq ...)
CLOUD = {label: url for label, (_, url) in servers.CLOUD.items()}
CLOUD_HINT = "OpenAI, Claude, Gemini, DeepSeek, Groq, Mistral, xAI, OpenRouter ..."
STRATA_URL = "http://127.0.0.1:8080/v1"
STRATA_HOME = "https://github.com/Niko1221/Strata/releases"
# user settings.json written on a first install with Strata (an existing one is never touched):
# sampling profiles of the models Strata serves, matched by the model id the agent reads from the server
STRATA_SETTINGS = {
    "max_turns": 30,
    "model_settings": {
        "qwen": {"edit_format": "exact", "temperature": 1.0, "top_p": 0.95, "top_k": 20, "min_p": 0.0, "max_turns": 30},
        "deepseek": {"edit_format": "udiff", "temperature": 1.0, "top_k": 20, "max_turns": 30},
    },
}
CTX_SIZES = [8192, 16384, 32768, 65536, 131072]
UA = {"User-Agent": "katana-installer"}
NOPROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
ARGS = argparse.Namespace(yes=False)
# vt: arrow-key menus; sink: the setup window's log (install_gui); errors: what went wrong, for the last screen
UI = {"vt": False, "sink": None, "errors": []}
# everything setup says also goes here: the first thing to ask for when it fails on another PC
LOG = (Path(os.environ.get("TEMP") or os.environ.get("TMP") or Path.home()) if WINDOWS else
       Path(tempfile.gettempdir())) / "katana-setup.log"
ESC = "\x1b["
PAGE = 10   # rows of a long list shown at once


# ---------- console UI: arrow-key menus; numbered questions when the console cannot do that ----------

def vt_on():
    """Interactive Windows console with ANSI escapes (Windows 10+) -> True: arrow-key menus. Linux / macOS: a real
    terminal (not TERM=dumb)."""
    if not msvcrt:
        return bool(termios and sys.stdin.isatty() and sys.stdout.isatty() and
                    os.environ.get("TERM", "dumb") != "dumb")
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return False
    with suppress(Exception):
        import ctypes
        k = ctypes.windll.kernel32
        h, mode = k.GetStdHandle(-11), ctypes.c_uint32()
        if k.GetConsoleMode(h, ctypes.byref(mode)):
            return bool(k.SetConsoleMode(h, mode.value | 4))   # ENABLE_VIRTUAL_TERMINAL_PROCESSING
    return False


def c(text, code):
    """Colored text (only when the console understands colors)."""
    return f"{ESC}{code}m{text}{ESC}0m" if UI["vt"] and code else text


def log(line):
    """One line into the setup log file (never fails)."""
    with suppress(OSError), open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{time.strftime('%H:%M:%S')} {line}\n")


def say(msg, kind=""):
    """Status line: ok / warn / err / plain note; also into the log file and the setup window."""
    sym, code = {"ok": ("+", "32;1"), "warn": ("!", "33;1"), "err": ("x", "31;1")}.get(kind, (" ", ""))
    log(f"{sym} {msg}")
    if kind == "err":
        UI["errors"].append(str(msg))
    if UI["sink"]:
        UI["sink"](str(msg), kind)
        return
    print(f"  {c(sym, code)} {msg if kind else c(msg, '90')}")


def section(title):
    print("\n" + c(title, "36;1"))


def fit(*parts):
    """One colored line cut to the console width: a wrapped line would break the redraw of a menu."""
    room, out = shutil.get_terminal_size((100, 30)).columns - 1, []
    for text, code in parts:
        text = text[:max(0, room)]
        room -= len(text)
        out.append(c(text, code))
    return "".join(out)


KEYS = {"H": "up", "P": "down", "K": "left", "M": "right", "G": "home", "O": "end", "I": "pgup", "Q": "pgdn"}


# Linux / macOS: what follows ESC for a special key (xterm, VTE, Terminal.app, iTerm2)
POSIX_KEYS = {"[A": "up", "[B": "down", "[D": "left", "[C": "right", "[H": "home", "[F": "end", "OH": "home",
              "OF": "end", "[1~": "home", "[4~": "end", "[5~": "pgup", "[6~": "pgdn", "OA": "up", "OB": "down",
              "OC": "right", "OD": "left", "[Z": "up"}


def _read_char(fd):
    """One UTF-8 character from a raw terminal."""
    b = os.read(fd, 1)
    if not b:
        raise EOFError
    n = 1 if b[0] < 0xC0 else 2 if b[0] < 0xE0 else 3 if b[0] < 0xF0 else 4
    while len(b) < n:
        b += os.read(fd, 1)
    return b.decode("utf-8", "replace")


def posix_key():
    """key() for Linux / macOS: the terminal in raw mode for one key press (put back right after)."""
    fd = sys.stdin.fileno()
    saved = termios.tcgetattr(fd)
    try:
        tty.setraw(fd)
        ch = _read_char(fd)
        if ch == "\x1b":
            seq = ""
            while len(seq) < 4 and _select.select([fd], [], [], 0.05)[0]:
                seq += _read_char(fd)
                if seq[-1].isalpha() or seq[-1] == "~":
                    break
            if seq:
                return POSIX_KEYS.get(seq, "")
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, saved)
    if ch == "\x03":
        raise KeyboardInterrupt
    return {"\r": "enter", "\n": "enter", "\x1b": "esc", "\x7f": "back", "\x08": "back", " ": "space",
            "\t": "down"}.get(ch, ch)


def key():
    """One key press: 'up', 'down', 'enter', 'esc', 'space', 'back', ... or the typed character."""
    if not msvcrt:
        return posix_key()
    ch = msvcrt.getwch()
    if ch in ("\x00", "\xe0"):
        return KEYS.get(msvcrt.getwch(), "")
    if ch == "\x03":
        raise KeyboardInterrupt
    return {"\r": "enter", "\n": "enter", "\x1b": "esc", "\x08": "back", " ": "space", "\t": "down"}.get(ch, ch)


def numbered(q, rows, default, back):
    """Fallback without arrow keys: numbered list, the number (or the exact label) is typed."""
    print(f"\n{q}")
    for i, (label, hint) in enumerate(rows, 1):
        print(f"   {i}. {label}{'  - ' + hint if hint else ''}")
    while True:
        a = ask("Number" + (" (0 = back)" if back else ""), str(default + 1))
        if back and a == "0":
            return None
        if a.isdigit() and 1 <= int(a) <= len(rows):
            return int(a) - 1
        same = [i for i, (label, _) in enumerate(rows) if a.lower() == label.lower()]
        if same:
            return same[0]
        print(f"  enter a number from 1 to {len(rows)}")


def lines_up(n):
    """The cursor to the start of the line n lines up (CPL on Windows; CUU + CR works in every POSIX terminal)."""
    return f"{ESC}{n}F" if WINDOWS else f"\r{ESC}{n}A"


def select(q, items, default=0, back=False, marks=None, hot=None):
    """Arrow-key list. items: [label | (label, hint)]. marks: checkbox states -> multi-select (Space toggles).

    -> index of the chosen row (None after Esc when back=True), or the list of marks. With --yes: the default.
    A long list filters as you type; short lists also take the row number or a hot key."""
    rows = [(i, "") if isinstance(i, str) else i for i in items]
    cur = max(0, min(default, len(rows) - 1))
    if ARGS.yes:
        return marks if marks is not None else cur
    if not UI["vt"]:
        if marks is None:
            return numbered(q, rows, cur, back)
        return [yes(label, m) for (label, _), m in zip(rows, marks)]
    filt = len(rows) > 9 and marks is None
    tips = "Up/Down move, " + ("Space toggle, Enter confirm" if marks is not None else "Enter select") + \
        (", type to filter" if filt else "") + (", Esc back" if back else "")
    query, top, drawn, out = "", 0, 0, sys.stdout
    out.write(f"{ESC}?25l")
    try:
        while True:
            view = [i for i, (lb, h) in enumerate(rows) if query.lower() in f"{lb} {h}".lower()]
            pos = view.index(cur) if cur in view else 0
            if view:
                cur = view[pos]
            top = min(max(top, pos - PAGE + 1), pos)
            lines = [fit(("? ", "32;1"), (q, "1"), ("   " + tips, "90"))]
            if filt:
                lines.append(fit(("  filter: ", "90"), (query + "_", "36")))
            for i in view[top:top + PAGE]:
                label, hint = rows[i]
                box = ("[x] " if marks[i] else "[ ] ") if marks is not None else ""
                on = i == cur
                lines.append(fit(("  > " if on else "    ", "36;1"), (box + label, "36;1" if on else ""),
                                 (f"  {hint}" if hint else "", "90")))
            if not view:
                lines.append(fit(("    nothing matches; Backspace to edit the filter", "33")))
            elif len(view) > PAGE:
                lines.append(fit((f"    {pos + 1} of {len(view)}", "90")))
            out.write((lines_up(drawn) if drawn else "") + f"{ESC}J" + "\n".join(lines) + "\n")
            out.flush()
            drawn = len(lines)
            k = key()
            if k in ("up", "down", "left", "right", "home", "end", "pgup", "pgdn") and view:
                n = len(view)
                pos = {"up": pos - 1, "left": pos - 1, "down": pos + 1, "right": pos + 1, "home": 0, "end": n - 1,
                       "pgup": max(0, pos - PAGE), "pgdn": min(n - 1, pos + PAGE)}[k] % n
                cur = view[pos]
            elif k == "space" and marks is not None:
                marks[cur] = not marks[cur]
            elif k == "enter" and view:
                break
            elif k == "esc" and filt and query:
                query = ""
            elif k == "esc" and back:
                cur = None
                break
            elif filt and k == "back":
                query = query[:-1]
            elif filt and len(k) == 1 and k.isprintable():
                query += k
            elif marks is None and hot and k.lower() in hot:
                cur = hot[k.lower()]
                break
            elif marks is None and len(k) == 1 and k.isdigit() and 1 <= int(k) <= len(rows):
                cur = int(k) - 1
                break
    finally:
        out.write((lines_up(drawn) if drawn else "") + f"{ESC}J{ESC}?25h")
        out.flush()
    if marks is not None:
        picked = ", ".join(rows[i][0] for i, m in enumerate(marks) if m) or "nothing"
        print(fit(("+ ", "32;1"), (q, "1"), ("  " + picked, "36")))
        return marks
    if cur is not None:
        print(fit(("+ ", "32;1"), (q, "1"), ("  " + rows[cur][0], "36")))
    return cur


def ask(q, default="", shown=None):
    """Text question with a default answer (Enter). With --yes returns the default. shown: how to display it."""
    if ARGS.yes:
        return default
    hint = shown if shown is not None else default
    prompt = (c("? ", "32;1") + c(q, "1") + (c(f" ({hint})", "90") if hint else "") + " ") if UI["vt"] else \
        f"{q}{f' [{hint}]' if hint else ''}: "
    try:
        a = input(prompt).strip()
    except EOFError:
        return default
    return a or default


def yes(q, default=True):
    """Yes/no: arrows, or the y / n key."""
    if UI["vt"] or ARGS.yes:
        return select(q, ["Yes", "No"], 0 if default else 1, hot={"y": 0, "n": 1}) == 0
    a = ask(f"{q} ({'Y/n' if default else 'y/N'})", "", "").lower()
    return default if not a else a[0] in "y1"


# ---------- network ----------

def is_local(host):
    """Address on the own network (localhost, 192.168.x.x, 10.x ...): reached without the system proxy."""
    if host in ("localhost", ""):
        return True
    with suppress(ValueError):
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    return "." not in host


def split_addr(addr):
    """'192.168.0.10:1234', 'http://host/v1/chat/completions' -> (scheme, host, port|None, path) or None."""
    return servers.split_addr(addr)


def candidates(addr, ports=None):
    """URLs to try: no port -> known ports (and 80), no path -> /v1 and the root."""
    return servers.candidates(addr, ports, PORTS)


def why(e):
    """Human-readable reason why the server did not answer."""
    e = getattr(e, "reason", e)
    if isinstance(e, ConnectionRefusedError):
        return "port closed: the server is not running or listens on 127.0.0.1 only"
    if isinstance(e, (TimeoutError, socket.timeout)):
        return "no answer: the computer is off, wrong IP, or a firewall blocks it"
    if isinstance(e, socket.gaierror):
        return "host name / address not found"
    if isinstance(e, json.JSONDecodeError):
        return "answers, but it is not an OpenAI-compatible API"
    return f"{type(e).__name__}: {e}"


def http(url, key="", body=None, timeout=4):
    """GET/POST JSON. Local addresses bypass the system proxy."""
    head = {**UA, **(servers.auth_headers(url, key) if key != "local" else {"Authorization": "Bearer local"}),
            **({"Content-Type": "application/json"} if body is not None else {})}
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(), headers=head)
    host = urllib.parse.urlsplit(url).hostname or ""
    with (NOPROXY.open if is_local(host) else urllib.request.urlopen)(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def probe(base, key="", timeout=4):
    """GET base/models -> (True, [models]) | (True, None): server is there but wants a key | (False, reason)."""
    try:
        data = http(base.rstrip("/") + "/models", key, timeout=timeout)
    except urllib.error.HTTPError as e:
        return (True, None) if e.code in (401, 403) else (False, f"HTTP {e.code}")
    except Exception as e:
        return False, why(e)
    items = data.get("data", data.get("models")) if isinstance(data, dict) else None
    if not isinstance(items, list):
        return False, "answers, but it is not an OpenAI-compatible API"
    return True, [m.get("id") or m.get("name") for m in items if isinstance(m, dict) and (m.get("id") or m.get("name"))]


def probe_all(urls, key="", timeout=4):
    """Checks the URLs in parallel, keeping their order: [(url, ok, models|reason)]."""
    with cf.ThreadPoolExecutor(max(1, min(32, len(urls)))) as ex:
        return [(u, *r) for u, r in zip(urls, ex.map(lambda u: probe(u, key, timeout), urls))]


def hints(host):
    """What to check when the server does not answer."""
    say("What to check:")
    if host in ("localhost", "127.0.0.1", "::1"):
        say(" - is the model server running? Strata: strata launch (from the Strata folder: bin\\strata.cmd launch)")
        say("   LM Studio: Developer -> Start Server; Ollama: tray icon / ollama serve; llama.cpp: llama-server -m model.gguf")
        return
    say(f" - is the computer reachable?  ping {host}")
    say(" - the server on that computer listens on the network, not only on 127.0.0.1:")
    say("     Strata:    Serving -> allow other devices (port 8080)")
    say("     LM Studio: Developer -> Settings -> Serve on Local Network (port 1234)")
    say("     Ollama:    environment variable OLLAMA_HOST=0.0.0.0, then restart Ollama (port 11434)")
    say("     llama.cpp: llama-server --host 0.0.0.0 --port 8080")
    say(" - Windows Firewall on that computer allows incoming connections on that port")


def ask_key(key, need=False):
    """Asks for the API key; a saved key is never shown in full."""
    shown = "" if key in ("", "local") else "saved ..." + key[-4:]
    while True:
        k = ask("API key" + ("" if need else " (Enter = no key)"), key if shown else "", shown)
        if k or not need or ARGS.yes:
            return k or "local"
        say("this server requires a key", "warn")


def later(what, url):
    """Server did not answer: continue with its address (default) or go back. -> True = save it."""
    if ARGS.yes:
        say(f"saving {url}; the agent connects when {what} is running", "warn")
        return True
    n = select("What now?", [(f"Continue: save {url}", f"I will start {what} later"),
                             ("Check again", ""), ("Back", "choose another server")], 0)
    if n == 0:
        say(f"saved; when {what} is running just start katana (change it later: katana configure)")
    return {0: True, 1: None}.get(n, False)


def connect(addr, key, ports=None):
    """Finds a working URL for the typed address -> (url, key, models|None) or None (try another one).

    A server that does not answer can still be saved: it may simply not be started yet."""
    urls = candidates(addr, ports)
    if not urls:
        say(f"cannot parse address '{addr}'. Example: 192.168.0.10 or http://192.168.0.10:1234/v1", "err")
        return None
    while True:
        say(f"checking {addr} ...")
        res = probe_all(urls, key)
        for url, ok, models in res:
            for _ in range(3):
                if not ok or models is not None or ARGS.yes:
                    break
                say(f"{url} answers but asks for an API key (or the key is wrong)", "warn")
                key = ask_key("", need=True)
                ok, models = probe(url, key)
            if ok:
                say(f"server answers: {url}" + (f" ({len(models)} models)" if models else ""), "ok")
                return url, key, models
        say("no answer:", "warn")
        for reason in dict.fromkeys(r for _, _, r in res):
            say(f" - {reason}")
        hints(split_addr(addr)[1])
        go = later("the server", urls[0])
        if go is not None:
            return (urls[0], key, None) if go else None


def pick_found(found, key):
    """Choice among the servers found [(url, models)]."""
    if len(found) == 1:
        url, models = found[0]
        say(f"found: {url}" + (f" ({len(models)} models)" if models else ""), "ok")
        return url, key, models
    n = select("Several servers found", [(url, f"{PORTS.get(split_addr(url)[2], 'server')}, {len(models or [])} models")
                                         for url, models in found], 0, back=True)
    return None if n is None else (found[n][0], key, found[n][1])


def strata_installed():
    """Strata on this PC that can run (the strata command, its sources / terminal install, the desktop app).
    Its data folder ~/.strata alone is no install: a first setup that never finished leaves it behind."""
    return bool(servers.strata_program())


def strata_key():
    """API key the Strata app serves with (Serving -> API key); None = no key (the Strata default)."""
    with suppress(Exception):
        d = json.loads((Path.home() / ".strata" / "data" / "state.json").read_text(encoding="utf-8-sig"))
        k = (d.get("serving") or {}).get("apiKey")
        return str(k) if k else None
    return None


def pick_strata(key):
    """Strata on this PC: fixed address, model and context are taken from Strata when the agent starts.

    Setup does not need Strata running; it only tells how to start it."""
    key = strata_key() or key
    while True:
        ok, models = probe(STRATA_URL, key, 3)
        if ok and models is None and not ARGS.yes:
            say("Strata answers but asks for an API key (Strata app: Serving -> API key)", "warn")
            key = ask_key("", need=True)
            continue
        if ok:
            say(f"Strata answers: {STRATA_URL}" + (f" (model {models[0]})" if models and len(models) == 1 else ""), "ok")
            return STRATA_URL, key, models
        say(f"Strata is not answering on {STRATA_URL} yet", "warn")
        if strata_installed():
            say("start it: strata launch (in the Strata folder: bin\\strata.cmd launch)")
        else:
            say(f"Strata is not installed on this PC; get it here: {STRATA_HOME}")
        go = later("Strata", STRATA_URL)
        if go is not None:
            return (STRATA_URL, key, None) if go else None


def install_lmstudio():
    """Nothing is installed: LM Studio via winget (free, runs models locally)."""
    subprocess.run(["winget", "install", "-e", "--id", "ElementLabs.LMStudio",
                    "--accept-package-agreements", "--accept-source-agreements"])
    say("In LM Studio: download a model (Discover) and load it; then choose LM Studio here.")


def found_hint(x):
    """Menu hint of a detected server: what runs, or that it is installed and how it starts."""
    if x.get("need_key"):
        return "running, asks for an API key"
    if x.get("running"):
        models = x.get("models") or []
        what = x.get("loaded") or (models[0] if len(models) == 1 else f"{len(models)} models")
        return f"running: {what}" + (f", context {x['ctx']}" if x.get("ctx") else "")
    return "installed, not running - the address is saved, start it yourself later"


def use_found(x, key):
    """A server from the scan -> (url, key, models|None). Setup never starts a server: one that is not running
    is saved as is, and the user is told how to start it."""
    if x.get("running"):
        if x.get("need_key"):
            return connect(x["base"], ask_key("", need=True))
        say(f"{x['label']}: {x['base']}", "ok")
        return x["base"], key, x.get("models")
    say(f"saved {x['base']}; {x['label']} is not running now, katana connects once it is", "ok")
    say(f"to start it: {x.get('how') or 'open ' + x['label'] + ' and start its server'}")
    return x["base"], key, None


def local_nets():
    """Own IPv4 /24 subnets (192.168.0.0/24 etc.)."""
    ips = set()
    with suppress(OSError):
        ips.update(socket.gethostbyname_ex(socket.gethostname())[2])
    with suppress(OSError), socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
    nets = set()
    for ip in ips:
        with suppress(ValueError):
            a = ipaddress.ip_address(ip)
            if a.is_private and not a.is_loopback and not a.is_link_local:
                nets.add(ipaddress.ip_network(f"{ip}/24", strict=False))
    return sorted(nets, key=str)


def port_open(ip, port, timeout=0.5):
    with suppress(OSError), socket.create_connection((ip, port), timeout):
        return True
    return False


def pick_lan(key):
    """Scans the own subnets on the known ports and lists the OpenAI-compatible servers found."""
    nets = local_nets()
    if not nets:
        say("no local network found; enter the IP manually", "warn")
        return None
    say(f"scanning {', '.join(map(str, nets))}, ports {', '.join(map(str, PORTS))} (5-15 s) ...")
    targets = [(str(ip), p) for n in nets for ip in n.hosts() for p in PORTS]
    with cf.ThreadPoolExecutor(256) as ex:
        opened = [t for t, ok in zip(targets, ex.map(lambda t: port_open(*t), targets)) if ok]
    urls = [f"http://{ip}:{p}/v1" for ip, p in opened]
    found = [(u, m) for u, ok, m in probe_all(urls, key) if ok] if urls else []
    if found:
        return pick_found(found, key)
    say("no model servers found on the network", "warn")
    hints("<IP of the model computer>")
    return None


def is_strata(url):
    return (url or "").rstrip("/") in (STRATA_URL, STRATA_URL.replace("127.0.0.1", "localhost"))


def same_url(a, b):
    """The same server whatever the spelling (localhost / 127.0.0.1, a trailing slash)."""
    def norm(u):
        return str(u or "").rstrip("/").replace("://localhost", "://127.0.0.1").lower()
    return norm(a) == norm(b)


def default_row(opts, had):
    """Enter on the first screen: the current server if it runs, else what runs (Strata first), else the current
    server (kept even when another one is only installed here), else what is installed (Strata first), else Strata
    (recommended)."""
    rows = [(i, x) for i, (what, x, _, _) in enumerate(opts) if what == "found"]
    tests = (lambda x: had and x.get("running") and same_url(had, x["base"]),
             lambda x: x.get("running") and x["kind"] == "strata", lambda x: x.get("running"),
             lambda x: had and same_url(had, x["base"]),
             lambda x: not had and x["kind"] == "strata", lambda x: not had)
    for test in tests:
        for i, x in rows:
            if test(x):
                return i
    # a saved server (maybe on another PC) wins over one that is only installed here: --yes updates kept switching
    for want in (("keep", "strata") if had else ("strata",)):
        for i, o in enumerate(opts):
            if o[0] == want:
                return i
    return 0


def choose_server(cur):
    """The main question: where the model runs. -> (base_url, api_key, models|None, kind).

    What runs or is installed on this PC (Strata, LM Studio, Ollama, llama.cpp, Jan, vLLM ...) is found first and
    offered at the top; a server that is installed but not running is started from here."""
    key = ARGS.api_key or cur.get("api_key") or "local"
    if ARGS.base_url:
        if ARGS.yes and (not candidates(ARGS.base_url) or re.search(r"\s", ARGS.base_url.strip())):
            sys.exit(f"--base-url {ARGS.base_url!r} is not a server address (e.g. 192.168.0.10:1234 or "
                     "http://host:8080/v1)")
        strata = bool(candidates(ARGS.base_url)) and is_strata(candidates(ARGS.base_url)[0])
        res = pick_strata(key) if strata else connect(ARGS.base_url, key)
        if res or ARGS.yes:
            res = res or (ARGS.base_url, key, None)
            kind = "strata" if strata else servers.kind_of(res[0], res[1]) if res[2] is not None else ""
            return (*res, kind)
    had = cur.get("base_url")
    while True:
        say("looking for model servers on this computer ...")
        found = servers.scan(strata_key() or key)
        section("Where does the model run?")
        opts = [("found", x, x["label"] + " on this computer", found_hint(x)) for x in found]
        if not any(x["kind"] == "strata" for x in found):
            opts.append(("strata", None, "Strata on this computer",
                         ("installed, not running" if strata_installed() else "not installed, get it later") +
                         # Linux / macOS: Strata is no default there; LM Studio / Ollama show up above when present
                         ("  (recommended)" if os.name == "nt" or strata_installed() else "")))
        if had and not is_strata(had) and not any(same_url(had, x["base"]) for x in found):
            opts.append(("keep", None, "Keep the current server", had))
        if not found and shutil.which("winget") and not ARGS.yes:
            opts.append(("lmstudio", None, "Install LM Studio (free, runs models on this PC)", "winget"))
        opts += [("rescan", None, "Look again on this computer", "after starting a server"),
                 ("ip", None, "Another computer on the network", "enter its IP, e.g. 192.168.0.10"),
                 ("scan", None, "Scan the local network for servers", "5-15 s"),
                 ("url", None, "Enter the API URL", "http://... or https://..."),
                 ("cloud", None, "Cloud API", CLOUD_HINT)]
        n = select("Model server", [(label, hint) for _, _, label, hint in opts], default_row(opts, had))
        what, item = opts[n][0], opts[n][1]
        res, kind = None, ""
        if what == "found":
            res, kind = use_found(item, key), item["kind"]
        elif what == "strata":
            res, kind = pick_strata(key), "strata"
        elif what == "rescan":
            continue
        elif what == "lmstudio":
            install_lmstudio()
            continue
        elif what == "keep":
            res = connect(had, key)
        elif what == "ip":
            addr = ask("IP or name of the model computer (port optional: 192.168.0.10:8080)")
            p = split_addr(addr) if addr else None
            ports = None
            if p and not p[2] and not p[3]:
                port = ask("Server port (Enter = try " + ", ".join(f"{k} {v}" for k, v in PORTS.items()) + ")")
                ports = [int(port)] if port.isdigit() else None
            res = connect(addr, key, ports) if addr else None
        elif what == "scan":
            res = pick_lan(key)
        elif what == "url":
            addr = ask("API URL (e.g. http://192.168.0.10:8080/v1 or https://api.example.com/v1)")
            res = connect(addr, ask_key(key)) if addr else None
        elif what == "cloud":
            url = pick_cloud(had)
            if not url:
                continue
            res, kind = connect(url, ask_key(key if had and same_url(had, url) else "", need=True)), servers.cloud_kind(url)
        if res:
            if not kind and res[2] is not None:
                kind = servers.kind_of(res[0], res[1])
            if kind:
                say(f"server type: {servers.LABELS.get(kind, kind)}", "ok")
            return (*res, kind)
        if ARGS.yes:
            return STRATA_URL, key, None, "strata"


def pick_cloud(had):
    """Cloud API provider -> its base URL, or None (Esc: back to the server list)."""
    names = list(CLOUD)
    now = next((i for i, n in enumerate(names) if had and same_url(had, CLOUD[n])), 0)
    n = select("Cloud API (an API key from the provider's site is needed)",
               [(name, CLOUD[name]) for name in names], now, back=True)
    return None if n is None else CLOUD[names[n]]


def choose_model(models, cur, kind="", base="", key=""):
    """Model: from the server list, otherwise typed by hand. None = not pinned: the agent takes the server's model.

    Strata and a one-model llama.cpp: not pinned, switching the model there needs no setup. LM Studio and
    Ollama list every downloaded model and load whichever a request names (the cache is lost): pinned, the
    loaded one is the default."""
    if ARGS.model:
        return ARGS.model
    if kind == "strata" or (kind == "llamacpp" and models and len(models) == 1):
        now = f" (now: {models[0]})" if models and len(models) == 1 else ""
        say(f"model: auto - the one loaded in {servers.LABELS[kind]}{now}; switch it there, no setup needed", "ok")
        return None
    was = cur.get("model") or "local"
    if not models:
        return ask("Model name (as on the server; LM Studio / llama.cpp accept 'local')", was)
    if len(models) == 1:
        say(f"model: {models[0]}", "ok")
        return models[0]
    loaded = servers.loaded_model(base, key, kind) if base else None
    pref = was if was in models else loaded if loaded in models else models[0]
    if ARGS.yes:
        return pref
    rows = [(m, ", ".join(x for x in ("loaded" if m == loaded else "", "current" if m == was else "") if x))
            for m in models] + [("Type another name ...", "")]
    n = select("Model", rows, models.index(pref))
    return models[n] if n < len(models) else ask("Model name", was)


def tune_server(kind, base, key, model, ctx):
    """What the server needs so the prompt cache holds as on Strata: a window as large as the agent uses, the
    model kept loaded. Ollama is fixed from here (user environment variables); for the others setup says how."""
    real = servers.context(base, key, kind, model) if kind else None
    tips = servers.advice(kind, real, ctx)
    if not tips:
        return
    section("Prompt cache")
    for tip in tips:
        say(tip, "warn")
    if kind == "ollama" and servers.is_local(split_addr(base)[1]) and \
            yes(f"Set OLLAMA_CONTEXT_LENGTH={ctx} and OLLAMA_KEEP_ALIVE=30m for your user?", True):
        try:
            servers.set_user_env({"OLLAMA_CONTEXT_LENGTH": ctx, "OLLAMA_KEEP_ALIVE": "30m"})
            say("set; restart Ollama (tray icon -> Quit Ollama, then start it again) to apply", "ok")
        except OSError as e:
            say(f"not set: {e}", "warn")


def choose_ctx(base, key, model, cur, kind="", online=True):
    """Context size: the server's value if it reports one, otherwise the previous value / 32768.

    For Strata, llama.cpp and a cloud API nothing is asked: the agent finds the real window at every start, the
    saved number is only the fallback while the server is not reachable."""
    if ARGS.ctx:
        return ARGS.ctx
    n = servers.context(base, key, kind, model) if online else None
    if kind in servers.CLOUD_KINDS:         # not the previous value: it is another server's window
        n = n or servers.cloud_ctx(model)[0]
        say(f"context: auto - set by the model ({n} tokens)", "ok")
        return n
    if kind in ("strata", "llamacpp"):
        say(f"context: auto - read from {servers.LABELS[kind]} at every start{f' (now {n} tokens)' if n else ''}", "ok")
        return n or cur.get("ctx") or 32768
    if n:
        say(f"context allocated by the server: {n} tokens", "ok")
    elif kind == "ollama":
        say("Ollama: the context is set on the server (OLLAMA_CONTEXT_LENGTH); choose the size it should use")
    best = n or cur.get("ctx") or 32768
    sizes = sorted(set(CTX_SIZES) | {best})
    rows = [(f"{s} tokens", "reported by the server" if s == n else "current" if s == cur.get("ctx") else "")
            for s in sizes] + [("Other ...", "")]
    i = select("Model context size", rows, sizes.index(best))
    if i < len(sizes):
        return sizes[i]
    while True:
        a = ask("Context size in tokens", str(best))
        if a.isdigit() and int(a) >= 2048:
            return int(a)
        say("enter a number of at least 2048, e.g. 32768", "warn")


def chat_test(base, key, model):
    """A short request to the model: checks that the model name is right and the server really generates."""
    say("waiting for the model (the first request may load the model, up to 2 minutes) ...")
    try:
        http(base.rstrip("/") + "/chat/completions", key,
             {"model": model, "messages": [{"role": "user", "content": "Say OK"}], "max_tokens": 16}, timeout=120)
        say("the model answers", "ok")
    except urllib.error.HTTPError as e:
        say(f"HTTP {e.code}: {e.read().decode('utf-8', 'replace')[:300]}", "err")
        say("most often: wrong model name, or the model is not loaded on the server")
    except Exception as e:
        say(why(e), "err")


# ---------- files ----------

def configs_dir(dest):
    """configs/ next to the program folder dest: every setting a person may change (katana/settings/configs.py). The
    copy this file runs from (--configure, a git copy) uses its own one, where its program looks."""
    return configs.DIR if dest.resolve() == HERE else dest.parent / "configs"


def load_cur(dest):
    """Current settings: configs/connection.json."""
    cur = {}
    file = configs_dir(dest) / "connection.json"
    with suppress(Exception):
        cur = {k: v for k, v in json.loads(file.read_text(encoding="utf-8-sig")).items() if v is not None}      # null: not set
    if cur.get("base_url"):
        say(f"current settings: {cur['base_url']}  model {cur.get('model', 'auto')}  context {cur.get('ctx', 32768)}")
    return cur


def choose_dir():
    """Install folder: --dir (or the default one) is the first answer, another one can be typed; --yes takes it."""
    first = Path(ARGS.dir).expanduser().resolve() if ARGS.dir else DEFAULT_DIR
    if ARGS.yes:
        return first
    section("Install folder")
    n = select("Install to", [(str(first), ("found: updates it; " if (first / PROGRAM / "install.py").exists() else
                                            "default; " if first == DEFAULT_DIR else "") +
                               f"settings stay in its configs folder, chats in {DATA_DIR}"),
                              ("Another folder ...", "")], 0)
    path = str(first) if n == 0 else ask("Folder", str(first))
    root = Path(path).expanduser().resolve()
    say(f"the program goes to {root / PROGRAM}; katana app.bat and katana CLI.bat to {root}" if WINDOWS else
        f"the program goes to {root / PROGRAM} (its launcher: {root / PROGRAM / 'bin' / 'katana'}); README.txt to {root}")
    return root


def window_page():
    """The window's page (ui/ of the repository, Angular), built into katana/webapp/ui. A release brings it
    built; from a git working copy it is built here when Node.js is on this computer.
    -> True when it is there and up to date."""
    built, source, npm = HERE / "katana" / "webapp" / "ui" / "index.html", HERE.parent / "ui", shutil.which("npm")
    if built.exists() and not any(f.stat().st_mtime > built.stat().st_mtime for f in (source / "src").rglob("*")):
        return True
    if not (source / "package.json").exists() or not npm:
        say("the window's page is not built: install Node.js, then run npm ci and npm run build in the ui folder", "warn")
        return False
    say("building the window's page (ui, a minute or two) ...")
    if (not (source / "node_modules" / "@angular" / "build").is_dir() and run_logged([npm, "ci"], cwd=source)) or \
            run_logged([npm, "run", "build"], cwd=source):
        say("the window's page did not build (see above): run npm ci and npm run build in the ui folder", "warn")
        return False
    say("the window's page is built", "ok")
    return True


def copy_files(dest):
    """Puts the agent files into dest. Data (sessions, memory) and configs/ are left alone, but for texts.csv:
    this version's texts with the person's own changes kept (texts.merge)."""
    window_page()
    if dest.resolve() == HERE:
        return
    say(f"copying files to {dest} ...")
    dest.mkdir(parents=True, exist_ok=True)
    before = texts.rows_of(dest / "katana" / "texts.csv")      # the texts the configs copy was made from
    for f in ("local_agent.py", "system_prompt.md", "install.py", "install_gui.py"):
        if (HERE / f).exists():
            shutil.copy2(HERE / f, dest / f)
    pkg = dest / "katana"
    if (pkg / "version.py").exists():
        shutil.rmtree(pkg, ignore_errors=True)   # no stale modules from an older version
    shutil.copytree(HERE / "katana", pkg, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    write_texts(dest, before)
    if (SRC_DESKTOP / "electron").is_dir():          # the app window (see app_window)
        shutil.copytree(SRC_DESKTOP, dest / "desktop", dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "node_modules"))
    say("program files copied", "ok")


# The "katana app" shortcuts, when Electron is not here to make them (desktop/electron/main.js, createShortcuts).
APP_LINKS = r"""
$folders = if ($env:MX_LINKS) { $env:MX_LINKS -split '\|' } else { 'Desktop', 'Programs' | ForEach-Object { [Environment]::GetFolderPath($_) } }
foreach ($d in $folders) {
    $l = (New-Object -COM WScript.Shell).CreateShortcut((Join-Path $d 'katana app.lnk'))
    $l.TargetPath = $env:MX_PY; $l.Arguments = '"' + $env:MX_AGENT + '" --app'; $l.WindowStyle = 1
    $l.WorkingDirectory = Split-Path $env:MX_AGENT; $l.IconLocation = $env:MX_ICON + ',0'
    $l.Description = 'katana in its own window'; $l.Save()
}
exit 0
"""


def app_links(dest, folders=()):
    """Makes the "katana app" shortcuts on the desktop and in Start (or in folders) -> True when it worked."""
    env = {**os.environ, "MX_PY": windowless_python(), "MX_AGENT": str(dest / "local_agent.py"),
           "MX_ICON": str(dest / "desktop" / "katana.ico"), "MX_LINKS": "|".join(folders)}
    r = subprocess.run(["powershell", "-NoProfile", "-Command", APP_LINKS], env=env, capture_output=True, text=True,
                       errors="replace")
    if r.returncode or r.stderr.strip():
        say(f"app shortcuts: {(r.stderr or r.stdout).strip()[:300]}", "warn")
        return False
    return True


def app_window(dest, shortcuts, download=True):
    """The app window (desktop/electron) for this computer: Electron is downloaded once, into a folder every
    install shares (katana/webapp/electron.py), so an update downloads it only when its version changes.
    Windows: the "katana app" shortcuts on the desktop and in Start, when asked. Linux / macOS: their app menu
    entries come from shortcut(). Nothing here stops setup: without Electron, katana app opens the web browser."""
    app_dir = dest / "desktop" / "electron"
    if not (app_dir / "main.js").exists():
        return
    from katana.webapp import electron
    program = electron.install(app_dir, say) if download else electron.find(app_dir)
    if program is None:
        if shortcuts and WINDOWS:
            app_links(dest)
        say("the app window is not downloaded yet: it is, at the first start of katana app (the CLI works without "
            "it)", "warn")
        return
    if not (shortcuts and WINDOWS):
        say("katana app window ready", "ok")
        return
    try:
        ok = subprocess.run([str(program), str(app_dir), "--create-shortcuts", f"--python={program_python(dest)}",
                             f"--agent={dest / 'local_agent.py'}"], capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.SubprocessError):       # Windows does not let it run
        ok = False
    if ok or app_links(dest):
        say("katana app window ready: \"katana app\" on the desktop and in Start", "ok")


def run_logged(cmd, env=None, cwd=None):
    """Runs a command, its output line by line into say() (console, setup window and log) -> exit code."""
    env = {**(env or os.environ), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", env=env, cwd=cwd)
    except OSError as e:
        say(f"{cmd[0]}: {e}")
        return 1
    for line in p.stdout:
        if line.strip():
            say(line.rstrip())
    return p.wait()


def install_deps(dest=None):
    """pip install of the dependencies into the Python that runs the installer. -> True when they import.
    Linux / macOS, for an install (dest = <root>/program): into its own venv <program>/.venv (made here)."""
    py = sys.executable
    if not WINDOWS and dest is not None and dest.name == PROGRAM and not is_checkout(dest):
        venv = ensure_venv(dest)
        if venv is None:
            return False
        py = str(venv)
    say("installing Python packages (needs internet, 1-2 minutes) ...")
    # Linux / macOS: uv pip first when uv is there (the same packages, much quicker); pip when it fails
    if WINDOWS or not find_uv() or pip_install(py, DEPS):
        if subprocess.run([py, "-m", "pip", "--version"], capture_output=True).returncode:
            run_logged([py, "-m", "ensurepip", "--upgrade"])
        pip = [py, "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", "--no-input",
               "--progress-bar", "off", "-q"]
        if run_logged(pip + DEPS) and (WINDOWS or not in_venv(py)):
            say("trying again as a per-user install (--user) ...")
            run_logged(pip + ["--user"] + DEPS)
    r = subprocess.run([py, "-c", CHECK_IMPORTS], capture_output=True, text=True)
    if r.returncode == 0:
        say("Python packages installed", "ok")
        return True
    say(f"Python packages are missing: {(r.stderr.strip().splitlines() or ['?'])[-1]}", "err")
    if not WINDOWS and not in_venv(py):
        say("this Python may take no packages (PEP 668, 'externally-managed-environment'): run it in a venv - "
            "python3 -m venv ~/.venvs/katana && ~/.venvs/katana/bin/python install.py ...", "warn")
    say("check the internet connection (a proxy? set HTTPS_PROXY) and run setup again; the details are in "
        f"{LOG}")
    return False


def write_texts(dest, before):
    """configs/texts.csv: every text of the interface, to change by hand (a new language is one more column)."""
    mine = configs_dir(dest) / "texts.csv"
    rows = texts.merge(before, texts.rows_of(mine), texts.rows_of(dest / "katana" / "texts.csv"))
    if rows:
        with suppress(OSError):
            texts.write_rows(rows, mine)


def write_config(dest, cur, base, key, model, ctx, kind=""):
    """configs/connection.json (other keys are kept; model None = taken from the server). "server": the kind, so a run does not have to find it out."""
    cfg = {**cur, "base_url": base, "api_key": key, "model": model, "ctx": ctx, "server": kind}
    for k in ("model", "server"):
        if not cfg[k]:
            cfg.pop(k)
    file = configs_dir(dest) / "connection.json"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
    say(f"settings saved: {file}", "ok")


def write_strata_settings(dest):
    """First install with Strata: configs/settings.json with the model profiles (never touches one that sets anything)."""
    f = configs_dir(dest) / "settings.json"
    with suppress(OSError, ValueError):
        now = sections.read(f)
        if set(now) - {"$schema", "version"}:
            return
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({**now, **STRATA_SETTINGS}, indent=2), encoding="utf-8")
        say(f"model profiles for Strata: {f}", "ok")


LAUNCH = r'''@echo off
chcp 65001 >nul
rem katana CLI: the agent in a terminal window. Started from a CMD it works in that folder; double-clicked
rem (or from the shortcut / Start) it works in Documents\katana. From any folder: type katana.
set "PY={py}"
if not exist "%PY%" set "PY=python"
set "WD=%CD%"
if /i "%CD%\"=="%~dp0" set "WD=%USERPROFILE%\Documents\katana"
if /i "%CD%"=="%SystemRoot%\System32" set "WD=%USERPROFILE%\Documents\katana"
if not exist "%WD%" mkdir "%WD%"
rem a drive root ("C:\") ends in a backslash, which would eat the closing quote of -d "%WD%"
if "%WD:~-1%"=="\" set "WD=%WD%."
rem goto, not ( ) blocks: a ")" in a path (C:\Users\John (Work), C:\Program Files (x86)) would end a block.
where wt >nul 2>nul
if errorlevel 1 goto console
start "" wt -w new --title "katana" -d "%WD%" "%PY%" "%~dp0program\local_agent.py"
exit /b 0
:console
rem cmd /k drops the outer quotes; ^" keeps them out of this line's own quoting, so "&" in a path stays quoted.
start "katana" /d "%WD%" cmd /k ^""%PY%" "%~dp0program\local_agent.py"^"
'''
CONFIGURE = r'''@echo off
chcp 65001 >nul
title katana - model server
set "PY={py}"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0..\install.py" --configure
if errorlevel 1 pause
'''
APP_LAUNCH = r'''@echo off
rem katana app: the agent in its own window (chats, projects, a terminal and a browser).
rem Same as the "katana app" shortcut; from any folder: katana app
start "" "{pyw}" "%~dp0program\local_agent.py" --app %*
'''


KATANA = r'''@echo off
rem katana: the agent in the window you typed it in, working in the folder you are in.
rem   katana                   the terminal agent        katana --print "prompt"   headless
rem   katana app               the app window            katana configure          change the model server
rem   katana shortcuts         make the desktop / Start shortcuts again
rem   katana uninstall         remove this install (--purge: also chats and settings)
rem setlocal: PY does not leak into the caller's CMD; the caller's code page comes back on exit.
rem goto, not ( ) blocks: a ")" in the prompt would end a block.
setlocal
for /f "tokens=2 delims=:." %%c in ('chcp') do set "CP=%%c"
chcp 65001 >nul
set "PY={py}"
if not exist "%PY%" set "PY=python"
if /i "%~1"=="configure" goto configure
if /i "%~1"=="shortcuts" goto shortcuts
if /i "%~1"=="uninstall" goto uninstall
if /i "%~1"=="app" goto app
"%PY%" "%~dp0..\local_agent.py" %*
set "RC=%errorlevel%"
goto done
:configure
"%PY%" "%~dp0..\install.py" --configure
set "RC=%errorlevel%"
goto done
:shortcuts
"%PY%" "%~dp0..\install.py" --launchers --no-path
set "RC=%errorlevel%"
:done
if defined CP chcp %CP% >nul
exit /b %RC%
:app
"%PY%" "%~dp0..\local_agent.py" --app %2 %3 %4 %5 %6
set "RC=%errorlevel%"
goto done
:uninstall
rem This file is deleted while it runs: one line, and (goto) leaves it without reading it again (exit /b alone
rem printed "The system cannot find the path specified" twice).
"%PY%" "%~dp0..\install.py" --uninstall %2 %3 & chcp %CP% >nul & (goto) 2>nul & exit /b
'''

# double-click remover; the call is the last line, since install.py deletes this file while it runs. chcp first:
# cmd reads each line in the console code page, and the Python path may be non-ASCII (a Cyrillic user name).
UNINSTALL_BAT = ('@chcp 65001 >nul' + chr(10) +
                 '@"{py}" "%~dp0..\\install.py" --uninstall %* & pause & (goto) 2>nul' + chr(10))   # CR: write_text

README = """katana
=========

Start it with one of the two files in this folder:

  katana app.bat   the app: its own window with chats, projects, a terminal and a browser
  katana CLI.bat   the CLI: the same agent in a terminal window

configs\\ holds every setting, and nothing else - change them by hand, in the app, or ask the agent to:
  a file for each section of Settings, with every option in it: general.json, chat.json, connection.json (the
  model server), answers.json, cloud.json, tools.json (outside agents), mcp.json, hooks.json, permissions.json,
  voice.json, browser.json. NAME.schema.json next to it tells what each option means and its default.
  Also there: settings.json (rare options that are not in the window), app-config.json (the window's list of
  projects), models.json (every program - Basalt, Ollama, LM Studio, llama.cpp, your
  engines - its models and its active one; add a model by hand), engines.json (the engines and how each one
  starts; add one by hand), launch.json (Start models: program files, model folders, ways to start),
  trusted_folders.json, texts.csv (every text of the interface: a new language is one more column).
Everything else is in program\\ - there is nothing to open there.
Your chats and memory are in {home}. Settings and chats are kept when you install again or update.

SHORTCUTS
  Setup puts "katana app" and "katana CLI" on the desktop and in the Start menu.
  Deleted one? Any of these brings them back:
    - type  katana shortcuts  in CMD or PowerShell
    - or double-click  program\\bin\\shortcuts.bat
    - or just start the .bat files above directly

FROM ANY FOLDER (setup adds program\\bin to PATH; open a NEW CMD or PowerShell window)
  katana                   the CLI, working in the folder you are in
  katana app               the app window
  katana --print "prompt"  one answer without the UI (for scripts)
  katana configure         change the model server / model
  katana shortcuts         make the shortcuts again
  Without PATH:  "{root}\\program\\bin\\katana.bat" app

THE MODEL SERVER
  katana talks to a model server on this PC or the network (Strata, LM Studio, Ollama, llama.cpp ...).
  Change it: katana configure, program\\bin\\configure.bat, or in the app: Settings - Connection.

BROWSER EXTENSION (the agent in your own Chrome / Edge)
  In the app: Settings - Browser: turn it on, then "Open the step-by-step guide" shows how to
  load it in Chrome / Edge, with the exact folder. The folder is:
    {root}\\program\\katana\\chrome\\extension
  After an update click the round arrow on the extension card in chrome://extensions once.

UPDATE: run the installer again (same folder).
UNINSTALL: type  katana uninstall  (or double-click program\\bin\\uninstall.bat). It removes this folder, its
  shortcuts, its PATH entry and the browser bridge; configs\\ and your chats in {home} stay.
  katana uninstall --purge  removes them too.
"""

PROGRAM = "program"          # the folder with everything but the two launchers and README.txt
SHORTCUTS = r'''@echo off
chcp 65001 >nul
rem Makes the "katana app" and "katana CLI" shortcuts (desktop and Start menu) again.
set "PY={py}"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0..\install.py" --launchers --no-path
pause
'''


def write_launchers(dest):
    """dest = <root>\\program. The root gets only the two launchers and README.txt; katana.bat, configure.bat and
    shortcuts.bat live in program\\bin. Linux / macOS: program/bin/katana (a shell script) and README.txt."""
    if not WINDOWS:
        return write_posix_launchers(dest)
    root = dest.parent
    files = {root / "katana CLI.bat": LAUNCH, dest / "bin" / "katana.bat": KATANA,
             dest / "bin" / "configure.bat": CONFIGURE, dest / "bin" / "shortcuts.bat": SHORTCUTS,
             dest / "bin" / "uninstall.bat": UNINSTALL_BAT,
             root / "README.txt": README.replace("{root}", str(root)).replace("{home}", str(DATA_DIR))}
    if (dest / "desktop" / "electron").is_dir():
        files[root / "katana app.bat"] = APP_LAUNCH
    (dest / "bin").mkdir(parents=True, exist_ok=True)
    for path, text in files.items():
        path.write_text(text.replace("{pyw}", windowless_python()).replace("{py}", sys.executable),
                        encoding="utf-8", newline="\r\n")


def windowless_python():
    """pythonw.exe next to this python.exe: katana app starts from it without a console window."""
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    return str(pythonw) if pythonw.exists() else sys.executable


def shortcut(dest):
    """"katana CLI" shortcuts (desktop and Start) -> <root>\\katana CLI.bat. The "katana app" shortcuts are made by the
    window itself (app_window). Linux: the app menu entries; macOS: ~/Applications/katana.app."""
    if not WINDOWS:
        return posix_shortcuts(dest)
    root = dest.parent
    ps = ("foreach($f in 'Desktop','Programs'){"
          "$s=(New-Object -COM WScript.Shell).CreateShortcut([Environment]::GetFolderPath($f)+'\\katana CLI.lnk');"
          "$s.TargetPath=$env:MX_T;$s.WorkingDirectory=$env:MX_D;$s.Description='katana in a terminal';"
          "$s.IconLocation=$env:SystemRoot+'\\System32\\shell32.dll,13';$s.Save()}")
    env = {**os.environ, "MX_T": str(root / "katana CLI.bat"), "MX_D": str(root)}
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], env=env, capture_output=True, text=True,
                       errors="replace")
    if r.returncode == 0:
        say("\"katana CLI\" shortcut is on the desktop and in Start", "ok")
    else:
        say(f"shortcut not created: {r.stderr.strip()[:200]}", "warn")


def _norm(part):
    return os.path.expandvars(part.strip().strip('"')).rstrip("\\").lower()


def path_contains(cur, dest):
    """True when the user PATH already has the folder (no duplicate add on a rerun)."""
    want = str(dest).rstrip("\\").lower()
    return any(_norm(part) == want for part in (cur or "").split(";"))


def path_with_bin(cur, bin_dir):
    """The user PATH with bin_dir (where katana.bat is); None when it is there already."""
    if path_contains(cur, bin_dir):
        return None
    return ";".join([*(p for p in (cur or "").split(";") if p.strip()), str(bin_dir)])


def add_to_path(dest):
    """Put dest\\bin in the user PATH, so 'katana' works from any folder.
    Already open windows need a restart. winreg, not setx (cuts PATH at 1024 chars) and not [Environment]
    (expands %VARS% and saves PATH as REG_SZ). Linux / macOS: ~/.local/bin/katana (link_katana)."""
    if not WINDOWS:
        return link_katana(dest)
    import ctypes
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0,
                            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
            try:
                cur, kind = winreg.QueryValueEx(k, "Path")
            except FileNotFoundError:
                cur, kind = "", winreg.REG_EXPAND_SZ
            new = path_with_bin(cur, dest / "bin")
            if new is None:
                say("katana is already in PATH", "ok")
                return
            if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                kind = winreg.REG_EXPAND_SZ
            winreg.SetValueEx(k, "Path", 0, kind, new)
    except OSError as e:
        say(f"PATH not updated: {e}", "warn")
        return
    with suppress(Exception):   # WM_SETTINGCHANGE "Environment": Explorer picks up the new PATH for new windows
        ctypes.windll.user32.SendMessageTimeoutW(ctypes.c_void_p(0xFFFF), 0x1A, ctypes.c_void_p(0),
                                                 ctypes.c_wchar_p("Environment"), 2, 5000,
                                                 ctypes.byref(ctypes.c_size_t()))
    say(f"katana works from any folder now: open a new CMD window and type katana ({dest / 'bin'})", "ok")


# ---------- Linux / macOS: the venv, the katana shell script, ~/.local/bin, app menu entries / katana.app ----------

VENV = ".venv"               # <program>/.venv: the packages go there, not into the system Python (PEP 668)
MENU_FILES = ("katana.desktop", "katana-cli.desktop")
POSIX_KATANA = r"""#!/bin/sh
# katana: the katana agent in this terminal, working in the folder you are in.
#   katana                   the terminal agent        katana --print "prompt"   headless
#   katana app               the app window            katana configure          change the model server
#   katana shortcuts         make the app menu entries (Linux) / katana.app (macOS) again
#   katana uninstall         remove this install (--purge: also chats and settings)
#   katana --update          look for a newer release now and install it
# Written by setup (install.py); an update writes it again.
PROGRAM={program}
PY="$PROGRAM/.venv/bin/python"
[ -x "$PY" ] || PY={py}
[ -x "$PY" ] || PY=python3
case "$1" in
  app) shift; exec "$PY" "$PROGRAM/local_agent.py" --app "$@" ;;
  configure) shift; exec "$PY" "$PROGRAM/install.py" --configure "$@" ;;
  shortcuts) shift; exec "$PY" "$PROGRAM/install.py" --launchers --no-path "$@" ;;
  uninstall) shift; exec "$PY" "$PROGRAM/install.py" --uninstall "$@" ;;
esac
exec "$PY" "$PROGRAM/local_agent.py" "$@"
"""
# ~/.local/bin/katana when a symbolic link cannot be made there
LINK_WRAPPER = '#!/bin/sh\n# katana: the launcher of this install\nexec {katana} "$@"\n'
PATH_MARK = "# added by katana setup: katana from any folder (katana uninstall takes it out)"
# uv (https://docs.astral.sh/uv): when the Python running setup cannot make a venv (Debian / Ubuntu without
# python3-venv), uv and its own Python go to ~/.katana/uv - one download, no sudo; uv pip is used when it is there
UV_URL = "https://astral.sh/uv/install.sh"
UV_PYTHON = "3.12"
POSIX_README = """katana
=========

configs/ holds every setting, and nothing else - change them by hand, in the app, or ask the agent to. A file for
each section of Settings, with every option in it: general.json, chat.json, connection.json (the model server),
answers.json, cloud.json, tools.json, mcp.json, hooks.json, permissions.json, voice.json, browser.json;
NAME.schema.json next to it tells what each option means and its default. Also there: settings.json (rare
options), app-config.json, models.json, engines.json, launch.json, trusted_folders.json, texts.csv. Everything else is in program/ - there is nothing to open there. Your chats
and memory are in {home}. Settings and chats are kept when you install again or update.

START (in any terminal; setup links ~/.local/bin/katana to program/bin/katana)
  katana                   the CLI, working in the folder you are in
  katana app               the app: chats, projects, a terminal and a browser, in its own window (without a
                          desktop, as over SSH, in your web browser)
  katana --print "prompt"  one answer without the UI (for scripts)
  katana configure         change the model server / model
  katana shortcuts         make the app menu entries (Linux) / ~/Applications/katana.app (macOS) again
  katana --update          look for a newer release now (it also looks by itself once a day)
  Without ~/.local/bin in PATH:  "{root}/program/bin/katana" app
  "katana: command not found"? Add this line to ~/.bashrc or ~/.zshrc and open a new terminal:
    export PATH="$HOME/.local/bin:$PATH"

PYTHON
  katana runs in its own virtual environment, program/.venv (setup makes it and puts the packages there,
  not into the system Python). When the system Python cannot make one, setup gets uv and its own Python into
  ~/.katana/uv (no sudo).

THE APP WINDOW
  It is drawn by Electron, which setup downloads once for this computer into ~/.katana/electron.

THE MODEL SERVER
  katana talks to a model server on this computer or the network (Strata, LM Studio, Ollama, llama.cpp ...).
  Change it: katana configure, or in the app: Settings - Connection.

BROWSER EXTENSION (the agent in your own Chrome / Edge / Chromium)
  In the app: Settings - Browser: turn it on, then "Open the step-by-step guide". The folder is:
    {root}/program/katana/chrome/extension

UPDATE: automatic (Settings - General), katana --update, or run the installer again (same folder).
UNINSTALL: katana uninstall. It removes this folder, ~/.local/bin/katana, the app menu entries / katana.app and
  the browser bridge; your chats and settings in {home} stay. katana uninstall --purge removes them too.
"""


def user_home():
    """The home folder (a function, so the tests can give it a temporary one)."""
    return Path.home()


def xdg_data():
    return Path(os.environ.get("XDG_DATA_HOME") or user_home() / ".local" / "share")


def local_bin():
    return user_home() / ".local" / "bin"


def menu_dir():
    return xdg_data() / "applications"


def icon_path():
    return xdg_data() / "icons" / "hicolor" / "256x256" / "apps" / "katana.png"


def mac_app():
    return user_home() / "Applications" / "katana.app"


def venv_python(dest):
    return dest / VENV / "bin" / "python"


def in_venv(py):
    """py is the Python of a virtual environment (pip may install there)."""
    r = subprocess.run([str(py), "-c", "import sys; print(int(sys.prefix != sys.base_prefix))"],
                       capture_output=True, text=True)
    return r.stdout.strip() == "1"


def program_python(dest=None):
    """The Python the program runs on: the one running setup on Windows; on Linux / macOS the venv of the install
    in dest (<root>/program/.venv) when it has one."""
    if WINDOWS or dest is None:
        return sys.executable
    venv = venv_python(dest)
    return str(venv) if venv.exists() else sys.executable


def executable(path, text):
    """A text file with LF line ends and mode 755 (a script, a launcher)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    path.chmod(stat.S_IRWXU | stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH)


def uv_home():
    return DATA_DIR / "uv"


def uv_env(managed=False):
    """uv's settings: its Pythons next to it (managed: never a system Python that may lack venv)."""
    env = {**os.environ, "UV_PYTHON_INSTALL_DIR": str(uv_home() / "python"), "UV_NO_MODIFY_PATH": "1"}
    if managed:
        env["UV_PYTHON_PREFERENCE"] = "only-managed"
    return env


def find_uv(download=False):
    """uv from an earlier setup (~/.katana/uv), one on PATH, or (download) the official standalone installer
    into ~/.katana/uv -> its path, or None."""
    for u in (uv_home() / "uv", uv_home() / "bin" / "uv"):
        if u.is_file() and os.access(u, os.X_OK):
            return str(u)
    found = shutil.which("uv")
    if found or not download:
        return found
    say(f"getting uv, a Python manager (one program in {uv_home()}, no sudo) ...")
    script = uv_home() / "uv-installer.sh"
    try:
        uv_home().mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(urllib.request.Request(UV_URL, headers=UA), timeout=60) as r:
            script.write_bytes(r.read())
        run_logged(["sh", str(script)], env={**uv_env(), "UV_INSTALL_DIR": str(uv_home()),
                                            "INSTALLER_NO_MODIFY_PATH": "1"})
    except (OSError, urllib.error.URLError) as e:
        say(f"uv could not be downloaded: {why(e) if isinstance(e, urllib.error.URLError) else e}", "warn")
        return None
    finally:
        with suppress(OSError):
            script.unlink()
    return find_uv()


def pip_install(py, packages):
    """packages into the Python py -> exit code: uv pip when uv is at hand (much quicker), else pip."""
    uv = find_uv()
    if uv:
        return run_logged([uv, "pip", "install", "--python", str(py), "--upgrade", "--quiet", *packages],
                          env=uv_env())
    return run_logged([str(py), "-m", "pip", "install", "--upgrade", "--disable-pip-version-check", "--no-input",
                       "--progress-bar", "off", "-q", *packages])


def venv_works(py):
    """The venv's python starts and has pip (Debian's venv without python3-venv has neither)."""
    return py.exists() and subprocess.run([str(py), "-m", "pip", "--version"], capture_output=True).returncode == 0


def ensure_venv(dest):
    """<program>/.venv -> its python, or None. Made with the Python that runs setup; when that one cannot (no venv /
    ensurepip module, as on Debian / Ubuntu without python3-venv), with uv and its own Python 3.12 - downloaded into
    ~/.katana/uv, no sudo. Made again when it no longer runs (its Python was upgraded or removed)."""
    py, venv = venv_python(dest), dest / VENV
    if venv_works(py):
        return py
    say(f"making the Python environment {venv} ...")
    r = subprocess.run([sys.executable, "-m", "venv", "--clear", str(venv)], capture_output=True, text=True)
    if r.returncode == 0 and venv_works(py):
        return py
    reason = ((r.stderr or r.stdout).strip().splitlines() or ["no pip in it"])[-1]
    say(f"{sys.executable} cannot make it ({reason[:160]}): using uv and its own Python {UV_PYTHON} instead")
    uv = find_uv(download=True)
    if uv:
        shutil.rmtree(venv, ignore_errors=True)
        if run_logged([uv, "venv", "--seed", "--python", UV_PYTHON, str(venv)], env=uv_env(managed=True)) == 0 \
                and venv_works(py):
            return py
    v = f"{sys.version_info.major}.{sys.version_info.minor}"
    say("no Python environment could be made (no internet for uv?). Install Python with venv, then run setup "
        f"again - Debian/Ubuntu: sudo apt install python3-venv (or python{v}-venv), Fedora: sudo dnf install "
        "python3, Arch: sudo pacman -S python, macOS: brew install python", "err")
    return None


def write_posix_launchers(dest):
    """program/bin/katana (sh, 755) and README.txt in the root; the bin/katana of an update replaces the old one."""
    root = dest.parent
    executable(dest / "bin" / "katana", POSIX_KATANA.replace("{program}", shlex.quote(str(dest)))
               .replace("{py}", shlex.quote(sys.executable)))
    (root / "README.txt").write_text(POSIX_README.replace("{root}", str(root)).replace("{home}", str(DATA_DIR)),
                                     encoding="utf-8", newline="\n")


def desktop_arg(arg):
    """One argument of Exec= in a .desktop file, quoted as the Desktop Entry spec says: inside "..." the characters
    " ` $ \\ get a backslash, and the value itself is escaped once more (a backslash is written twice)."""
    arg = str(arg)
    if re.search(r"""[\s"'\\><~|&;$*?#()`]""", arg):
        arg = '"' + "".join("\\" * 4 if ch == "\\" else "\\\\" + ch if ch in '"`$' else ch for ch in arg) + '"'
    return arg.replace("%", "%%")


def desktop_entry(name, comment, command, terminal, icon, workdir=None):
    lines = ["[Desktop Entry]", "Type=Application", "Version=1.0", f"Name={name}", f"Comment={comment}",
             f"Exec={command}", f"Terminal={'true' if terminal else 'false'}", "Categories=Development;",
             "Keywords=ai;agent;coding;llm;", "StartupNotify=true"]
    if icon:
        lines.append(f"Icon={icon}")
    if workdir:
        lines.append(f"Path={workdir}")
    return "\n".join(lines) + "\n"


def linux_menu(dest):
    """~/.local/share/applications: "katana" (the app window) and "katana CLI" (in a terminal); the icon goes
    to ~/.local/share/icons/hicolor/256x256/apps/katana.png."""
    katana, png, icon = dest / "bin" / "katana", dest / "desktop" / "katana.png", ""
    with suppress(OSError):
        if png.exists():
            icon_path().parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(png, icon_path())
            icon = str(icon_path())
    entries = {MENU_FILES[0]: desktop_entry("katana", "The coding agent in its own window: chats, projects, a "
                                            "terminal and a browser", f"{desktop_arg(katana)} app", False, icon),
               MENU_FILES[1]: desktop_entry("katana CLI", "The katana coding agent in a terminal",
                                            desktop_arg(katana), True, icon, user_home())}
    for name, text in entries.items():
        executable(menu_dir() / name, text)        # 755: some desktops start only launchers marked executable
    if shutil.which("update-desktop-database"):
        with suppress(OSError, subprocess.SubprocessError):
            subprocess.run(["update-desktop-database", str(menu_dir())], capture_output=True, timeout=30)
    say(f"\"katana\" and \"katana CLI\" are in the app menu ({menu_dir()})", "ok")


def program_version(dest):
    with suppress(OSError):
        m = re.search(r'VERSION\s*=\s*"([^"]+)"', (dest / "katana" / "version.py").read_text(encoding="utf-8"))
        if m:
            return m.group(1)
    return "1.0"


def mac_icon(png, icns):
    """katana.icns from the png with sips + iconutil (both come with macOS) -> True when it was made."""
    if not png.exists() or not (shutil.which("sips") and shutil.which("iconutil")):
        return False
    with tempfile.TemporaryDirectory() as tmp:
        icons = Path(tmp) / "katana.iconset"
        icons.mkdir()
        try:
            for size in (16, 32, 128, 256):
                for scale, tag in ((1, ""), (2, "@2x")):
                    px = str(size * scale)
                    subprocess.run(["sips", "-z", px, px, str(png), "--out", str(icons / f"icon_{size}x{size}{tag}.png")],
                                   capture_output=True, check=True, timeout=60)
            subprocess.run(["iconutil", "-c", "icns", str(icons), "-o", str(icns)], capture_output=True, check=True,
                           timeout=60)
        except (OSError, subprocess.SubprocessError):
            return False
    return icns.exists()


def mac_bundle(dest):
    """~/Applications/katana.app: a small bundle whose program is `program/bin/katana app` (Launchpad, Spotlight,
    the Dock). Made on this Mac, so Gatekeeper has nothing downloaded to check; an update keeps it (it only calls
    program/bin/katana)."""
    import plistlib
    app = mac_app()
    shutil.rmtree(app, ignore_errors=True)
    contents = app / "Contents"
    (contents / "Resources").mkdir(parents=True, exist_ok=True)
    executable(contents / "MacOS" / "katana", "#!/bin/sh\n# katana app: made by setup (install.py)\n"
               f"exec {shlex.quote(str(dest / 'bin' / 'katana'))} app \"$@\"\n")
    version = program_version(dest)
    info = {"CFBundleName": "katana", "CFBundleDisplayName": "katana", "CFBundleIdentifier": "com.katana.app",
            "CFBundleExecutable": "katana", "CFBundlePackageType": "APPL", "CFBundleInfoDictionaryVersion": "6.0",
            "CFBundleVersion": version, "CFBundleShortVersionString": version, "LSMinimumSystemVersion": "10.13",
            "NSHighResolutionCapable": True}
    if mac_icon(dest / "desktop" / "katana.png", contents / "Resources" / "katana.icns"):
        info["CFBundleIconFile"] = "katana"
    (contents / "Info.plist").write_bytes(plistlib.dumps(info))
    say(f"katana.app is in {app.parent} (Launchpad, Spotlight); the CLI: katana in Terminal", "ok")


def posix_shortcuts(dest):
    try:
        mac_bundle(dest) if MACOS else linux_menu(dest)
    except OSError as e:
        say(f"shortcuts not created: {e}", "warn")


def option_label(key):
    """The Linux / macOS text of an install option (console wizard and setup window)."""
    if key == "link":
        return ("Create ~/Applications/katana.app (the app in Launchpad and Spotlight)" if MACOS else
                "Add katana (window) and katana CLI (terminal) to the app menu")
    if path_has(local_bin()):
        return "Make katana work in any terminal (links ~/.local/bin/katana)"
    rc = shell_rc()[0].relative_to(user_home()).as_posix()
    return f"Make katana work in any terminal (links ~/.local/bin/katana, adds ~/.local/bin to PATH in ~/{rc})"


def own_launcher(f):
    """~/.local/bin/katana is katana's: a link to some install's program/bin/katana, or its wrapper."""
    with suppress(OSError):
        if f.is_symlink():
            target = Path(os.readlink(f))
            if target.name == "katana" and target.parent.name == "bin" and target.parent.parent.name == PROGRAM:
                return True
        text = f.read_text(encoding="utf-8", errors="replace")
        return "local_agent.py" in text or "katana: the launcher" in text
    return False


def path_has(folder):
    """folder is in this process's PATH."""
    want = os.path.realpath(folder)
    return any(os.path.realpath(os.path.expanduser(p)) == want for p in os.environ.get("PATH", "").split(os.pathsep) if p)


def shell_rc():
    """The start file of the user's shell and the line that puts ~/.local/bin in PATH there."""
    shell, home = Path(os.environ.get("SHELL", "")).name, user_home()
    if shell == "fish":
        return home / ".config" / "fish" / "config.fish", "fish_add_path $HOME/.local/bin"
    line = 'export PATH="$HOME/.local/bin:$PATH"'
    if shell == "zsh":
        return home / ".zshrc", line
    if shell == "bash":
        return home / (".bash_profile" if MACOS else ".bashrc"), line
    return home / ".profile", line


def link_katana(dest):
    """~/.local/bin/katana -> program/bin/katana (a small wrapper when no link can be made); a katana of another
    program is left alone. ~/.local/bin not in PATH: the line that adds it goes into the shell's start file - the
    wizard asked ("Make katana work in any terminal", on by default); katana uninstall takes it out again."""
    folder, target = local_bin(), dest / "bin" / "katana"
    link = folder / "katana"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        if link.is_symlink() or link.exists():
            if not own_launcher(link):
                say(f"{link} belongs to another program: left alone; start katana with {target}", "warn")
                return
            link.unlink()
        try:
            link.symlink_to(target)
        except OSError:
            executable(link, LINK_WRAPPER.replace("{katana}", shlex.quote(str(target))))
    except OSError as e:
        say(f"{link} not made: {e}", "warn")
        return
    if path_has(folder):
        say(f"katana works from any folder now ({link})", "ok")
        return
    rc, line = shell_rc()
    try:
        text = rc.read_text(encoding="utf-8", errors="replace") if rc.exists() else ""
        if PATH_MARK not in text:
            rc.parent.mkdir(parents=True, exist_ok=True)
            with open(rc, "a", encoding="utf-8") as f:
                f.write(("" if not text or text.endswith("\n") else "\n") + f"{PATH_MARK}\n{line}\n")
        say(f"{folder} is in PATH now ({rc}): katana works in a NEW terminal", "ok")
    except OSError as e:
        say(f"{rc} not changed ({e}): add this line to it, then open a new terminal:  {line}", "warn")


def rc_files():
    home = user_home()
    return [home / n for n in (".bashrc", ".bash_profile", ".zshrc", ".profile")] + \
        [home / ".config" / "fish" / "config.fish"]


def remove_rc_lines():
    """The PATH line link_katana wrote (the marker and the line after it) out of the shell start files -> how many."""
    done = 0
    for rc in rc_files():
        with suppress(OSError):
            lines = rc.read_text(encoding="utf-8").splitlines(keepends=True)
            if not any(x.strip() == PATH_MARK for x in lines):
                continue
            keep, skip = [], 0
            for x in lines:
                if x.strip() == PATH_MARK:
                    skip = 2
                if skip:
                    skip -= 1
                    continue
                keep.append(x)
            rc.write_text("".join(keep), encoding="utf-8")
            done += 1
    return done


def posix_remove_shortcuts(root):
    """The app menu entries / katana.app that start this install -> their names. Another install's stay."""
    gone, exec_arg = [], desktop_arg(root / PROGRAM / "bin" / "katana")
    for name in MENU_FILES:
        f = menu_dir() / name
        with suppress(OSError):
            text = f.read_text(encoding="utf-8")
            if str(root) in text or exec_arg in text:
                f.unlink()
                gone.append(f.stem)
    if gone and not any((menu_dir() / n).exists() for n in MENU_FILES):
        with suppress(OSError):
            icon_path().unlink()
    app = mac_app()
    with suppress(OSError):
        if str(root) in (app / "Contents" / "MacOS" / "katana").read_text(encoding="utf-8"):
            shutil.rmtree(app)
            gone.append(app.name)
    return gone


def posix_remove_link(root):
    """~/.local/bin/katana when it starts this install -> 1 when it was removed, else 0."""
    link = local_bin() / "katana"
    with suppress(OSError):
        if link.is_symlink():
            ours = _inside(link.resolve(), root)
        else:
            ours = link.is_file() and str(root) in link.read_text(encoding="utf-8", errors="replace")
        if ours:
            link.unlink()
            remove_rc_lines()           # the PATH line was for this katana
            return 1
    return 0


def bridge_files():
    """Where the browser bridge of Linux / macOS may be written: ~/.katana-app/browser and the browsers'
    NativeMessagingHosts folders."""
    home = user_home()
    yield from (home / ".katana-app" / "browser").glob("*")
    for base in (home / ".config", home / "Library" / "Application Support"):
        for pattern in ("*/NativeMessagingHosts/com.katana.browser.json",
                        "*/*/NativeMessagingHosts/com.katana.browser.json"):
            yield from base.glob(pattern)


def posix_remove_bridge(root):
    """The browser bridge, when one of its files points into this install -> True when it was removed."""
    for f in bridge_files():
        with suppress(OSError):
            if f.is_file() and str(root) in f.read_text(encoding="utf-8", errors="replace"):
                r = subprocess.run([program_python(root / PROGRAM), "-c",
                                    "from katana.chrome import unregister; unregister()"],
                                   cwd=str(root / PROGRAM), capture_output=True, text=True)
                return r.returncode == 0
    return False


def rehost(dest):
    """The browser bridge (native messaging host) is registered for a copy that is gone (its folder was moved
    or deleted): point it at this one. A bridge of another working install is left alone. Windows only."""
    if not WINDOWS:
        return
    manifest = Path.home() / ".katana-app" / "browser" / "com.katana.browser.json"
    launcher = manifest.with_name("host.bat")
    if not manifest.exists():
        return
    with suppress(OSError):
        text = launcher.read_text(encoding="utf-8")
        host = re.search(r'"([^"]*host\.py)"', text)
        if host and Path(host.group(1)).exists():
            return
    r = subprocess.run([sys.executable, "-c", "from katana.chrome import register; register()"], cwd=str(dest),
                       capture_output=True, text=True)
    say("browser bridge now runs from this install" if r.returncode == 0
        else f"browser bridge not updated: {(r.stderr or '').strip()[-200:]}", "ok" if r.returncode == 0 else "warn")


COMPONENTS = [("katana app", "its own window: chats, projects, a real terminal and a browser"),
              ("katana CLI", "the same agent in a terminal: katana in any folder, katana --print for scripts"),
              ("browser extension", "the agent in your own Chrome / Edge (turn it on in the app's Settings)")]


def what_installs():
    """Said before anything is asked: what this setup puts on the computer."""
    section("This installs")
    for name, hint in COMPONENTS:
        print(f"  {c('+', '32;1')} {c(name, '1')}  {c(hint, '90')}")


STORE_PYTHON = ("this Python is from the Microsoft Store: Windows gives it a private copy of AppData, so the "
                "program, the shortcuts and PATH would land there and nothing would appear. Install Python from "
                "https://www.python.org/downloads/ and run setup again")


def store_python(exe=None):
    """Python from the Microsoft Store (a packaged app): its writes to AppData and HKCU go to a private copy."""
    exe = str(exe or sys.executable).lower()
    return "\\windowsapps\\" in exe or "pythonsoftwarefoundation.python" in exe


def is_checkout(dest):
    """A git working copy (agent/ of the repository): its launchers are tracked files, setup leaves them alone."""
    return (dest / ".git").exists() or (dest.parent / ".git").exists()


def refresh_launchers(dest):
    """--launchers (katana shortcuts, sync button 1): the two launchers, README.txt, shortcuts and PATH of this
    install, without touching connection.json or asking anything."""
    if is_checkout(dest) or dest.name != PROGRAM:
        sys.exit(f"{dest} is not an installed program folder: run --launchers from <install folder>\\program")
    write_launchers(dest)
    if not ARGS.no_shortcut:
        shortcut(dest)
    app_window(dest, not ARGS.no_shortcut)
    if not ARGS.no_path:
        add_to_path(dest)
    start_hints(dest, not ARGS.no_shortcut)


def start_hints(dest, links=True):
    """The last lines of setup: how to start it."""
    root = dest.parent
    if not WINDOWS:
        linked = (local_bin() / "katana").exists() and own_launcher(local_bin() / "katana")
        katana = "katana" if linked else str(dest / "bin" / "katana")
        where = (" or katana in Launchpad / ~/Applications" if MACOS and mac_app().exists() else
                 " or katana in the app menu" if not MACOS and (menu_dir() / MENU_FILES[0]).exists() else "")
        say(f"app:            {katana} app{where}")
        say(f"CLI:            {katana}" + (" in any folder" + ("" if path_has(local_bin()) else " (in a NEW terminal)")
                                          if linked else ""))
        say("change server:  katana configure (or in the app: Settings - Connection)")
        say("menu entries:   katana shortcuts")
        say(f"how it works:   {root / 'README.txt'}")
        return

    def link(name):            # no backslash inside f-string expressions: setup runs on Python 3.10 too
        return f'"{name}" shortcut, ' if links else ""
    if (root / "katana app.bat").exists():
        say(f"app:            {link('katana app')}{root / 'katana app.bat'} or katana app")
    say(f"CLI:            {link('katana CLI')}{root / 'katana CLI.bat'} or katana in any folder")
    say("change server:  katana configure (or in the app: Settings - Connection)")
    say("shortcuts gone: katana shortcuts")
    say(f"how it works:   {root / 'README.txt'}")


# ---------- uninstall: only what this install made, nothing of another install ----------

ROOT_FILES = ("katana app.bat", "katana CLI.bat", "README.txt")


def _inside(path, root):
    """path (may have %VARS% and quotes) lies in root."""
    with suppress(Exception):
        p = Path(os.path.expandvars(str(path).strip().strip('"'))).resolve()
        return p == root.resolve() or root.resolve() in p.parents
    return False


def uninstall_root():
    """The install folder to remove: --dir, else the one this install.py belongs to, else the default one."""
    if ARGS.dir:
        return Path(ARGS.dir).expanduser().resolve()
    if HERE.name.lower() == PROGRAM and not is_checkout(HERE):
        return HERE.parent
    return DEFAULT_DIR


def remove_shortcuts(root):
    """Desktop and Start shortcuts that start something in root -> their names. Another install's stay."""
    if not WINDOWS:
        return posix_remove_shortcuts(root)
    ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8; $sh=New-Object -COM WScript.Shell;"
          "foreach($f in 'Desktop','Programs'){ $d=[Environment]::GetFolderPath($f);"
          "Get-ChildItem -LiteralPath $d -Filter 'katana*.lnk' -ErrorAction SilentlyContinue | ForEach-Object {"
          "$l=$sh.CreateShortcut($_.FullName); Write-Output ($_.FullName + '|' + $l.TargetPath + '|' + $l.Arguments) } }")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True)
    gone = []
    for line in r.stdout.decode("utf-8", "replace").splitlines():
        lnk, _, rest = line.strip().partition("|")
        target, _, args = rest.partition("|")
        # the app shortcut runs pythonw.exe with "<root>\program\local_agent.py" --app
        if target and (_inside(target, root) or any(_inside(a, root) for a in re.findall(r'"([^"]+)"', args))):
            with suppress(OSError):
                Path(lnk).unlink()
                gone.append(Path(lnk).stem)
    return gone


def remove_from_path(root):
    """User PATH entries inside root (program\\bin) -> how many were removed. Linux / macOS: ~/.local/bin/katana."""
    if not WINDOWS:
        return posix_remove_link(root)
    import ctypes
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment", 0, winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as k:
        try:
            cur, kind = winreg.QueryValueEx(k, "Path")
        except FileNotFoundError:
            return 0
        parts = [p for p in str(cur).split(";") if p.strip()]
        keep = [p for p in parts if not _inside(p, root)]
        if keep == parts:
            return 0
        winreg.SetValueEx(k, "Path", 0, kind, ";".join(keep))
    with suppress(Exception):   # new windows see the shorter PATH
        ctypes.windll.user32.SendMessageTimeoutW(ctypes.c_void_p(0xFFFF), 0x1A, ctypes.c_void_p(0),
                                                 ctypes.c_wchar_p("Environment"), 2, 5000,
                                                 ctypes.byref(ctypes.c_size_t()))
    return len(parts) - len(keep)


def remove_bridge(root):
    """The browser bridge, when it points at this install's host.py -> True when it was removed."""
    if not WINDOWS:
        return posix_remove_bridge(root)
    launcher = Path.home() / ".katana-app" / "browser" / "host.bat"
    with suppress(OSError):
        host = re.search(r'"([^"]*host\.py)"', launcher.read_text(encoding="utf-8"))
        if host and _inside(host.group(1), root):
            r = subprocess.run([sys.executable, "-c", "from katana.chrome import unregister; unregister()"],
                               cwd=str(root / PROGRAM), capture_output=True, text=True)
            return r.returncode == 0
    return False


def remove_files(root):
    """program\\ and the root files setup wrote; the root itself only when nothing else is left in it
    (--dir C:\\tools may hold other things). -> paths that could not be removed (a running window holds them)."""
    os.chdir(Path.home())                 # a cwd inside root would hold the folder
    left = []
    shutil.rmtree(root / PROGRAM, onerror=lambda f, p, e: left.append(p))
    for name in ROOT_FILES:          # Linux / macOS have README.txt only; a missing file is not one in use
        try:
            (root / name).unlink()
        except FileNotFoundError:
            pass
        except OSError:
            left.append(str(root / name))
    with suppress(OSError):
        root.rmdir()                      # only when empty
    return left


def answer(prompt):
    """input() that takes a closed input (NUL counts as a console on Windows; a script) as "" - no."""
    try:
        return input(prompt).strip()
    except EOFError:
        print()
        return ""


def run_uninstall():
    """--uninstall: the program, its shortcuts, PATH entry and browser bridge. Chats, memory and settings
    (~\\.katana) stay unless --purge. -> exit code."""
    root = uninstall_root()
    if is_checkout(root / PROGRAM) or is_checkout(root) or not (root / PROGRAM / "katana" / "version.py").exists():
        say(f"no katana install in {root} (nothing removed)", "warn")
        return 1 if ARGS.dir else 0
    print(c("\n  katana - uninstall\n  ---------------------", "36;1"))
    print(f"    removes:  {root} (the program, its launchers), its shortcuts, its PATH entry, its browser bridge,")
    print(f"              the app window's Electron ({DATA_DIR / 'electron'})")
    print(f"    {'removes' if ARGS.purge else 'keeps'}:    {root / 'configs'} (settings), {DATA_DIR} (chats, memory)"
          + ("" if ARGS.purge else "  - add --purge to remove them too"))
    if not ARGS.yes and sys.stdin.isatty() and answer("\n  Uninstall? (y/N) ").lower() not in ("y", "yes"):
        say("cancelled, nothing was removed")
        return 1
    bridge = remove_bridge(root)
    links = remove_shortcuts(root)
    try:
        paths = remove_from_path(root)
    except OSError as e:
        paths = 0
        say(f"PATH not changed: {e}", "warn")
    left = remove_files(root)
    shutil.rmtree(DATA_DIR / "electron", ignore_errors=True)     # program files, not data (webapp/electron.py)
    if ARGS.purge:
        for d in (root / "configs", DATA_DIR, Path.home() / ".katana-app"):
            shutil.rmtree(d, ignore_errors=True)
        with suppress(OSError):
            root.rmdir()                  # only when empty
    say(f"shortcuts removed: {', '.join(links) or 'none'}; PATH entries removed: {paths}"
        + ("; browser bridge removed" if bridge else ""), "ok")
    if left:
        say(f"{len(left)} file(s) are in use (close the katana window and terminals), then delete {root}", "warn")
        return 1
    kept = f"; your settings are still in {root / 'configs'}, your chats in {DATA_DIR}"
    say("katana is removed" + ("" if ARGS.purge else kept), "ok")
    return 0


def parse():
    p = argparse.ArgumentParser(description="katana installer")
    p.add_argument("--dir", help=f"install folder (default {DEFAULT_DIR})")
    p.add_argument("--base-url", help=f"server address (default Strata {STRATA_URL}): 192.168.0.10:1234, http://host:8080/v1 ...")
    p.add_argument("--api-key")
    p.add_argument("--model", help="model name (default: the one the server has loaded)")
    p.add_argument("--ctx", type=int)
    p.add_argument("--configure", action="store_true", help="only change server/model, no copying and no pip")
    p.add_argument("--yes", "-y", action="store_true", help="ask nothing, take the default answers")
    p.add_argument("--no-deps", action="store_true", help="do not install Python packages")
    p.add_argument("--no-shortcut", action="store_true", help="do not create the desktop shortcut")
    p.add_argument("--no-path", action="store_true", help="do not add the install folder to PATH (katana)")
    p.add_argument("--launchers", action="store_true",
                   help="only rewrite the launchers, README.txt, shortcuts and PATH of this folder (no questions)")
    p.add_argument("--console", action="store_true", help="the console wizard instead of the setup window")
    p.add_argument("--first-run", action="store_true",
                   help="first start of a copy without a chosen server (a git clone): server, model, packages")
    p.add_argument("--uninstall", action="store_true",
                   help="remove the install (this one, or --dir): program, shortcuts, PATH entry, browser bridge")
    p.add_argument("--purge", action="store_true", help="with --uninstall: also remove chats, memory and settings")
    p.add_argument("--update", action="store_true",
                   help="update the install (--dir) to this version's files, nothing asked: connection.json, chats, "
                        "settings, shortcuts and PATH stay (auto-update)")
    p.add_argument("--prepare", action="store_true",
                   help="only make sure this version's Python packages import (pip when they do not) and its "
                        "app window is downloaded")
    a = p.parse_args()
    if a.first_run:
        a.configure = True
    a.base_url = a.base_url or (os.environ.get("AGENT_BASE_URL") if a.yes else None)
    return a


def main():
    global ARGS
    with suppress(Exception):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ARGS = parse()
    if sys.version_info < (3, 10):
        sys.exit(f"Python 3.10 or newer is required, found {sys.version.split()[0]}")
    log(f"--- setup {time.strftime('%Y-%m-%d')}: {sys.executable} {sys.version.split()[0]} {sys.argv[1:]}")
    if ARGS.launchers:
        refresh_launchers(HERE)
        return
    if ARGS.uninstall:
        sys.exit(run_uninstall())
    if ARGS.prepare:
        ready = deps_ok() or install_deps()
        # a new Electron version is downloaded now, not when the window opens. In time: update.stage() waits 15
        # minutes for all of this, and on a slow line the rest comes later, from where it stopped
        from katana.webapp import electron
        electron.install(SRC_DESKTOP / "electron", say, seconds=600)
        sys.exit(0 if ready else 1)
    if ARGS.update:
        sys.exit(run_update())
    if store_python() and not ARGS.configure:
        say(STORE_PYTHON, "err")
        sys.exit(1)
    if not ARGS.yes and not ARGS.console and not ARGS.first_run:
        gui = None
        with suppress(ImportError):
            import install_gui as gui
        code = gui.run(sys.modules[__name__]) if gui and gui.available() else None
        if code is not None:          # None: no window could be opened, the console wizard runs instead
            sys.exit(code)
        if not (sys.stdin and sys.stdin.isatty()):    # and no console to ask in either: the defaults
            ARGS.yes = True
    UI["vt"] = not ARGS.yes and vt_on()
    title = "katana - first start" if ARGS.first_run else \
        "katana - model server" if ARGS.configure else "katana setup"
    print(c(f"\n  {title}\n  {'-' * len(title)}", "36;1"))
    if not ARGS.configure:
        what_installs()
    if ARGS.first_run:
        say("No model server is chosen yet: pick one (found on this PC first). Change it later: python install.py --configure")
    elif not ARGS.yes:
        say("The servers found on this PC come first; the server does not have to run during setup")
    dest = HERE if ARGS.configure else choose_dir() / PROGRAM
    cur = load_cur(dest)
    base, key, models, kind = choose_server(cur)
    section("Model")
    model = choose_model(models, cur, kind, base, key)
    ctx = choose_ctx(base, key, model, cur, kind, online=models is not None)
    if models is not None:
        tune_server(kind, base, key, model or servers.loaded_model(base, key, kind), ctx)
    opts = []
    deps_missing = subprocess.run([sys.executable, "-c", CHECK_IMPORTS], capture_output=True).returncode != 0
    if not ARGS.no_deps and (not ARGS.configure or (ARGS.first_run and deps_missing)):
        opts.append(("deps", "Install / update Python packages", True))
    if not ARGS.configure and not ARGS.no_shortcut:
        opts.append(("link", "Create shortcuts: katana app (window) and katana CLI (terminal)" if WINDOWS else
                     option_label("link"), True))
    if not ARGS.configure and not ARGS.no_path:
        opts.append(("path", "Make katana work in CMD from any folder (add program\\bin to PATH)" if WINDOWS else
                     option_label("path"), True))
    if models is not None:
        opts.append(("test", "Send a short test request to the model (loads it now)", False))
    want = {}
    if opts:
        section("Options")
        marks = select("Also do", [label for _, label, _ in opts], marks=[on for *_, on in opts])
        want = {k: m for (k, *_), m in zip(opts, marks)}
    section("Summary")
    if not ARGS.configure:
        print(f"    folder:   {dest.parent}  (the program is in program, your chats in {DATA_DIR})")
        print("    installs: katana app (window) + katana CLI (terminal" +
              (", katana from any folder)" if want.get("path") else ")") + " + browser extension")
    print(f"    server:   {base}" + (f"  ({servers.LABELS.get(kind, kind)})" if kind else "") +
          ("" if models is not None else "  - not running yet, checked at start"))
    print(f"    model:    {model or 'auto (from the server)'}")
    print(f"    context:  {ctx} tokens" + (f"  (auto from {servers.LABELS[kind]})"
                                           if kind in ("strata", "llamacpp") and not ARGS.ctx else ""))
    if select("Ready", ["Install" if not ARGS.configure else "Save", "Cancel"], 0, hot={"i": 0, "s": 0, "c": 1}) == 1:
        sys.exit("Cancelled, nothing was changed")
    section("Installing" if not ARGS.configure else "Saving")
    ok = run_install(dest, cur, base, key, models, kind, model, ctx, want)
    if ok:
        section("Done")
        finish_hints(dest, models, kind, want)
    if not ok:
        sys.exit(1)


def deps_ok(dest=None):
    return subprocess.run([program_python(dest), "-c", CHECK_IMPORTS], capture_output=True).returncode == 0


def run_update():
    """--update: this version's program files into the install, with nothing asked and nothing chosen again;
    connection.json (the server), the data, shortcuts and PATH stay as they are. Quick on purpose: the app window waits
    for its server, so pip runs only when a package is missing, and Electron is already here (--prepare got it)."""
    root = Path(ARGS.dir).expanduser().resolve() if ARGS.dir else DEFAULT_DIR
    dest = root / PROGRAM
    if not (dest / "install.py").exists() or is_checkout(dest):
        say(f"no katana install in {root} to update", "err")
        return 1
    log(f"update: dest={dest}")
    copy_files(dest)
    rehost(dest)
    if not deps_ok(dest) and not install_deps(dest):
        say("the update finished but Python packages are missing: katana will not start until they are "
            "installed - connect to the internet and run install.py --configure again", "err")
    write_launchers(dest)
    app_window(dest, False, download=False)      # the window that waits gives up after 90 s
    say("katana is updated; the server, chats and settings are as they were", "ok")
    return 1 if UI["errors"] else 0


def run_install(dest, cur, base, key, models, kind, model, ctx, want):
    """The install itself, the same for the console wizard and the setup window: files, packages, connection.json,
    launchers, shortcuts, the app window, PATH, the test request. Everything it says goes through say()."""
    log(f"install: dest={dest} base={base} kind={kind} model={model} ctx={ctx} want={want}")
    if not ARGS.configure:
        copy_files(dest)
        rehost(dest)
    if want.get("deps") and not install_deps(dest):
        say("install stopped here: the Python packages did not install, so the program cannot start yet. "
            "Connect to the internet (proxy? set HTTPS_PROXY) and run the setup again; details are in the log", "err")
        return False
    write_config(dest, cur, base, key, model, ctx, kind)
    if kind == "strata":
        write_strata_settings(dest)
    if want.get("ollama_env"):
        try:
            servers.set_user_env({"OLLAMA_CONTEXT_LENGTH": ctx, "OLLAMA_KEEP_ALIVE": "30m"})
            say("Ollama settings set; restart Ollama (tray icon -> Quit Ollama, then start it again)", "ok")
        except OSError as e:
            say(f"Ollama settings not set: {e}", "warn")
    if not ARGS.first_run and dest.name == PROGRAM and not is_checkout(dest):   # a git clone keeps its start.bat
        write_launchers(dest)
    if want.get("link"):
        shortcut(dest)
    if not ARGS.configure:
        app_window(dest, bool(want.get("link")))
    if want.get("path"):
        add_to_path(dest)
    if want.get("test"):
        chat_test(base, key, model or (models[0] if models and len(models) == 1 else "local"))
    for v in ("AGENT_BASE_URL", "AGENT_MODEL", "AGENT_API_KEY", "AGENT_CTX"):
        if os.environ.get(v):
            say(f"environment variable {v}={os.environ[v]} overrides connection.json", "warn")
    return True


def finish_hints(dest, models, kind, want):
    """The last lines: how to start it, what is still to do."""
    if ARGS.first_run:
        say("saved; the agent starts now" + ("" if models is not None else " (start the model server first)"), "ok")
        return
    if models is None:
        say(("start Strata (strata launch)" if kind == "strata" else "start the model server") +
            ", then katana", "warn")
    start_hints(dest, bool(want.get("link")))
    if want.get("path"):
        say("katana works in a NEW CMD / PowerShell window (already open ones do not see the new PATH)" if WINDOWS else
            "katana not found? open a new terminal (or add ~/.local/bin to PATH, see above)")

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        with suppress(Exception):
            sys.stdout.write(f"{ESC}?25h" if UI["vt"] else "")
        sys.exit("\nCancelled")
