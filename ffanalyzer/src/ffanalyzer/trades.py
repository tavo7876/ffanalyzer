"""Trade analysis: evaluate offers and search for win-win deals.

A trade is judged by what it does to each team's *rest-of-season starting
lineup* (plus a little credit for bench depth), not by adding up player
values. Two good players for one great player often loses you points because
only one of them can start.
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations
from typing import Dict, List, Optional, Sequence

from .lineup import optimal_lineup
from .models import LeagueData, Player, Team

DEPTH_WEIGHT = 0.15
DEPTH_SPOTS = 3


def team_strength(roster: Sequence[Player], league: LeagueData) -> float:
    res = optimal_lineup([p for p in roster if p.lineup_slot != "IR" or p.ros_value() > 0],
                         league.starter_slots, lambda p: p.ros_value())
    depth = sorted((v for _, v in res.bench), reverse=True)[:DEPTH_SPOTS]
    return round(res.total + DEPTH_WEIGHT * sum(depth), 2)


def replacement_levels(league: LeagueData) -> Dict[str, float]:
    """ROS ppg of the first player at each position who wouldn't start in this league."""
    n = len(league.teams)
    slots = league.starter_slots
    everyone = [p for t in league.teams for p in t.roster] + league.free_agents
    levels = {}
    for pos in {p.position for p in everyone}:
        starters = slots.get(pos, 0) * n
        flex_share = sum(c for s, c in slots.items() if "/" in s and pos in s.split("/") and s != "D/ST") * n
        if pos in ("RB", "WR"):
            starters += flex_share * 0.45
        elif pos == "TE":
            starters += flex_share * 0.1
        if "OP" in slots and pos == "QB":
            starters += slots["OP"] * n * 0.8
        vals = sorted((p.ros_value() for p in everyone if p.position == pos), reverse=True)
        idx = min(int(round(starters)), len(vals) - 1) if vals else 0
        levels[pos] = vals[idx] if vals else 0.0
    return levels


def vor(player: Player, levels: Dict[str, float]) -> float:
    return round(player.ros_value() - levels.get(player.position, 0.0), 2)


@dataclass
class TradeEval:
    team_a: Team
    team_b: Team
    a_gives: List[Player]
    b_gives: List[Player]
    a_before: float
    a_after: float
    b_before: float
    b_after: float
    vor_a_gives: float
    vor_b_gives: float

    @property
    def a_gain(self) -> float:
        return round(self.a_after - self.a_before, 2)

    @property
    def b_gain(self) -> float:
        return round(self.b_after - self.b_before, 2)

    @property
    def roster_note(self) -> str:
        diff = len(self.b_gives) - len(self.a_gives)
        if diff > 0:
            return f"{self.team_a.name} receives {diff} extra player(s) and will need to drop someone."
        if diff < 0:
            return f"{self.team_b.name} receives {-diff} extra player(s) and will need to drop someone."
        return ""

    @property
    def verdict(self) -> str:
        a, b = self.a_gain, self.b_gain
        if a > 0.5 and b > 0.5:
            return "Win-win: both starting lineups improve."
        if a > 0.5 and b >= -0.5:
            return f"Good for {self.team_a.name}, roughly neutral for {self.team_b.name}."
        if a > 0.5:
            return f"Good for {self.team_a.name}; {self.team_b.name} would probably say no."
        if a >= -0.5 and b >= -0.5:
            return "Roughly even — decide on gut feel, schedule and injury risk."
        if a >= -0.5:
            return f"Neutral for {self.team_a.name}, good for {self.team_b.name}."
        return f"Bad for {self.team_a.name}: your lineup gets worse by {abs(a):.1f} pts/wk."


def evaluate_trade(league: LeagueData, team_a: Team, a_gives: List[Player],
                   team_b: Team, b_gives: List[Player]) -> TradeEval:
    a_ids = {p.player_id for p in a_gives}
    b_ids = {p.player_id for p in b_gives}
    for p in a_gives:
        if p.player_id not in {x.player_id for x in team_a.roster}:
            raise ValueError(f"{p.name} is not on {team_a.name}")
    for p in b_gives:
        if p.player_id not in {x.player_id for x in team_b.roster}:
            raise ValueError(f"{p.name} is not on {team_b.name}")

    a_new = [p for p in team_a.roster if p.player_id not in a_ids] + list(b_gives)
    b_new = [p for p in team_b.roster if p.player_id not in b_ids] + list(a_gives)
    levels = replacement_levels(league)
    return TradeEval(
        team_a, team_b, list(a_gives), list(b_gives),
        team_strength(team_a.roster, league), team_strength(a_new, league),
        team_strength(team_b.roster, league), team_strength(b_new, league),
        round(sum(vor(p, levels) for p in a_gives), 2),
        round(sum(vor(p, levels) for p in b_gives), 2),
    )


def find_trades(league: LeagueData, team_id: Optional[int] = None, max_results: int = 10,
                allow_2_for_1: bool = True, target_team: Optional[Team] = None,
                pool_size: int = 8) -> List[TradeEval]:
    """Search 1-for-1 and 2-for-1 trades that help you and leave the partner no worse off
    (within half a point per week), so they have a real chance of being accepted."""
    me = league.team(team_id) if team_id is not None else league.my_team
    others = [target_team] if target_team else [t for t in league.teams if t.team_id != me.team_id]
    top = lambda roster: sorted([p for p in roster if p.lineup_slot != "IR"],
                                key=lambda p: p.ros_value(), reverse=True)[:pool_size]
    my_pool = top(me.roster)
    my_base = team_strength(me.roster, league)

    results: List[TradeEval] = []
    for other in others:
        their_pool = top(other.roster)
        their_base = team_strength(other.roster, league)
        packages = [((a,), (b,)) for a in my_pool for b in their_pool]
        if allow_2_for_1:
            packages += [(pair, (b,)) for pair in combinations(my_pool, 2) for b in their_pool]
            packages += [((a,), pair) for a in my_pool for pair in combinations(their_pool, 2)]
        for give, get in packages:
            if {p.position for p in give} == {p.position for p in get} and len(give) == len(get) == 1 \
                    and abs(give[0].ros_value() - get[0].ros_value()) < 0.5:
                continue  # same-position swap of equal value — pointless
            give_ids = {p.player_id for p in give}
            get_ids = {p.player_id for p in get}
            my_new = [p for p in me.roster if p.player_id not in give_ids] + list(get)
            their_new = [p for p in other.roster if p.player_id not in get_ids] + list(give)
            my_gain = team_strength(my_new, league) - my_base
            their_gain = team_strength(their_new, league) - their_base
            if my_gain > 0.5 and their_gain >= -0.5:
                results.append(evaluate_trade(league, me, list(give), other, list(get)))

    # Prefer trades that help you a lot while still being attractive to the other side.
    results.sort(key=lambda e: e.a_gain + 0.5 * min(e.b_gain, e.a_gain), reverse=True)
    # Drop 2-player packages whose extra player barely matters (the 1-for-1 is the real deal).
    ids = lambda ps: frozenset(p.player_id for p in ps)
    singles = {(ids(e.a_gives), ids(e.b_gives)): e.a_gain for e in results
               if len(e.a_gives) == 1 and len(e.b_gives) == 1}
    deduped = []
    for e in results:
        if len(e.a_gives) + len(e.b_gives) > 2:
            subsets = [(ids([a]), ids([b])) for a in e.a_gives for b in e.b_gives]
            if any(k in singles and e.a_gain - singles[k] < 0.5 for k in subsets):
                continue
        deduped.append(e)
    # Keep the list varied: at most 3 ideas per trade partner.
    per_team: Dict[int, int] = {}
    varied = []
    for e in deduped:
        n = per_team.get(e.team_b.team_id, 0)
        if n < 3:
            per_team[e.team_b.team_id] = n + 1
            varied.append(e)
    return varied[:max_results]
