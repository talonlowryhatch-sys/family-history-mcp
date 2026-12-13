import pytest

from family_history_mcp.config import ConfigError, load_config


def test_relative_path_resolved_against_config(tmp_path, monkeypatch):
    monkeypatch.delenv("FAMILY_HISTORY_GEDCOM", raising=False)
    cfg_file = tmp_path / "config.toml"
    cfg_file.write_text('[gedcom]\npath = "tree.ged"\n[privacy]\nliving_mode = "exclude"\nliving_years = 100\n')
    cfg = load_config(str(cfg_file))
    assert cfg.gedcom_path == (tmp_path / "tree.ged").resolve()
    assert cfg.living_mode == "exclude" and cfg.living_years == 100


def test_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("FAMILY_HISTORY_CONFIG", str(tmp_path / "none.toml"))
    with pytest.raises(ConfigError):
        load_config()
    monkeypatch.delenv("FAMILY_HISTORY_CONFIG")
    monkeypatch.setenv("FAMILY_HISTORY_GEDCOM", "/x/y.ged")
    assert str(load_config(None).gedcom_path) == "/x/y.ged"


def test_bad_mode(tmp_path, monkeypatch):
    monkeypatch.delenv("FAMILY_HISTORY_GEDCOM", raising=False)
    f = tmp_path / "c.toml"
    f.write_text('[gedcom]\npath = "/a.ged"\n[privacy]\nliving_mode = "show"\n')
    with pytest.raises(ConfigError):
        load_config(str(f))


def test_home_person_from_config_and_env(tmp_path, monkeypatch):
    monkeypatch.delenv("FAMILY_HISTORY_GEDCOM", raising=False)
    monkeypatch.delenv("FAMILY_HISTORY_HOME", raising=False)
    f = tmp_path / "c.toml"
    f.write_text('[gedcom]\npath = "/a.ged"\n[tree]\nhome_person = "I42"\ndefault_scope = "blood"\n')
    cfg = load_config(str(f))
    assert cfg.home_person == "@I42@" and cfg.default_scope == "blood"
    monkeypatch.setenv("FAMILY_HISTORY_HOME", "@I7@")
    assert load_config(str(f)).home_person == "@I7@"
    assert load_config(str(f), home_override="I9").home_person == "@I9@"
    f.write_text('[gedcom]\npath = "/a.ged"\n[tree]\ndefault_scope = "cousins"\n')
    with pytest.raises(ConfigError):
        load_config(str(f))
