import tomllib

import pytest

from ffanalyzer.config import (Config, load_config, read_config_file, remove_league, save_league,
                               set_default)


@pytest.fixture(autouse=True)
def no_env(monkeypatch):
    for k in ("FF_LEAGUE_ID", "FF_YEAR", "FF_TEAM_ID", "ESPN_S2", "ESPN_SWID"):
        monkeypatch.delenv(k, raising=False)


def test_multiple_leagues_share_cookies(tmp_path):
    path = tmp_path / "c.toml"
    save_league(Config(league_id=111, year=2026, team_id=3, espn_s2="S2", swid="{W}"), "friends", path=path)
    save_league(Config(league_id=222, year=2026, team_id=7, espn_s2="S2", swid="{W}"), "work", path=path)
    raw = tomllib.loads(path.read_text())
    assert raw["default"] == "friends"
    assert raw["espn_s2"] == "S2" and "espn_s2" not in raw["leagues"]["work"]  # stored once

    assert load_config(path).league_id == 111
    work = load_config(path, league="work")
    assert (work.league_id, work.team_id, work.espn_s2, work.swid) == (222, 7, "S2", "{W}")
    assert load_config(path, league="wo").league_id == 222  # prefix match

    set_default("work", path)
    assert load_config(path).league_id == 222
    remove_league("work", path)
    cf = read_config_file(path)
    assert list(cf.leagues) == ["friends"] and cf.default == "friends"


def test_league_with_its_own_account(tmp_path):
    path = tmp_path / "c.toml"
    save_league(Config(league_id=1, year=2026, espn_s2="A", swid="{A}"), "mine", path=path)
    save_league(Config(league_id=2, year=2026, espn_s2="B", swid="{B}"), "brother", path=path)
    assert load_config(path, league="brother").espn_s2 == "B"
    assert load_config(path, league="mine").espn_s2 == "A"


def test_legacy_single_league_file(tmp_path):
    path = tmp_path / "c.toml"
    path.write_text('league_id = 555\nyear = 2026\nteam_id = 2\nespn_s2 = "S"\nswid = "{X}"\n')
    cfg = load_config(path)
    assert (cfg.league_id, cfg.team_id, cfg.espn_s2, cfg.name) == (555, 2, "S", "main")
    save_league(Config(league_id=9, year=2026), "second", path=path)  # migrates cleanly
    cf = read_config_file(path)
    assert set(cf.leagues) == {"main", "second"} and cf.default == "main"


def test_unknown_league_lists_saved(tmp_path):
    path = tmp_path / "c.toml"
    save_league(Config(league_id=1, year=2026), "friends", path=path)
    with pytest.raises(KeyError, match="friends"):
        load_config(path, league="nope")


def test_bad_name(tmp_path):
    with pytest.raises(ValueError):
        save_league(Config(league_id=1, year=2026), "my league", path=tmp_path / "c.toml")
