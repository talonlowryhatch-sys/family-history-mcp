"""The first-run setup script writes a config the loader can read."""

import importlib.util
from pathlib import Path

from family_history_mcp.config import load_config

spec = importlib.util.spec_from_file_location("setup_local", Path(__file__).parents[1] / "scripts" / "setup_local.py")
setup_local = importlib.util.module_from_spec(spec)
spec.loader.exec_module(setup_local)


def test_clean_path_handles_quotes_and_dragged_spaces():
    assert setup_local.clean_path("'/a b/My Tree.ged'") == Path("/a b/My Tree.ged")
    assert setup_local.clean_path('"/a b/x.ged"  ') == Path("/a b/x.ged")
    assert setup_local.clean_path("/Users/me/My\\ Family\\ Tree.ged") == Path("/Users/me/My Family Tree.ged")


def test_rendered_config_round_trips(tmp_path):
    ged = tmp_path / 'Odd "name" \\ tree.ged'
    ged.write_text("0 HEAD\n0 TRLR\n", encoding="utf-8")
    cfg = tmp_path / "config.toml"
    cfg.write_text(setup_local.render_config(ged, "@I1@"), encoding="utf-8")
    loaded = load_config(str(cfg))
    assert loaded.gedcom_path == ged and loaded.home_person == "@I1@"
    assert loaded.map_aliases == {}
