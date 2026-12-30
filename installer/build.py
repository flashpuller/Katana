"""Builds the program into build/, the same for Windows, macOS and Linux. Runs on any of them: a click on build.cmd
(Windows) or build.command (macOS, Linux), or python installer/build.py.

    build/katana/       the program (made anew every time)
    build/katana.zip    the same, packed by zip_program.py: auto-update (katana/update.py), install.ps1 and
                           install.sh download it from the GitHub release

Tests, developer docs and personal data (sessions, keys, indexes) never go in. Electron is not inside: setup downloads the build for the user's own computer
(agent/katana/webapp/electron.py).
"""
import shutil
import sys
from pathlib import Path

import zip_program

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
AGENT = ROOT / "agent"
BUILD = ROOT / "build"

NOT_SHIPPED = shutil.ignore_patterns(
    # folders
    "tests", "__pycache__", ".git", ".katana", ".pytest_cache", "sessions", ".agent-home", "outputs", "checkpoints",
    "memory", "bg", "tags_cache", "node_modules",
    # files
    "run_all_tests.py", "run_all_tests.bat", "TESTING.md", "*_REPORT.md", "start.bat", "katana.bat", "configure.bat",
    "settings.json", "config.json", "cloud_config.json", "permissions.json", "state.json", "mcp.json",
    "input_history.jsonl", "*.dpapi", "*.db", "*.pyc", "*.log", "*.bat.old", "*.bak*")
PERSONAL = ("*.db", "*.dpapi", "config.json", "*.jsonl")


def build():
    sys.path.insert(0, str(AGENT))
    import install
    if not install.window_page():         # ui/ (Angular), built when it is missing or older than its source
        sys.exit(1)
    app = BUILD / "katana"
    if app.exists():
        shutil.rmtree(app)
    shutil.copytree(AGENT, app, ignore=NOT_SHIPPED)
    shutil.copytree(ROOT / "desktop", app / "desktop", ignore=NOT_SHIPPED)
    personal = [str(path) for pattern in PERSONAL for path in app.rglob(pattern)]
    if personal:
        sys.exit("Personal data in build/katana, build stopped: " + ", ".join(personal))
    zip_program.pack(app, BUILD / "katana.zip")
    print(f"""
  Done: {BUILD}
    open the app:  python "{app / 'local_agent.py'}" --app
    install it:    python "{app / 'install.py'}"
""")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # npm prints characters a redirected output may not have
    build()
