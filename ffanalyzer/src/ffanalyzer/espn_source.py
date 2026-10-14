"""Load a live ESPN league into ffanalyzer's data model (via the espn_api package)."""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

from .config import Config
from .models import LeagueData, Player, Team


def _chunks(seq: List[int], n: int) -> Iterable[List[int]]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _owner_name(owners) -> str:
    if not owners:
        return ""
    o = owners[0]
    if isinstance(o, dict):
        name = f"{o.get('firstName', '')} {o.get('lastName', '')}".strip()
        return name or o.get("displayName", "")
    return str(o)


def load_espn(cfg: Config, week: Optional[int] = None, fa_size: int = 150) -> LeagueData:
    try:
        from espn_api.football import League
    except ImportError as e:  # pragma: no cover
        raise SystemExit("espn_api is not installed. Run: pip install espn_api") from e

    league = League(league_id=cfg.league_id, year=cfg.year,
                    espn_s2=cfg.espn_s2 or None, swid=cfg.swid or None)
    return from_espn_league(league, cfg, week=week, fa_size=fa_size)


def from_espn_league(league, cfg: Config, week: Optional[int] = None, fa_size: int = 150) -> LeagueData:
    """Convert an espn_api League object (already fetched) into LeagueData."""
    wk = week or league.current_week
    slot_counts = {k: v for k, v in league.settings.position_slot_counts.items() if v}

    # This week's projections, matchups, bye and injury info for every rostered player.
    box: Dict[int, object] = {}
    try:
        for b in league.box_scores(wk):
            for bp in list(b.home_lineup) + list(b.away_lineup):
                box[bp.playerId] = bp
    except Exception:
        pass  # box scores can fail outside the season; we fall back to season data

    free_agents_raw = league.free_agents(week=wk, size=fa_size)

    # Full per-week scoring history (one batched request per 50 players).
    ids = [p.playerId for t in league.teams for p in t.roster] + [p.playerId for p in free_agents_raw]
    history: Dict[int, object] = {}
    for chunk in _chunks(ids, 50):
        info = league.player_info(playerId=chunk)
        if info is None:
            continue
        for p in (info if isinstance(info, list) else [info]):
            history[p.playerId] = p

    def convert(raw, team_id: Optional[int]) -> Player:
        pid = raw.playerId
        hist = history.get(pid, raw)
        bp = box.get(pid, raw if hasattr(raw, "projected_points") else None)
        stats = getattr(hist, "stats", {}) or {}
        weekly = {int(w): float(s.get("points", 0)) for w, s in stats.items()
                  if isinstance(w, int) and 0 < w < wk and "points" in s}
        proj_week = float(getattr(bp, "projected_points", 0) or stats.get(wk, {}).get("projected_points", 0) or 0)
        return Player(
            player_id=pid,
            name=raw.name,
            position=raw.position,
            pro_team=raw.proTeam,
            fantasy_team_id=team_id,
            injury_status=getattr(hist, "injuryStatus", None) or getattr(raw, "injuryStatus", None) or "ACTIVE",
            pct_owned=float(getattr(hist, "percent_owned", getattr(raw, "percent_owned", 0)) or 0),
            pct_started=float(getattr(hist, "percent_started", getattr(raw, "percent_started", 0)) or 0),
            weekly_points=weekly,
            proj_week=proj_week,
            proj_ros_avg=float(getattr(hist, "projected_avg_points", 0) or 0),
            on_bye=bool(getattr(bp, "on_bye_week", False)) if bp is not None else False,
            opponent=str(getattr(bp, "pro_opponent", "") or ""),
            opp_rank=int(getattr(bp, "pro_pos_rank", 0) or 0),
            lineup_slot=getattr(raw, "lineupSlot", "") or getattr(bp, "slot_position", "") or "",
        )

    teams: List[Team] = []
    for t in league.teams:
        teams.append(Team(
            team_id=t.team_id,
            name=t.team_name,
            abbrev=t.team_abbrev,
            owner=_owner_name(t.owners),
            roster=[convert(p, t.team_id) for p in t.roster],
            scores=[float(s) for s in t.scores],
            opponents=[o.team_id if hasattr(o, "team_id") else int(o) for o in t.schedule],
            outcomes=list(t.outcomes),
            wins=t.wins, losses=t.losses, ties=t.ties,
            points_for=float(t.points_for), points_against=float(t.points_against),
            playoff_pct=float(getattr(t, "playoff_pct", 0) or 0),
        ))

    return LeagueData(
        league_id=cfg.league_id,
        year=cfg.year,
        week=wk,
        slot_counts=slot_counts,
        teams=teams,
        free_agents=[convert(p, None) for p in free_agents_raw],
        my_team_id=cfg.team_id,
        name=getattr(league.settings, "name", ""),
    )
