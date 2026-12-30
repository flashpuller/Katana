"""Local Agent — full-screen terminal agent in the style of Cline CLI.

Install:    python install.py   (asks where to install and which API: address, key, model)  — or manually: pip install openai ddgs textual "mcp>=2" pillow rich
Run:        katana CLI.bat in the install folder (start.bat in the repo), katana in any folder, or python local_agent.py
Headless:   python local_agent.py --print "prompt" [--json]   (no UI, answer to stdout; --json — result+usage)
Voice:      python local_agent.py voice   (katana voice: wake word, speech in and out, everything on this PC)
Window:     python local_agent.py --app [--port 3077]   (local server; the window: katana app.bat / katana app)
Keys:       Enter — send, Shift+Enter / Ctrl+J / Alt+Enter / "\\"+Enter — new line, Up/Down — previous prompts,
            Tab / Shift+Tab — cycle auto/manual/plan modes, Alt+V — paste image from clipboard, Esc — interrupt, PgUp/PgDn — scroll, Ctrl+C — quit,
            mouse selection (double-click — widget, triple-click — chat) or /copy — everything selected → clipboard automatically

All code lives in the katana/ package: config, state, util, tools (fs, web, runners, pysrc, mcp, undo), ui (widgets, screens, app), headless.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def needs_setup():
    """No model server chosen anywhere yet (a fresh git clone: no base_url, no AGENT_BASE_URL)."""
    if os.environ.get("AGENT_BASE_URL") or "--base-url" in sys.argv or "--settings" in sys.argv:
        return False
    from katana.settings import configs, sections
    sections.prepare()
    for f in (configs.SERVER, configs.SETTINGS, Path.cwd() / ".katana" / "settings.json"):
        try:
            if json.loads(f.read_text(encoding="utf-8-sig")).get("base_url"):
                return False
        except (OSError, ValueError, AttributeError):
            pass
    return True


def auto_server():
    """Non-interactive first start (--print, the window's turns): the default address if it answers, else the
    first server running on this PC. Only for this run; nothing is written (the window asks the user)."""
    from katana.models import servers
    base = servers.default_base("strata")
    try:
        up = servers.model_ids(base, timeout=2) is not None
    except Exception:
        up = True                       # it answers, it only wants a key
    if not up:
        found = servers.running()
        if not found:
            return
        base = found[0]["base"]
        print(f"[setup] no server configured, using {found[0]['label']} at {base} "
              "(python install.py --configure to choose)", file=sys.stderr)
    os.environ["AGENT_BASE_URL"] = base


def self_update():
    """Auto-update (katana/update.py), before anything else of katana is loaded: a newer version downloaded
    earlier is installed, then this run starts again on the new code. --print (the window's turns, scripts) only
    counts as running: nothing is installed under a turn. katana --update: look and install now."""
    from katana import update
    if "--update" in sys.argv[1:2]:
        sys.exit(update.main(sys.argv))
    if not ({"--print", "-p"} & set(sys.argv)) and not os.environ.get("KATANA_UPDATED") and update.apply():
        env = {**os.environ, "KATANA_UPDATED": "1"}
        sys.exit(subprocess.run([sys.executable, str(HERE / "local_agent.py"), *sys.argv[1:]], env=env).returncode)
    if not os.environ.get("KATANA_STANDBY"):     # a turn the voice started ahead: it does not run yet
        update.register()


try:
    self_update()
except SystemExit:
    raise
except Exception as e:          # an update must never keep katana from starting
    print(f"  katana: update skipped ({type(e).__name__}: {e})", file=sys.stderr)

if sys.argv[1:2] == ["voice"]:
    from katana.voice.__main__ import main       # katana voice [stop | status | remove]: talk to it (katana/voice)
    sys.exit(main(sys.argv[2:]))

if "--trust" in sys.argv[1:2]:          # katana --trust: this folder's own .katana settings may be used (katana/settings/trust.py)
    from katana.settings import trust
    sys.exit(trust.main(Path.cwd()))

if needs_setup():
    if "--app" not in sys.argv and "--print" not in sys.argv and "-p" not in sys.argv and sys.stdin.isatty():
        rc = subprocess.run([sys.executable, str(HERE / "install.py"), "--first-run"]).returncode
        if rc or needs_setup():
            sys.exit(rc or 1)
    elif "--app" not in sys.argv:
        auto_server()

if "--app" in sys.argv:
    # The desktop window: a local web page over headless turns (katana/webapp, window desktop/electron).
    from katana.webapp.server import main
    main(sys.argv)
elif "--print" in sys.argv or "-p" in sys.argv:
    import asyncio

    VAL = ("--output-format", "--max-turns", "--allowed-tools", "--settings", "--model", "--base-url",
           "--api-key", "--ctx", "--home", "--session")
    FLAGS = ("--print", "-p", "--json", "--continue", "-c", "--yes", "--assume", "--btw")
    words, i = [], 1
    while i < len(sys.argv):
        x = sys.argv[i]
        if x in FLAGS:
            i += 1
        elif x in VAL:
            i += 2
        else:
            words.append(x)
            i += 1
    if not words:
        import katana.turn.headless       # noqa: F401  loaded while the text is on its way: the voice starts a turn ahead
    prompt = " ".join(words) or sys.stdin.read()
    if os.environ.pop("KATANA_STANDBY", "") and prompt.strip():
        from katana import update
        update.register()
    if not prompt.strip():
        print('Usage: python local_agent.py --print "prompt" [--json] [--output-format text|json|stream-json] '
              '[--max-turns N] [--allowed-tools grep,read_file] [--continue] [--assume] [--yes]', file=sys.stderr)
        sys.exit(1)
    from katana.turn.headless import run
    asyncio.run(run(prompt, "--json" in sys.argv))
else:
    # Configure ANSI truecolor before Textual/Rich imports choose terminal capabilities.
    os.environ.setdefault("COLORTERM", "truecolor")
    os.environ.setdefault("FORCE_COLOR", "3")
    from katana.settings import trust
    trust.ask(Path.cwd())               # before config reads the folder's settings
    try:
        from katana.tui.app import AgentApp
    except ImportError as e:
        sys.exit(f"Missing Python package ({e.name}). Install them: python install.py --configure --first-run "
                 f"(or: pip install openai ddgs textual \"mcp>=2\" pillow rich)")
    AgentApp().run(mouse=os.environ.get("AGENT_MOUSE", "1") != "0")
