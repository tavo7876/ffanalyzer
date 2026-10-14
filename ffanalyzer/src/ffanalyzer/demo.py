"""A fictional 10-team Full PPR league so you can try every command without ESPN access."""
from __future__ import annotations

import random

from .models import LeagueData, Player, Team

FIRST = ["Marcus", "Dante", "Jalen", "Tyler", "Cole", "Andre", "Brandon", "Isaiah", "Kyle", "Devin",
         "Trent", "Luis", "Nate", "Omar", "Reggie", "Sam", "Victor", "Wes", "Zach", "Eli", "Grant",
         "Hayden", "Jordan", "Malik", "Quinn", "Rashad", "Troy", "Xavier", "Caleb", "Derek"]
LAST = ["Hale", "Brooks", "Carver", "Dunn", "Ellison", "Foster", "Graves", "Hollis", "Irving", "Jett",
        "Keller", "Lowry", "Mercer", "Nash", "Oakley", "Pryor", "Quade", "Rhodes", "Sutton", "Tate",
        "Upton", "Vance", "Whitaker", "Yates", "Zeller", "Barlow", "Cobb", "Drake", "Easton", "Frye"]
PRO = ["ARI", "ATL", "BAL", "BUF", "CAR", "CHI", "CIN", "CLE", "DAL", "DEN", "DET", "GB", "HOU", "IND",
       "JAX", "KC", "LV", "LAC", "LAR", "MIA", "MIN", "NE", "NO", "NYG", "NYJ", "PHI", "PIT", "SF",
       "SEA", "TB", "TEN", "WSH"]
TEAM_NAMES = ["Boulder Blizzard", "Flatirons Falcons", "Pearl Street Punters", "Chautauqua Chargers",
              "Mesa Mavericks", "Arapahoe Avalanche", "Buffalo Stampede", "Longs Peak Legends",
              "Front Range Fury", "Eldora Express"]

# (position, count in player pool, top-tier ppg, bottom-tier ppg)
POOL = [("QB", 28, 24, 11), ("RB", 70, 21, 4), ("WR", 85, 21, 4), ("TE", 30, 15, 3),
        ("D/ST", 26, 10, 3), ("K", 26, 10, 5)]
SLOTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1, "D/ST": 1, "K": 1, "BE": 7, "IR": 1}
# Different managers build differently, which is what creates trade opportunities.
ROSTER_BUILDS = [
    {"QB": 2, "RB": 5, "WR": 5, "TE": 2, "D/ST": 1, "K": 1},   # balanced
    {"QB": 1, "RB": 7, "WR": 4, "TE": 2, "D/ST": 1, "K": 1},   # RB-heavy
    {"QB": 2, "RB": 3, "WR": 7, "TE": 2, "D/ST": 1, "K": 1},   # WR-heavy
    {"QB": 1, "RB": 5, "WR": 5, "TE": 3, "D/ST": 1, "K": 1},   # TE hoarder
]


def demo_league(week: int = 5, seed: int = 7, my_team_id: int = 1) -> LeagueData:
    rng = random.Random(seed)
    names = set()
    pid = 1000
    by_pos = {}
    for pos, n, hi, lo in POOL:
        players = []
        for i in range(n):
            true_ppg = hi - (hi - lo) * (i / (n - 1)) ** 0.8 + rng.gauss(0, 1.2)
            if pos in ("D/ST",):
                name = f"{PRO[i % 32]} D/ST"
            else:
                while True:
                    name = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
                    if name not in names:
                        names.add(name)
                        break
            pro = PRO[i % 32] if pos == "D/ST" else rng.choice(PRO)
            # Some players are breaking out, some fading.
            drift = rng.choice([0, 0, 0, 0, 1, -1]) * rng.uniform(2, 5)
            weekly = {}
            for w in range(1, week):
                mu = max(0.5, true_ppg + drift * (w - week / 2) / week * 2)
                weekly[w] = round(max(0.0, rng.gauss(mu, mu * 0.35)), 1)
            injury = "ACTIVE" if pos in ("D/ST", "K") else \
                rng.choices(["ACTIVE", "QUESTIONABLE", "DOUBTFUL", "OUT"], [88, 7, 2, 3])[0]
            opp_rank = rng.randint(1, 32)
            p = Player(
                player_id=pid, name=name, position=pos, pro_team=pro, injury_status=injury,
                weekly_points=weekly,
                proj_week=round(max(0, true_ppg + drift * 0.6 + rng.gauss(0, 1)), 1),
                proj_ros_avg=round(max(0, true_ppg + drift * 0.4), 1),
                on_bye=rng.random() < 0.08,
                opponent=rng.choice(PRO), opp_rank=opp_rank,
                pct_owned=round(max(0.1, min(99.9, 100 - i * (100 / n) + rng.gauss(0, 8))), 1),
            )
            pid += 1
            players.append(p)
        players.sort(key=lambda p: p.proj_ros_avg, reverse=True)
        by_pos[pos] = players

    teams = [Team(team_id=i + 1, name=n, abbrev="".join(w[0] for w in n.split())[:4].upper(),
                  owner="You" if i + 1 == my_team_id else f"Manager {i + 1}")
             for i, n in enumerate(TEAM_NAMES)]
    # Snake draft: each round, every team takes the best player at the position it
    # still needs most (relative to its build), with some randomness.
    builds = {t.team_id: dict(rng.choice(ROSTER_BUILDS)) for t in teams}
    for rnd in range(16):
        order = teams if rnd % 2 == 0 else list(reversed(teams))
        for t in order:
            need = builds[t.team_id]
            open_pos = [pos for pos, n in need.items() if n > 0 and by_pos[pos]]
            if not open_pos:
                continue
            # K and D/ST go late, like real drafts.
            if rnd < 12:
                open_pos = [p for p in open_pos if p not in ("K", "D/ST")] or open_pos
            pos = max(open_pos, key=lambda p: by_pos[p][0].proj_ros_avg * rng.uniform(0.8, 1.2))
            pick = by_pos[pos].pop(rng.randint(0, min(1, len(by_pos[pos]) - 1)))
            need[pos] -= 1
            pick.fantasy_team_id = t.team_id
            t.roster.append(pick)
    # A few unrostered players are breaking out — good waiver targets.
    for pos in ("RB", "WR", "WR", "TE"):
        p = by_pos[pos][rng.randint(0, min(12, len(by_pos[pos]) - 1))]
        for w in p.weekly_points:
            p.weekly_points[w] = round(p.weekly_points[w] * (0.4 + 0.45 * w), 1)
        p.proj_week = round(p.proj_week * 1.3, 1)
        p.proj_ros_avg = round(p.proj_ros_avg * 1.25, 1)

    # Set a plausible (not optimal) current lineup for each team.
    for t in teams:
        filled = {s: 0 for s in SLOTS}
        for p in sorted(t.roster, key=lambda p: p.season_avg + rng.gauss(0, 3), reverse=True):
            slot = "BE"
            if filled.get(p.position, 99) < SLOTS.get(p.position, 0):
                slot = p.position
            elif p.position in ("RB", "WR", "TE") and filled["RB/WR/TE"] < 1:
                slot = "RB/WR/TE"
            filled[slot] = filled.get(slot, 0) + 1
            p.lineup_slot = slot

    # Schedule: round-robin, scores from each team's actual starters.
    ids = [t.team_id for t in teams]
    by_id = {t.team_id: t for t in teams}
    for w in range(1, 15):
        rot = ids[:1] + ids[1:][-(w - 1) % 9:] + ids[1:][:-(w - 1) % 9] if w > 1 else ids
        for a, b in zip(rot[:5], reversed(rot[5:])):
            by_id[a].opponents.append(b)
            by_id[b].opponents.append(a)
    for t in teams:
        for w in range(1, week):
            starters = sorted(t.roster, key=lambda p: p.weekly_points.get(w, 0), reverse=True)[:9]
            t.scores.append(round(sum(p.weekly_points.get(w, 0) for p in starters) * rng.uniform(0.8, 0.95), 1))
        t.scores += [0.0] * (14 - len(t.scores))
    for t in teams:
        for w in range(week - 1):
            opp = by_id[t.opponents[w]]
            if t.scores[w] > opp.scores[w]:
                t.wins += 1
                t.outcomes.append("W")
            elif t.scores[w] < opp.scores[w]:
                t.losses += 1
                t.outcomes.append("L")
            else:
                t.ties += 1
                t.outcomes.append("T")
            t.points_for += t.scores[w]
            t.points_against += opp.scores[w]
        t.points_for = round(t.points_for, 1)
        t.points_against = round(t.points_against, 1)

    free_agents = [p for pos in by_pos.values() for p in pos]
    for p in free_agents:
        p.pct_owned = round(min(p.pct_owned, 45.0), 1)
    return LeagueData(league_id=0, year=2026, week=week, slot_counts=SLOTS, teams=teams,
                      free_agents=free_agents, my_team_id=my_team_id, name="Demo League (fictional)")
