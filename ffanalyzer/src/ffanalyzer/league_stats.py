"""League-wide stats: power rankings, all-play records, luck, and schedule strength."""
from __future__ import annotations

from dataclasses import dataclass
from statistics import mean, pstdev
from typing import Dict, List

from .models import LeagueData, Team
from .trades import team_strength


@dataclass
class TeamStats:
    team: Team
    record: str
    points_for: float
    points_against: float
    avg_score: float
    recent_avg: float           # last 3 weeks
    consistency: float          # std dev of weekly scores (lower = steadier)
    all_play_wins: int
    all_play_losses: int
    expected_wins: float        # wins you'd "deserve" from scoring vs. the whole league each week
    luck: float                 # actual wins - expected wins
    roster_strength: float      # projected ROS starting-lineup ppg
    power_score: float = 0.0
    power_rank: int = 0
    remaining_sos: float = 0.0  # avg roster strength of remaining opponents

    @property
    def all_play_pct(self) -> float:
        g = self.all_play_wins + self.all_play_losses
        return self.all_play_wins / g if g else 0.0


def _completed(team: Team, weeks: int) -> List[float]:
    return [s for s in team.scores[:weeks]]


def league_stats(league: LeagueData) -> List[TeamStats]:
    weeks = league.completed_weeks
    n = len(league.teams)
    by_id = {t.team_id: t for t in league.teams}

    weekly: Dict[int, Dict[int, float]] = {}
    for w in range(weeks):
        weekly[w] = {t.team_id: t.scores[w] for t in league.teams if w < len(t.scores)}

    strength = {t.team_id: team_strength(t.roster, league) for t in league.teams}
    out: List[TeamStats] = []
    for t in league.teams:
        ap_w = ap_l = 0
        exp_wins = 0.0
        for w, scores in weekly.items():
            mine = scores.get(t.team_id)
            if mine is None or (mine == 0 and all(v == 0 for v in scores.values())):
                continue
            beats = sum(1 for tid, s in scores.items() if tid != t.team_id and mine > s)
            ties = sum(0.5 for tid, s in scores.items() if tid != t.team_id and mine == s)
            ap_w += beats
            ap_l += (n - 1) - beats - int(ties * 2)
            exp_wins += (beats + ties) / (n - 1)
        s = [x for x in _completed(t, weeks) if x]
        remaining = [by_id[o] for o in t.opponents[weeks:] if o in by_id]
        out.append(TeamStats(
            team=t,
            record=f"{t.wins}-{t.losses}" + (f"-{t.ties}" if t.ties else ""),
            points_for=round(t.points_for, 1),
            points_against=round(t.points_against, 1),
            avg_score=round(mean(s), 1) if s else 0.0,
            recent_avg=round(mean(s[-3:]), 1) if s else 0.0,
            consistency=round(pstdev(s), 1) if len(s) > 1 else 0.0,
            all_play_wins=ap_w,
            all_play_losses=ap_l,
            expected_wins=round(exp_wins, 2),
            luck=round(t.wins + 0.5 * t.ties - exp_wins, 2),
            roster_strength=strength[t.team_id],
            remaining_sos=round(mean(strength[o.team_id] for o in remaining), 1) if remaining else 0.0,
        ))

    # Power score: 40% season scoring, 25% recent form, 35% current roster, all as z-ish ratios.
    def norm(vals):
        m = mean(vals) or 1
        return [v / m for v in vals]
    avg_n = norm([x.avg_score or x.roster_strength for x in out])
    rec_n = norm([x.recent_avg or x.roster_strength for x in out])
    str_n = norm([x.roster_strength for x in out])
    w_season = 0.40 if weeks else 0.0
    w_recent = 0.25 if weeks else 0.0
    w_roster = 1 - w_season - w_recent
    for x, a, r, s in zip(out, avg_n, rec_n, str_n):
        x.power_score = round(100 * (w_season * a + w_recent * r + w_roster * s), 1)
    for i, x in enumerate(sorted(out, key=lambda x: x.power_score, reverse=True), 1):
        x.power_rank = i
    return sorted(out, key=lambda x: x.power_rank)


def weekly_awards(league: LeagueData) -> List[str]:
    """Fun weekly superlatives for the most recent completed week."""
    w = league.completed_weeks - 1
    if w < 0:
        return []
    by_id = {t.team_id: t for t in league.teams}
    scores = [(t, t.scores[w]) for t in league.teams if w < len(t.scores)]
    if not scores:
        return []
    hi = max(scores, key=lambda x: x[1])
    lo = min(scores, key=lambda x: x[1])
    lines = [f"Week {w + 1} high score: {hi[0].name} ({hi[1]:.1f})",
             f"Week {w + 1} low score: {lo[0].name} ({lo[1]:.1f})"]
    margins = []
    for t, s in scores:
        opp = by_id.get(t.opponents[w]) if w < len(t.opponents) else None
        if opp and s > opp.scores[w]:
            margins.append((s - opp.scores[w], t, opp))
    if margins:
        close = min(margins, key=lambda x: x[0])
        blow = max(margins, key=lambda x: x[0])
        lines.append(f"Closest game: {close[1].name} beat {close[2].name} by {close[0]:.1f}")
        lines.append(f"Biggest blowout: {blow[1].name} beat {blow[2].name} by {blow[0]:.1f}")
    unlucky = [(s, t) for t, s in scores
               if w < len(t.opponents) and by_id.get(t.opponents[w]) and s < by_id[t.opponents[w]].scores[w]]
    if unlucky:
        s, t = max(unlucky, key=lambda x: x[0])
        lines.append(f"Tough luck: {t.name} lost with {s:.1f} points")
    return lines
