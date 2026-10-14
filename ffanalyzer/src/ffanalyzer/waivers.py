"""Waiver wire: find the free agents that actually improve *your* team."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from .lineup import lineup_value
from .models import FLEX_ELIGIBLE, LeagueData, Player

UNAVAILABLE = {"OUT", "INJURY_RESERVE", "SUSPENSION"}


@dataclass
class Pickup:
    player: Player
    drop: Optional[Player]
    score: float          # overall add score (higher = better)
    lineup_gain: float    # change in weekly ROS starting-lineup points
    depth_gain: float     # hold-value of the add minus the player dropped
    reason: str


@dataclass
class Streamer:
    position: str
    player: Player
    week_value: float
    vs_current: float     # improvement over your current best at that position this week


@dataclass
class WaiverReport:
    pickups: List[Pickup]
    breakouts: List[Player]
    streamers: List[Streamer]


def _droppable(roster: List[Player]) -> List[Player]:
    return [p for p in roster if p.lineup_slot != "IR"]


def analyze_waivers(league: LeagueData, team_id: Optional[int] = None, top: int = 10,
                    position: Optional[str] = None) -> WaiverReport:
    team = league.team(team_id) if team_id is not None else league.my_team
    slots = league.starter_slots
    roster = _droppable(team.roster)
    ros = lambda p: p.ros_value()
    base = lineup_value(roster, slots, ros)
    flex_positions = set().union(*[FLEX_ELIGIBLE[s] for s in slots if s in FLEX_ELIGIBLE] or [set()])

    # "Waiver level": what you could pick up at each position any time (3rd-best FA).
    waiver_level: Dict[str, float] = {}
    for pos in {p.position for p in league.free_agents}:
        vals = sorted((p.ros_value() for p in league.free_agents
                       if p.position == pos and p.injury_status not in UNAVAILABLE), reverse=True)
        waiver_level[pos] = vals[min(2, len(vals) - 1)] if vals else 0.0

    def depth_worth(p: Player, pool: List[Player]) -> float:
        """How useful a player is to hold: points above what's freely available, heavily
        discounted for backups at one-starter positions that can't play flex (QB2 in 1-QB)."""
        v = p.ros_value() - waiver_level.get(p.position, 0.0)
        starters_needed = slots.get(p.position, 0)
        depth_chart = sorted((x for x in pool if x.position == p.position), key=ros, reverse=True)
        is_backup = p not in depth_chart[:starters_needed]
        if is_backup and p.position not in flex_positions and v > 0:
            v *= 0.2
        return v

    candidates = [fa for fa in league.free_agents
                  if fa.injury_status not in UNAVAILABLE and (position is None or fa.position == position.upper())]
    # Pre-filter to the most promising FAs so the drop search stays fast.
    candidates = sorted(candidates, key=ros, reverse=True)[:60]

    pickups: List[Pickup] = []
    for fa in candidates:
        best = None
        for drop in roster:
            # Never suggest dropping the only player at a dedicated position (K, D/ST, QB, TE).
            same_pos = [p for p in roster if p.position == drop.position]
            if drop.position != fa.position and len(same_pos) <= slots.get(drop.position, 0):
                continue
            new_roster = [p for p in roster if p.player_id != drop.player_id] + [fa]
            lg = round(lineup_value(new_roster, slots, ros) - base, 2)
            dg = round(depth_worth(fa, new_roster) - depth_worth(drop, roster), 2)
            score = lg + 0.25 * dg
            if best is None or score > best[0]:
                best = (score, drop, lg, dg)
        if best is None:
            continue
        score, drop, lg, dg = best
        if lg <= 0.2 and dg <= 0.5:
            continue  # not a real upgrade anywhere on the roster
        hot = fa.trend >= 3 and fa.position in flex_positions | {"QB"}
        if hot:
            score += min(1.0, 0.1 * fa.trend)  # small nudge for players heating up
        if lg > 0.2:
            reason = f"+{lg:.1f} pts/wk to your lineup"
        else:
            reason = "better bench stash"
        if hot:
            reason += ", heating up"
        pickups.append(Pickup(fa, drop, round(score, 2), lg, dg, reason))
    pickups.sort(key=lambda x: x.score, reverse=True)

    breakouts = sorted(
        (fa for fa in league.free_agents
         if fa.trend >= 3 and fa.recent_avg() >= 8 and fa.injury_status not in UNAVAILABLE
         and fa.position not in ("K", "D/ST")),
        key=lambda p: p.trend, reverse=True,
    )[:8]

    streamers: List[Streamer] = []
    for pos in ("QB", "TE", "D/ST", "K"):
        if pos not in slots:
            continue
        mine = [p for p in roster if p.position == pos]
        my_best = max((p.week_value() for p in mine), default=0.0)
        fas = [fa for fa in league.free_agents if fa.position == pos and not fa.on_bye
               and fa.injury_status not in UNAVAILABLE]
        if not fas:
            continue
        top_fa = max(fas, key=lambda p: p.week_value())
        gain = round(top_fa.week_value() - my_best, 2)
        if gain > 0.5:
            streamers.append(Streamer(pos, top_fa, top_fa.week_value(), gain))

    return WaiverReport(pickups[:top], breakouts, streamers)
