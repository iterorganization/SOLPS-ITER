"""``askthedocs shortcut`` — one launcher icon per platform.

The per-OS split lives HERE and only here: every writer bakes the
absolute path of the installed ``askthedocs`` console entry point
(resolved at install time; a moved or deleted install needs the
command again, and a click on the old icon says so), is idempotent
(re-running overwrites, and names the install the old icon started
when that was another one), and every placement is named loudly.
All user-level, no admin on any platform:

* macOS: a minimal generated ``.app`` bundle under ``~/Applications``
         (no code signing needed for a locally created bundle),
         carrying the wordmark-tick icon;
* Linux: a ``.desktop`` entry in ``~/.local/share/applications`` that
         runs a small shell script kept beside it, with the tick icon
         in the per-user hicolor tree;
* Windows: a ``.lnk`` in the per-user Start Menu Programs folder (the
           one Start-Menu shape that can carry an icon), launching a
           ``.cmd`` kept in ``%LOCALAPPDATA%\\askthedocs``.

The click runs ``askthedocs open`` — the idempotent core that is
byte-identical everywhere (:mod:`askthedocs.launch`).  The icon
assets ship INSIDE the package (``assets/`` beside this module, the
web favicon rendered per platform); a missing asset, or a ``.lnk``
the stock PowerShell cannot build, degrades to an icon-less
launcher with a note — the icon is an enhancement, never a gate.

WHAT A LAUNCHER CARRIES. The path of the program it starts (a
desktop launcher cannot start without one) and the folder the
command ran in (the launcher starts there while the folder exists,
and from the home folder when it is gone). Of the environment of
that moment only ``$ASKTHEDOCS_DB`` and ``$ASKTHEDOCS_STATIC``,
when they are set: a clicked icon inherits no shell environment, and
the index home and the corpus root are read back from the records
the tools write, as every face does when the variables are absent.

WHEN THE PROGRAM IS GONE. A click says so, names the missing
program and the remedy (the ``shortcut`` command again, from the
install you want), and exits with code 1: in a dialog on macOS,
through the first desktop notifier a Linux machine has, in console
lines that wait for a key on Windows, and on macOS and Linux always
as one line in ``launcher.log`` in the askthedocs data folder.

There is one launcher per user, as there is one service per user.
A command that installs the icon reads the program path of the
launcher it replaces and names it when it is another install's;
``shortcut --remove`` names the one it takes out.
"""

from __future__ import annotations

import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

APP_NAME = "Askthedocs"
CMD = ("askthedocs", "open")

# the script the macOS bundle and the Linux entry run; one name on both
SCRIPT_NAME = "askthedocs-open"

# what a launcher says when its program is gone. The remedy is the same
# in every message and on every platform
GONE = ("The askthedocs icon cannot start: its program is no longer "
        "on this machine.")
REMEDY = ("To point the icon at another install, run askthedocs "
          "shortcut again from the install you want, in a terminal.")

# the log of the clicks that could not start: one line each, in the
# askthedocs data folder (the default one; a moved index home does not
# move it)
LAUNCHER_LOG = ".local/share/askthedocs/launcher.log"

# the variables a launcher re-exports, those set when it was made: a
# database file named directly and a web client folder. Nothing else is
# carried: the index home and the corpus root are found through their
# records
BAKED_ENV = ("ASKTHEDOCS_DB", "ASKTHEDOCS_STATIC")

# the two ways the shell body says its message: in a dialog (macOS) or
# through the first desktop notifier the machine has (Linux)
DIALOG = "dialog"
NOTIFIER = "notifier"

# the Linux notifiers in the order a launcher asks them, each with the
# line that shows the message in it
_NOTIFIER_COMMANDS = {
    "zenity": 'zenity --error --title Askthedocs --text "$message"',
    "kdialog": 'kdialog --title Askthedocs --error "$message"',
    "xmessage": 'xmessage -center "$message"',
    "notify-send": 'notify-send --urgency=critical --app-name Askthedocs '
                   'Askthedocs "$message"',
}

# the lines of a launcher that name the program it starts. A launcher
# assigns it first; one made before that line existed names it on the
# line that runs it, and both are read
_ASSIGNMENT = re.compile(r"(?m)^program=(.*)$")
_RUN_LINE = re.compile(r"\bexec (['\"])(.+?)\1 open")
_SET_LINE = re.compile(r'(?m)^set "program=(.*)"\r?$')
_CMD_RUN_LINE = re.compile(r'(?m)^"(.*)" open\r?$')


def _program_in(text: str, *, windows: bool) -> str | None:
    """The path of the program that a launcher's *text* names, or
    None when it names none. The assigned path is read back through
    the shell's own quoting, so it comes out as it was written."""
    if windows:
        for shape in (_SET_LINE, _CMD_RUN_LINE):
            found = shape.search(text)
            if found:
                return found.group(1)
        return None
    found = _ASSIGNMENT.search(text)
    if found:
        try:
            return shlex.split(found.group(1))[0]
        except ValueError:
            pass
    found = _RUN_LINE.search(text)
    return found.group(2) if found else None


def _baked_values() -> dict[str, str]:
    """The environment the launcher re-exports: every variable of
    BAKED_ENV that is set when the launcher is made. os.environ is
    read, never mutated."""
    return {k: os.environ[k] for k in BAKED_ENV if k in os.environ}


def _asset(name: str) -> Path | None:
    """A vendored icon asset shipped inside the installed package,
    or None when absent (the writers then install icon-less; the
    icon is an enhancement, never a gate)."""
    p = Path(__file__).resolve().parent / "assets" / name
    return p if p.is_file() else None


def _cli_path() -> Path:
    """Absolute path of the installed console entry point — baked
    into the shortcut at install time.  Resolved from THIS very
    executable first (``.venv/bin/askthedocs shortcut`` runs the
    entry point by absolute path without the venv ever being on
    PATH — the field test bit exactly there), then PATH."""
    argv0 = Path(sys.argv[0])
    is_win = os.name == "nt" or sys.platform == "win32"
    name_ok = (argv0.name.lower() in (CMD[0], f"{CMD[0]}.exe")
               if is_win else argv0.name == CMD[0])
    if name_ok and argv0.is_file():
        return argv0.resolve()
    found = shutil.which(CMD[0])
    if found is None:
        raise SystemExit(
            "error: the askthedocs command was not found; run this "
            "from the installed entry point (e.g. "
            ".venv/bin/askthedocs shortcut) or with its venv "
            "activated")
    return Path(found).resolve()


def _launch_dir() -> Path:
    """The directory the shortcut was created in: the launcher starts
    there while it exists, so the cwd ladder (./askthedocs-db/, the
    unpacked web client beside) resolves exactly as the terminal flow
    does. A clicked icon would otherwise start at / and find nothing.
    A directory that is gone sends the launcher on from the home
    folder."""
    return Path.cwd().resolve()


def _sh_quote(value: Path | str) -> str:
    """One shell word: the value in single quotes, whatever it holds."""
    return "'" + str(value).replace("'", "'\\''") + "'"


def _env_lines(shell: str) -> str:
    """The lines that set in the launcher the variables of BAKED_ENV
    set when it is made, for ``sh`` or for ``cmd``; an empty string
    when none is set. Without them the icon would lose the database
    file or the web client folder the terminal flow had."""
    present = list(_baked_values().items())
    if not present:
        return ""
    if shell == "sh":
        body = "".join(f"export {k}={_sh_quote(v)}\n" for k, v in present)
    else:  # cmd
        body = "".join(f'set "{k}={v}"\r\n' for k, v in present)
    return body


def _shell_body(cli: Path, notice: str) -> str:
    """The script that the macOS bundle and the Linux entry run: one
    body for both. It starts *cli* from the folder the launcher was
    made in (the home folder when that one is gone), with the
    variables of BAKED_ENV. When *cli* is gone the script says so and
    names the remedy: in a dialog (:data:`DIALOG`, macOS) or through
    the first desktop notifier the machine has (:data:`NOTIFIER`,
    Linux), always with one line in :data:`LAUNCHER_LOG`. It then
    exits with code 1."""
    says = [
        '    message="' + GONE,
        "$program",
        REMEDY + '"',
        f'    log="$HOME/{LAUNCHER_LOG}"',
        '    mkdir -p "${log%/*}" 2>/dev/null',
        ("    echo \"$(date '+%Y-%m-%d %H:%M:%S') the icon cannot "
         'start; its program is missing: $program" 2>/dev/null >> "$log"'),
    ]
    if notice == DIALOG:
        says += [
            "    if command -v osascript >/dev/null 2>&1; then",
            ("        osascript -e 'on run argv' -e 'display dialog "
             "(item 1 of argv) with title \"Askthedocs\" buttons {\"OK\"} "
             "default button \"OK\"' -e 'end run' \"$message\" "
             ">/dev/null 2>&1"),
            "    fi",
        ]
    else:
        says += [
            "    for notifier in " + " ".join(_NOTIFIER_COMMANDS) + "; do",
            '        if command -v "$notifier" >/dev/null 2>&1; then',
            '            case "$notifier" in',
            *(f"                {name}) {command} >/dev/null 2>&1 ;;"
              for name, command in _NOTIFIER_COMMANDS.items()),
            "            esac",
            "            break",
            "        fi",
            "    done",
        ]
    lines = [
        "#!/bin/sh",
        f"program={_sh_quote(cli)}",
        f"folder={_sh_quote(_launch_dir())}",
        'if [ ! -x "$program" ]; then',
        *says,
        "    exit 1",
        "fi",
        'cd "$folder" 2>/dev/null || cd "$HOME"',
        *_env_lines("sh").splitlines(),
        f'exec "$program" {" ".join(CMD[1:])}',
        "",
    ]
    return "\n".join(lines)


def _cmd_body(cli: Path) -> str:
    """The ``.cmd`` the Windows shortcut runs, with the guards of the
    shell body: the program is checked first, and a missing one is
    said in console lines that wait for a key, before the exit with
    code 1; then the launcher enters the folder it was made in, or
    the home folder when that one is gone."""
    lines = [
        "@echo off",
        f'set "program={cli}"',
        'if exist "%program%" goto run',
        f"echo {GONE}",
        'echo     "%program%"',
        f"echo {REMEDY}",
        "pause",
        "exit /b 1",
        ":run",
        f'cd /d "{_launch_dir()}" 2>nul',
        'if errorlevel 1 cd /d "%USERPROFILE%"',
        *_env_lines("cmd").splitlines(),
        f'"%program%" {" ".join(CMD[1:])}',
        "",
    ]
    return "\r\n".join(lines)


# ---------------------------------------------------------------- darwin

def install_darwin(cli: Path) -> Path:
    """A minimal .app bundle: Info.plist + the shell body as its
    executable.  Locally created bundles need no code signing
    (Gatekeeper's quarantine bit only applies to downloaded files).
    A clicked icon inherits neither a folder nor a shell environment:
    the body starts in the folder of the install while it exists and
    sets the variables of BAKED_ENV."""
    app = Path.home() / "Applications" / f"{APP_NAME}.app"
    macos = app / "Contents" / "MacOS"
    macos.mkdir(parents=True, exist_ok=True)
    icon = _asset("appicon.icns")
    icon_key = ""
    if icon is not None:
        resources = app / "Contents" / "Resources"
        resources.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(icon, resources / "appicon.icns")
        icon_key = ('  <key>CFBundleIconFile</key>'
                    '<string>appicon.icns</string>\n')
    (app / "Contents" / "Info.plist").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict>\n'
        f'  <key>CFBundleName</key><string>{APP_NAME}</string>\n'
        '  <key>CFBundleIdentifier</key><string>local.askthedocs'
        '</string>\n'
        '  <key>CFBundleExecutable</key><string>askthedocs-open'
        '</string>\n'
        '  <key>CFBundlePackageType</key><string>APPL</string>\n'
        + icon_key +
        '</dict></plist>\n', encoding="utf-8")
    exe = macos / SCRIPT_NAME
    exe.write_text(_shell_body(cli, DIALOG), encoding="utf-8")
    exe.chmod(0o755)
    return app


def remove_darwin() -> Path:
    app = Path.home() / "Applications" / f"{APP_NAME}.app"
    shutil.rmtree(app, ignore_errors=True)
    return app


# ---------------------------------------------------------------- linux

def install_linux(cli: Path) -> Path:
    """A .desktop entry that runs the shell body kept beside it. The
    Exec line of a desktop entry holds one command line, and the body
    has a guard and a loop, so the body is a script of its own and the
    entry only starts it."""
    applications = Path.home() / ".local" / "share" / "applications"
    applications.mkdir(parents=True, exist_ok=True)
    script = applications / SCRIPT_NAME
    script.write_text(_shell_body(cli, NOTIFIER), encoding="utf-8")
    script.chmod(0o755)
    icon = _asset("favicon.svg")
    icon_line = ""
    if icon is not None:
        icon_dest = (Path.home() / ".local" / "share" / "icons"
                     / "hicolor" / "scalable" / "apps"
                     / "askthedocs.svg")
        icon_dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(icon, icon_dest)
        icon_line = "Icon=askthedocs\n"
    desktop = applications / "askthedocs.desktop"
    desktop.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        f"Name={APP_NAME}\n"
        "Comment=SOLPS-ITER knowledge layer\n"
        f'Exec=sh "{script}"\n'
        "Terminal=false\n"
        "Categories=Science;\n"
        + icon_line, encoding="utf-8")
    return desktop


def remove_linux() -> Path:
    applications = (Path.home() / ".local" / "share" / "applications")
    desktop = applications / "askthedocs.desktop"
    desktop.unlink(missing_ok=True)
    (applications / SCRIPT_NAME).unlink(missing_ok=True)
    (Path.home() / ".local" / "share" / "icons" / "hicolor"
     / "scalable" / "apps" / "askthedocs.svg").unlink(missing_ok=True)
    return desktop


# -------------------------------------------------------------- windows

def _ps_quote(value: Path | str) -> str:
    """Single-quote a path for the PowerShell command line."""
    return str(value).replace("'", "''")


def _make_lnk(lnk: Path, target: Path, workdir: Path,
              icon: Path) -> None:
    """Create a .lnk via the stock PowerShell COM wrapper: no admin,
    no script file on disk, safe under the default execution policy
    (``-Command`` is not a script)."""
    ps = (
        "$s = (New-Object -ComObject WScript.Shell)"
        f".CreateShortcut('{_ps_quote(lnk)}'); "
        f"$s.TargetPath = '{_ps_quote(target)}'; "
        f"$s.WorkingDirectory = '{_ps_quote(workdir)}'; "
        f"$s.IconLocation = '{_ps_quote(icon)},0'; "
        "$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                   check=True, capture_output=True)


def install_windows(cli: Path) -> Path:
    """A .lnk in the per-user Start Menu carrying the tick icon and
    launching a real .cmd kept beside the icon in
    ``%LOCALAPPDATA%\\askthedocs`` (the .cmd carries what the
    launchers on the other platforms carry, and guards the same
    way).  With no icon asset, or a PowerShell that cannot build the
    .lnk, the writer falls back to the icon-less .cmd directly in the
    menu with a note: the launcher always installs, the icon never
    gates it."""
    home = Path.home()
    menu = (home / "AppData" / "Roaming" / "Microsoft" / "Windows"
            / "Start Menu" / "Programs")
    menu.mkdir(parents=True, exist_ok=True)
    data = home / "AppData" / "Local" / "askthedocs"
    data.mkdir(parents=True, exist_ok=True)
    cmd = data / "askthedocs-launch.cmd"
    cmd.write_text(_cmd_body(cli), encoding="utf-8", newline="")
    icon = _asset("appicon.ico")
    if icon is None:
        fallback = menu / "askthedocs.cmd"
        shutil.copyfile(cmd, fallback)
        return fallback
    icon_dest = data / "appicon.ico"
    shutil.copyfile(icon, icon_dest)
    lnk = menu / f"{APP_NAME}.lnk"
    try:
        # the shortcut starts in the home folder, which is always
        # there: changing folder is the body's step (the folder of the
        # install, or the home folder when that one is gone), so
        # Windows is never asked to start in a folder that may be gone
        _make_lnk(lnk, cmd, home, icon_dest)
    except (OSError, subprocess.CalledProcessError) as exc:
        fallback = menu / "askthedocs.cmd"
        shutil.copyfile(cmd, fallback)
        print(f"note: the Start Menu entry installed WITHOUT the "
              f"icon (the .lnk could not be created: {exc}); the "
              f"launcher itself is at {fallback}", file=sys.stderr)
        return fallback
    return lnk


def remove_windows() -> Path:
    menu = (Path.home() / "AppData" / "Roaming" / "Microsoft"
            / "Windows" / "Start Menu" / "Programs")
    lnk = menu / f"{APP_NAME}.lnk"
    lnk.unlink(missing_ok=True)
    # the icon-less fallback (and pre-icon installs) lived here
    (menu / "askthedocs.cmd").unlink(missing_ok=True)
    shutil.rmtree(Path.home() / "AppData" / "Local" / "askthedocs",
                  ignore_errors=True)
    return lnk


# ------------------------------------------------------------- dispatch

def _launcher_files() -> list[Path]:
    """The files of this platform's launcher that name the program it
    starts, the one written now first."""
    home = Path.home()
    if sys.platform == "darwin":
        return [home / "Applications" / f"{APP_NAME}.app" / "Contents"
                / "MacOS" / SCRIPT_NAME]
    if os.name == "nt":
        return [home / "AppData" / "Local" / "askthedocs"
                / "askthedocs-launch.cmd",
                home / "AppData" / "Roaming" / "Microsoft" / "Windows"
                / "Start Menu" / "Programs" / "askthedocs.cmd"]
    return [home / ".local" / "share" / "applications" / SCRIPT_NAME,
            home / ".local" / "share" / "applications"
            / "askthedocs.desktop"]


def pointed_at() -> str | None:
    """The path of the program the launcher on this machine starts,
    or None when there is no launcher. Read it before a launcher is
    replaced or removed: the text that names the program goes with
    it."""
    windows = os.name == "nt"
    for path in _launcher_files():
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found = _program_in(text, windows=windows)
        if found is not None:
            return found
    return None


def install() -> Path:
    """Write this platform's launcher; returns its path (the caller
    prints it loudly).  There is one launcher per user: when it
    replaces one that started the program of another install, the
    line that names that install is printed here, for every command
    that installs the icon."""
    cli = _cli_path()
    old = pointed_at()
    if sys.platform == "darwin":
        path = install_darwin(cli)
    elif os.name == "nt":
        path = install_windows(cli)
    else:
        path = install_linux(cli)
    if old is not None and old != str(cli):
        print(f"note: this launcher replaces one that pointed at {old}")
    return path


def remove() -> Path:
    if sys.platform == "darwin":
        return remove_darwin()
    if os.name == "nt":
        return remove_windows()
    return remove_linux()
