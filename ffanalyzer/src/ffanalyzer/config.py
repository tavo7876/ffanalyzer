"""Configuration: one or more ESPN leagues, each with a short name.

The config file (~/.config/ffanalyzer/config.toml, or ./ffanalyzer.toml) looks like:

    default = "friends"

    # Cookies shared by every league (they belong to your ESPN account, not a league)
    espn_s2 = "..."
    swid = "{...}"

    [leagues.friends]
    league_id = 12345678
    year = 2026
    team_id = 4

    [leagues.work]
    league_id = 87654321
    year = 2026
    team_id = 9
    # a league can also set its own espn_s2 / swid if it uses a different ESPN account

Older single-league files (league_id at the top level) still work; that league is named "main".
Environment variables FF_LEAGUE_ID, FF_YEAR, FF_TEAM_ID, ESPN_S2, ESPN_SWID override the selected league.
"""
from __future__ import annotations

import datetime as _dt
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional, Tuple

USER_CONFIG = Path.home() / ".config" / "ffanalyzer" / "config.toml"
LOCAL_CONFIG = Path("ffanalyzer.toml")
LEGACY_NAME = "main"
NAME_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _default_year() -> int:
    today = _dt.date.today()
    # NFL seasons are labelled by the year they start; Jan/Feb belong to last season.
    return today.year if today.month >= 3 else today.year - 1


@dataclass
class Config:
    league_id: int = 0
    year: int = 0
    team_id: Optional[int] = None
    espn_s2: str = ""
    swid: str = ""
    name: str = ""

    @property
    def is_complete(self) -> bool:
        return bool(self.league_id)


@dataclass
class ConfigFile:
    leagues: Dict[str, Config]
    default: Optional[str]
    espn_s2: str = ""   # shared cookies
    swid: str = ""
    path: Path = USER_CONFIG


def _read_raw(path: Optional[Path]) -> Tuple[dict, Path]:
    data: dict = {}
    used = path or USER_CONFIG
    for p in ([path] if path else [USER_CONFIG, LOCAL_CONFIG]):
        if p and p.exists():
            with open(p, "rb") as f:
                raw = tomllib.load(f)
            # Merge leagues tables instead of replacing them.
            leagues = {**data.get("leagues", {}), **raw.get("leagues", {})}
            data.update(raw)
            if leagues:
                data["leagues"] = leagues
            used = p
    return data, used


def read_config_file(path: Optional[Path] = None) -> ConfigFile:
    data, used = _read_raw(path)
    s2, swid = data.get("espn_s2", ""), data.get("swid", "")
    leagues: Dict[str, Config] = {}
    for name, d in data.get("leagues", {}).items():
        leagues[name] = Config(
            league_id=int(d.get("league_id", 0)),
            year=int(d.get("year") or _default_year()),
            team_id=int(d["team_id"]) if d.get("team_id") is not None else None,
            espn_s2=d.get("espn_s2", ""),
            swid=d.get("swid", ""),
            name=name,
        )
    if data.get("league_id"):  # legacy flat file
        leagues.setdefault(LEGACY_NAME, Config(
            league_id=int(data["league_id"]),
            year=int(data.get("year") or _default_year()),
            team_id=int(data["team_id"]) if data.get("team_id") is not None else None,
            name=LEGACY_NAME,
        ))
    default = data.get("default")
    if default not in leagues:
        default = next(iter(leagues), None)
    return ConfigFile(leagues=leagues, default=default, espn_s2=s2, swid=swid, path=used)


def load_config(path: Optional[Path] = None, league: Optional[str] = None) -> Config:
    """The settings for one league (the default one unless `league` is given)."""
    cf = read_config_file(path)
    if league is not None:
        match = _match_name(cf, league)
        cfg = cf.leagues[match]
    elif cf.default:
        cfg = cf.leagues[cf.default]
    else:
        cfg = Config(year=_default_year())
    # Fill in shared cookies, then apply environment overrides.
    cfg = Config(**{**cfg.__dict__})
    cfg.espn_s2 = cfg.espn_s2 or cf.espn_s2
    cfg.swid = cfg.swid or cf.swid
    env = os.environ
    if env.get("FF_LEAGUE_ID"):
        cfg.league_id = int(env["FF_LEAGUE_ID"])
    if env.get("FF_YEAR"):
        cfg.year = int(env["FF_YEAR"])
    if env.get("FF_TEAM_ID"):
        cfg.team_id = int(env["FF_TEAM_ID"])
    cfg.espn_s2 = env.get("ESPN_S2") or cfg.espn_s2
    cfg.swid = env.get("ESPN_SWID") or cfg.swid
    cfg.year = cfg.year or _default_year()
    return cfg


def _match_name(cf: ConfigFile, query: str) -> str:
    if query in cf.leagues:
        return query
    q = query.lower()
    hits = [n for n in cf.leagues if n.lower().startswith(q)]
    if len(hits) == 1:
        return hits[0]
    names = ", ".join(cf.leagues) or "(none yet — run ffa setup)"
    raise KeyError(f"No saved league called '{query}'. Saved leagues: {names}")


def _q(s: str) -> str:
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"') + '"'


def write_config_file(cf: ConfigFile, path: Optional[Path] = None) -> Path:
    path = path or cf.path
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# ffanalyzer configuration — see `ffa leagues`", ""]
    if cf.default:
        lines.append(f"default = {_q(cf.default)}")
    if cf.espn_s2:
        lines.append(f"espn_s2 = {_q(cf.espn_s2)}")
    if cf.swid:
        lines.append(f"swid = {_q(cf.swid)}")
    for name, c in cf.leagues.items():
        lines += ["", f"[leagues.{name}]", f"league_id = {c.league_id}", f"year = {c.year}"]
        if c.team_id is not None:
            lines.append(f"team_id = {c.team_id}")
        if c.espn_s2 and c.espn_s2 != cf.espn_s2:
            lines.append(f"espn_s2 = {_q(c.espn_s2)}")
        if c.swid and c.swid != cf.swid:
            lines.append(f"swid = {_q(c.swid)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        path.chmod(0o600)  # cookies are effectively a login — keep them private
    except OSError:
        pass
    return path


def save_league(cfg: Config, name: str, make_default: bool = False,
                path: Optional[Path] = None) -> Path:
    """Add or update one named league. Cookies go to the shared slot when possible."""
    if not NAME_RE.match(name):
        raise ValueError("League names can only use letters, numbers, - and _ (e.g. 'friends', 'work-2026').")
    cf = read_config_file(path)
    cfg = Config(**{**cfg.__dict__, "name": name})
    if cfg.espn_s2 or cfg.swid:
        if not cf.espn_s2 and not cf.swid:
            cf.espn_s2, cf.swid = cfg.espn_s2, cfg.swid   # first cookies saved become the shared ones
        if cfg.espn_s2 == cf.espn_s2 and cfg.swid == cf.swid:
            cfg.espn_s2 = cfg.swid = ""                    # same account: don't store twice
    cf.leagues[name] = cfg
    if make_default or not cf.default:
        cf.default = name
    return write_config_file(cf, path or (cf.path if cf.path.exists() else USER_CONFIG))


def remove_league(name: str, path: Optional[Path] = None) -> Path:
    cf = read_config_file(path)
    match = _match_name(cf, name)
    del cf.leagues[match]
    if cf.default == match:
        cf.default = next(iter(cf.leagues), None)
    return write_config_file(cf, path)


def set_default(name: str, path: Optional[Path] = None) -> str:
    cf = read_config_file(path)
    cf.default = _match_name(cf, name)
    write_config_file(cf, path)
    return cf.default


# Backwards-compatible helper used by older code/tests.
def save_config(cfg: Config, path: Path = USER_CONFIG) -> Path:
    return save_league(cfg, cfg.name or LEGACY_NAME, path=path)
