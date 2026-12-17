"""Interactive first-time setup: writes the config file and checks that the GEDCOM loads.

Run by Install-Mac.command / Install-Windows.bat after the package is installed.
It only reads your GEDCOM file and writes one config file in your home folder.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

DEFAULT_CONFIG = Path("~/.config/family-history-mcp/config.toml").expanduser()


def clean_path(raw: str) -> Path:
    """Accept a path typed, pasted or dragged into the terminal."""
    s = raw.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        s = s[1:-1]
    if "\\ " in s and not sys.platform.startswith("win"):
        s = s.replace("\\ ", " ")  # macOS Terminal escapes spaces when you drag a file in
    return Path(s).expanduser()


def toml_string(value: str) -> str:
    # JSON string escaping is valid TOML basic-string escaping for these characters.
    return json.dumps(value, ensure_ascii=False)


def render_config(gedcom: Path, home: str | None) -> str:
    lines = [
        "# Written by scripts/setup_local.py. See config.example.toml for every option.",
        "[gedcom]",
        f"path = {toml_string(gedcom.as_posix())}",
        "",
        "[tree]",
        f"home_person = {toml_string(home)}" if home else "# home_person = \"@I1@\"",
        'default_scope = "direct"',
        "",
        "[map.aliases]",
        '# "Eng." = "England"',
        "",
    ]
    return "\n".join(lines)


def ask(prompt: str, default: str | None = None) -> str:
    suffix = f" [{default}]" if default else ""
    try:
        ans = input(f"{prompt}{suffix}: ").strip()
    except EOFError:
        ans = ""
    return ans or (default or "")


def check(gedcom: Path, home: str | None) -> bool:
    from family_history_mcp.config import Config, normalize_id
    from family_history_mcp.service import FamilyHistory

    print(f"\nReading {gedcom.name} to check it (a large file can take a minute)...", flush=True)
    t0 = time.time()
    try:
        svc = FamilyHistory(Config(gedcom_path=gedcom, home_person=normalize_id(home)))
        tree = svc.tree
    except Exception as exc:  # report any load problem in plain words
        print(f"Could not read the file: {exc}")
        return False
    print(f"  Loaded in {time.time() - t0:.0f} s: {len(tree.persons):,} people, {len(tree.families):,} families, "
          f"GEDCOM {tree.version}.")
    if tree.load.warnings:
        print(f"  {len(tree.load.warnings)} parser warnings (the Data quality page lists them).")
    k = tree.kinship
    if home and not k.home:
        print(f"  Home person {normalize_id(home)} is NOT in this file. Open the .ged file in a text editor, search "
              "for your name, and use the id on the line above it (like @I123@).")
        return False
    if k.home:
        print(f"  Home person {k.home} found, with {len(k.anc_gen) - 1:,} direct ancestors in the file.")
    return True


def main() -> int:
    print("Family History setup\n")
    cfg = DEFAULT_CONFIG
    if cfg.exists():
        print(f"A config file already exists: {cfg}\n")
        print(cfg.read_text(encoding="utf-8"))
        if ask("Keep it as it is? (y/n)", "y").lower().startswith("y"):
            print("Keeping the existing config.")
            return 0
    while True:
        gedcom = clean_path(ask("Path to your .ged file (you can drag the file into this window)"))
        if gedcom.is_file():
            break
        print(f"  No file at {gedcom}. Try again.")
    home = ask("Your person id in the file (home person)", "@I1@").strip() or None
    if not check(gedcom, home):
        if not ask("Save the config anyway? (y/n)", "n").lower().startswith("y"):
            print("Nothing saved. Run the installer again when ready.")
            return 1
    cfg.parent.mkdir(parents=True, exist_ok=True)
    if cfg.exists():
        backup = cfg.with_suffix(".toml.bak")
        backup.write_text(cfg.read_text(encoding="utf-8"), encoding="utf-8")
        print(f"  Old config saved as {backup}")
    cfg.write_text(render_config(gedcom.resolve(), home), encoding="utf-8")
    print(f"\nSaved {cfg}")
    print("Setup is done. Start the app with Start-Mac.command (Mac) or Start-Windows.bat (Windows).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
