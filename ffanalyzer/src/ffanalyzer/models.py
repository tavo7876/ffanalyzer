"""Plain data classes the analysis code works on.

Keeping these independent of espn_api means every analysis module can be
tested (and demoed) without network access or ESPN credentials.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from statistics import mean
from typing import Dict, List, Optional

# How much of a player's expected output survives a given injury tag.
INJURY_MULTIPLIER = {
    "ACTIVE": 1.0,
    "NORMAL": 1.0,
    "": 1.0,
    None: 1.0,
    "QUESTIONABLE": 0.85,
    "DOUBTFUL": 0.25,
    "OUT": 0.0,
    "INJURY_RESERVE": 0.0,
    "SUSPENSION": 0.0,
}

FLEX_ELIGIBLE = {
    "RB/WR/TE": {"RB", "WR", "TE"},
    "RB/WR": {"RB", "WR"},
    "WR/TE": {"WR", "TE"},
    "OP": {"QB", "RB", "WR", "TE"},
}
BENCH_SLOTS = {"BE", "IR"}


def slot_accepts(slot: str, position: str) -> bool:
    """True if a player at `position` can be started in lineup `slot`."""
    if slot in FLEX_ELIGIBLE:
        return position in FLEX_ELIGIBLE[slot]
    return slot == position


@dataclass
class Player:
    player_id: int
    name: str
    position: str
    pro_team: str = ""
    fantasy_team_id: Optional[int] = None
    injury_status: Optional[str] = "ACTIVE"
    pct_owned: float = 0.0
    pct_started: float = 0.0
    # Actual fantasy points by NFL week (only weeks already played).
    weekly_points: Dict[int, float] = field(default_factory=dict)
    # ESPN projection for the week being analysed.
    proj_week: float = 0.0
    # ESPN's rest-of-season projected points per game.
    proj_ros_avg: float = 0.0
    on_bye: bool = False
    opponent: str = ""
    # ESPN's rank of the opponent's defense vs. this position (1 = toughest, 32 = easiest).
    opp_rank: int = 0
    lineup_slot: str = ""  # current slot on the fantasy roster (BE, IR, WR, ...)

    # ---- derived stats -------------------------------------------------
    @property
    def games(self) -> List[float]:
        """Weekly scores for weeks the player actually scored/played."""
        return [pts for _, pts in sorted(self.weekly_points.items()) if pts != 0]

    @property
    def season_avg(self) -> float:
        g = self.games
        return round(mean(g), 2) if g else 0.0

    def recent_avg(self, n: int = 3) -> float:
        g = self.games[-n:]
        return round(mean(g), 2) if g else 0.0

    @property
    def trend(self) -> float:
        """Last-2-game average minus the average of every game before that (positive = heating up)."""
        g = self.games
        if len(g) < 3:
            return 0.0
        return round(mean(g[-2:]) - mean(g[:-2]), 2)

    @property
    def health(self) -> float:
        return INJURY_MULTIPLIER.get(self.injury_status, 1.0)

    @property
    def matchup_factor(self) -> float:
        """Small bump/penalty from opponent strength (+/-8% at the extremes)."""
        if not self.opp_rank:
            return 1.0
        return 1.0 + (self.opp_rank - 16.5) / 15.5 * 0.08

    # ---- value estimates ----------------------------------------------
    def week_value(self) -> float:
        """Expected points *this week*, used for start/sit."""
        if self.on_bye:
            return 0.0
        recent, season = self.recent_avg(), self.season_avg
        if self.proj_week > 0:
            base = 0.6 * self.proj_week + 0.25 * (recent or self.proj_week) + 0.15 * (season or self.proj_week)
        else:
            base = 0.6 * recent + 0.4 * season
        return round(base * self.health * self.matchup_factor, 2)

    def ros_value(self) -> float:
        """Expected points per game for the rest of the season, used for trades/waivers."""
        recent, season, proj = self.recent_avg(), self.season_avg, self.proj_ros_avg
        parts = [(proj, 0.45), (recent, 0.30), (season, 0.25)]
        parts = [(v, w) for v, w in parts if v > 0]
        if not parts:
            return 0.0
        total_w = sum(w for _, w in parts)
        base = sum(v * w for v, w in parts) / total_w
        # Long-term injuries matter; a Questionable tag this week barely does.
        long_term = {"OUT": 0.6, "INJURY_RESERVE": 0.25, "SUSPENSION": 0.5}
        return round(base * long_term.get(self.injury_status, 1.0), 2)

    def __str__(self) -> str:
        return f"{self.name} ({self.position}, {self.pro_team})"


@dataclass
class Team:
    team_id: int
    name: str
    abbrev: str = ""
    owner: str = ""
    roster: List[Player] = field(default_factory=list)
    scores: List[float] = field(default_factory=list)   # points scored by week (index 0 = week 1)
    opponents: List[int] = field(default_factory=list)  # opponent team_id by week
    outcomes: List[str] = field(default_factory=list)   # 'W' / 'L' / 'T' / 'U' (undecided)
    wins: int = 0
    losses: int = 0
    ties: int = 0
    points_for: float = 0.0
    points_against: float = 0.0
    playoff_pct: float = 0.0

    def __str__(self) -> str:
        return self.name


@dataclass
class LeagueData:
    league_id: int
    year: int
    week: int                    # the NFL week being analysed (upcoming / in progress)
    slot_counts: Dict[str, int]  # e.g. {'QB': 1, 'RB': 2, ..., 'BE': 7}
    teams: List[Team]
    free_agents: List[Player]
    my_team_id: Optional[int] = None
    name: str = ""
    scoring: str = "PPR"

    def team(self, team_id: int) -> Team:
        for t in self.teams:
            if t.team_id == team_id:
                return t
        raise KeyError(f"No team with id {team_id}")

    @property
    def my_team(self) -> Team:
        if self.my_team_id is None:
            raise ValueError("my_team_id is not set; run `ffa teams` and set team_id in your config.")
        return self.team(self.my_team_id)

    @property
    def completed_weeks(self) -> int:
        return max(0, self.week - 1)

    @property
    def starter_slots(self) -> Dict[str, int]:
        return {s: n for s, n in self.slot_counts.items() if s not in BENCH_SLOTS and n > 0}

    def find_team(self, query: str) -> Team:
        """Match a team by id, abbreviation, owner or (partial) name."""
        q = str(query).strip().lower()
        for t in self.teams:
            if q == str(t.team_id) or q == t.abbrev.lower():
                return t
        hits = [t for t in self.teams if q in t.name.lower() or q in t.owner.lower()]
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise KeyError(f"No team matches '{query}'")
        raise KeyError(f"'{query}' matches several teams: {', '.join(t.name for t in hits)}")

    def find_player(self, query: str, pool: Optional[List[Player]] = None) -> Player:
        pool = pool if pool is not None else [p for t in self.teams for p in t.roster] + self.free_agents
        q = query.strip().lower()
        exact = [p for p in pool if p.name.lower() == q]
        if exact:
            return exact[0]
        hits = [p for p in pool if q in p.name.lower()]
        if len(hits) == 1:
            return hits[0]
        if not hits:
            raise KeyError(f"No player matches '{query}'")
        raise KeyError(f"'{query}' matches several players: {', '.join(p.name for p in hits[:8])}")
