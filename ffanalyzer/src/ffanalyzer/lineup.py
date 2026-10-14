"""Start/sit: build the highest-expected-points lineup from a roster."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from .models import FLEX_ELIGIBLE, LeagueData, Player, slot_accepts

ValueFn = Callable[[Player], float]


@dataclass
class LineupResult:
    starters: List[Tuple[str, Optional[Player], float]]  # (slot, player or None, value)
    bench: List[Tuple[Player, float]]
    total: float
    changes: List[str] = field(default_factory=list)   # human-readable swaps vs current lineup
    warnings: List[str] = field(default_factory=list)


def _slot_order(slot_counts: Dict[str, int]) -> List[str]:
    """Dedicated slots first, then flex slots from narrowest to broadest.

    With single-position players and nested flex slots (RB/WR/TE inside OP),
    this greedy fill is optimal.
    """
    dedicated = [s for s in slot_counts if s not in FLEX_ELIGIBLE]
    flex = sorted((s for s in slot_counts if s in FLEX_ELIGIBLE), key=lambda s: len(FLEX_ELIGIBLE[s]))
    order = []
    for s in dedicated + flex:
        order += [s] * slot_counts[s]
    return order


def optimal_lineup(roster: List[Player], starter_slots: Dict[str, int], value: ValueFn) -> LineupResult:
    pool = sorted(roster, key=value, reverse=True)
    used = set()
    starters: List[Tuple[str, Optional[Player], float]] = []
    for slot in _slot_order(starter_slots):
        pick = next((p for p in pool if p.player_id not in used and slot_accepts(slot, p.position)), None)
        if pick is not None:
            used.add(pick.player_id)
        starters.append((slot, pick, value(pick) if pick else 0.0))
    bench = [(p, value(p)) for p in pool if p.player_id not in used]
    total = round(sum(v for _, _, v in starters), 2)
    return LineupResult(starters=starters, bench=bench, total=total)


def lineup_value(roster: List[Player], starter_slots: Dict[str, int], value: ValueFn) -> float:
    return optimal_lineup(roster, starter_slots, value).total


def start_sit(league: LeagueData, team_id: Optional[int] = None) -> LineupResult:
    """Recommend this week's lineup and list the moves vs. the lineup currently set."""
    team = league.team(team_id) if team_id is not None else league.my_team
    active = [p for p in team.roster if p.lineup_slot != "IR"]
    res = optimal_lineup(active, league.starter_slots, lambda p: p.week_value())

    recommended = {p.player_id for _, p, _ in res.starters if p}
    current = {p.player_id for p in team.roster if p.lineup_slot and p.lineup_slot not in ("BE", "IR")}
    by_id = {p.player_id: p for p in team.roster}
    if current:
        to_bench = sorted(current - recommended, key=lambda i: by_id[i].week_value())
        to_start = sorted(recommended - current, key=lambda i: -by_id[i].week_value())
        remaining = list(to_bench)
        for start_id in to_start:
            st = by_id[start_id]
            # Pair with the benched player at the same position if there is one.
            match = next((i for i in remaining if by_id[i].position == st.position), None)
            if match is None and remaining:
                match = remaining[0]
            if match is None:
                res.changes.append(f"Start {st.name} ({st.week_value():.1f}) in an empty slot")
                continue
            remaining.remove(match)
            s = by_id[match]
            res.changes.append(
                f"Start {st.name} ({st.week_value():.1f}) over {s.name} ({s.week_value():.1f})"
            )
        for extra in remaining:
            res.changes.append(f"Bench {by_id[extra].name}")

    for slot, p, _ in res.starters:
        if p is None:
            res.warnings.append(f"No eligible player for {slot} — check the waiver wire.")
        elif p.on_bye:
            res.warnings.append(f"{p.name} is on bye but is your best {slot} option.")
        elif p.health < 1:
            res.warnings.append(f"{p.name} is {p.injury_status} — check news before kickoff.")
    for p in team.roster:
        if p.lineup_slot not in ("BE", "IR", "") and p.player_id in current and (p.on_bye or p.health == 0):
            res.warnings.append(f"{p.name} is currently in your lineup but is {'on bye' if p.on_bye else p.injury_status}.")
    res.warnings = list(dict.fromkeys(res.warnings))
    return res
