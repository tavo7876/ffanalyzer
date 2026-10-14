"""Checks the ESPN adapter against stand-ins shaped like espn_api objects (no network)."""
from types import SimpleNamespace as NS

from ffanalyzer.config import Config
from ffanalyzer.espn_source import from_espn_league


def roster_player(pid, name, pos, slot):
    return NS(playerId=pid, name=name, position=pos, proTeam="DEN", lineupSlot=slot, injuryStatus="ACTIVE")


def history(pid, weeks, proj_avg):
    stats = {0: {"points": sum(weeks.values()), "projected_avg_points": proj_avg}}
    stats.update({w: {"points": p} for w, p in weeks.items()})
    stats[5] = {"points": 3.0, "projected_points": 14.0}  # in-progress week: must be ignored as history
    return NS(playerId=pid, stats=stats, injuryStatus="QUESTIONABLE", percent_owned=88.0,
              percent_started=70.0, projected_avg_points=proj_avg)


class FakeLeague:
    current_week = 5
    settings = NS(position_slot_counts={"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1,
                                        "D/ST": 1, "K": 1, "BE": 6, "IR": 1, "OP": 0}, name="Fake")

    def __init__(self):
        a = NS(team_id=1, team_name="Tate's Team", team_abbrev="TATE",
               owners=[{"firstName": "Tate", "lastName": "V"}],
               roster=[roster_player(10, "Runner One", "RB", "RB"), roster_player(11, "Catcher Two", "WR", "BE")],
               scores=[120.0, 110.0, 130.0, 100.0, 0, 0], outcomes=["W", "L", "W", "L", "U", "U"],
               wins=2, losses=2, ties=0, points_for=460.0, points_against=450.0, playoff_pct=0.5)
        b = NS(team_id=2, team_name="Rival", team_abbrev="RIV", owners=[], roster=[],
               scores=[100.0, 120.0, 110.0, 105.0, 0, 0], outcomes=["L", "W", "L", "W", "U", "U"],
               wins=2, losses=2, ties=0, points_for=435.0, points_against=460.0)
        a.schedule, b.schedule = [b] * 6, [a] * 6
        self.teams = [a, b]

    def box_scores(self, week):
        bp = NS(playerId=10, projected_points=16.5, on_bye_week=False, pro_opponent="KC",
                pro_pos_rank=27, slot_position="RB")
        return [NS(home_lineup=[bp], away_lineup=[])]

    def free_agents(self, week, size):
        return [NS(playerId=20, name="Waiver Guy", position="WR", proTeam="LV", injuryStatus="ACTIVE",
                   projected_points=9.0, on_bye_week=True, pro_opponent="", pro_pos_rank=0,
                   slot_position="FA", percent_owned=12.0)]

    def player_info(self, playerId):
        h = {10: history(10, {1: 20.0, 2: 0.0, 3: 18.0, 4: 22.0}, 17.0),
             11: history(11, {1: 8.0, 2: 9.0}, 9.5),
             20: history(20, {3: 12.0, 4: 16.0}, 11.0)}
        return [h[i] for i in playerId if i in h]


def test_adapter_maps_fields():
    lg = from_espn_league(FakeLeague(), Config(league_id=123, year=2026, team_id=1))
    assert lg.week == 5 and lg.slot_counts.get("OP") is None and lg.slot_counts["RB/WR/TE"] == 1
    me = lg.my_team
    assert me.owner == "Tate V" and me.opponents[:2] == [2, 2]
    rb = lg.find_player("Runner One")
    assert rb.weekly_points == {1: 20.0, 2: 0.0, 3: 18.0, 4: 22.0}  # week 5 excluded
    assert rb.games == [20.0, 18.0, 22.0]                            # zero week treated as DNP
    assert rb.proj_week == 16.5 and rb.opp_rank == 27 and rb.opponent == "KC"
    assert rb.injury_status == "QUESTIONABLE" and rb.proj_ros_avg == 17.0
    wr = lg.find_player("Catcher Two")
    assert wr.lineup_slot == "BE" and wr.proj_week == 14.0  # falls back to history projection
    fa = lg.free_agents[0]
    assert fa.on_bye and fa.fantasy_team_id is None and fa.pct_owned == 88.0
