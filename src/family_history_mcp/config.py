"""Configuration.

Resolution order for the config file:
  1. ``--config PATH`` command-line argument
  2. ``FAMILY_HISTORY_CONFIG`` environment variable
  3. ``~/.config/family-history-mcp/config.toml``

The GEDCOM path can be overridden with ``--gedcom PATH`` or the
``FAMILY_HISTORY_GEDCOM`` environment variable. A relative ``gedcom.path`` in
the config file is resolved against the config file's directory.
"""

from __future__ import annotations

import datetime as _dt
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG_PATH = Path("~/.config/family-history-mcp/config.toml").expanduser()


class ConfigError(Exception):
    pass


@dataclass
class Config:
    gedcom_path: Path
    living_mode: str = "mask"  # "mask" or "exclude"
    living_years: int = 110
    reference_year: int | None = None  # None means the current year; set for reproducible tests
    max_lifespan: int = 120
    min_parent_age: int = 12
    max_mother_age: int = 55
    max_father_age: int = 90
    max_results: int = 200
    home_person: str | None = None  # e.g. "@I1@": the person the tree centers on
    default_scope: str = "direct"   # direct | blood | all
    map_aliases: dict[str, str] = field(default_factory=dict)  # place text -> map name (web app)

    @property
    def current_year(self) -> int:
        return self.reference_year or _dt.date.today().year


def normalize_id(pid: str | None) -> str | None:
    if not pid:
        return None
    pid = str(pid).strip()
    return pid if pid.startswith("@") else f"@{pid}@"


SCOPES = ("direct", "blood", "all")


def load_config(config_path: str | None = None, gedcom_override: str | None = None,
                home_override: str | None = None) -> Config:
    path_str = config_path or os.environ.get("FAMILY_HISTORY_CONFIG")
    path = Path(path_str).expanduser() if path_str else DEFAULT_CONFIG_PATH
    data: dict = {}
    if path.exists():
        with path.open("rb") as f:
            data = tomllib.load(f)
    elif path_str:
        raise ConfigError(f"config file not found: {path}")

    gedcom = gedcom_override or os.environ.get("FAMILY_HISTORY_GEDCOM") or data.get("gedcom", {}).get("path")
    if not gedcom:
        raise ConfigError(
            "No GEDCOM path configured. Set [gedcom] path in "
            f"{path} or the FAMILY_HISTORY_GEDCOM environment variable."
        )
    gpath = Path(gedcom).expanduser()
    if not gpath.is_absolute() and path.exists() and not (gedcom_override or os.environ.get("FAMILY_HISTORY_GEDCOM")):
        gpath = (path.parent / gpath).resolve()

    tree = data.get("tree", {})
    privacy = data.get("privacy", {})
    quality = data.get("quality", {})
    cfg = Config(
        gedcom_path=gpath,
        living_mode=privacy.get("living_mode", "mask"),
        living_years=int(privacy.get("living_years", 110)),
        reference_year=privacy.get("reference_year"),
        max_lifespan=int(quality.get("max_lifespan", 120)),
        min_parent_age=int(quality.get("min_parent_age", 12)),
        max_mother_age=int(quality.get("max_mother_age", 55)),
        max_father_age=int(quality.get("max_father_age", 90)),
        home_person=normalize_id(home_override or os.environ.get("FAMILY_HISTORY_HOME") or tree.get("home_person")),
        default_scope=tree.get("default_scope", "direct"),
        map_aliases={str(k): str(v) for k, v in data.get("map", {}).get("aliases", {}).items()},
    )
    if cfg.default_scope not in SCOPES:
        raise ConfigError(f"tree.default_scope must be one of {', '.join(SCOPES)}")
    if cfg.living_mode not in ("mask", "exclude"):
        raise ConfigError("privacy.living_mode must be 'mask' or 'exclude'")
    return cfg
