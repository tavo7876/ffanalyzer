from ffanalyzer.demo import demo_league
from ffanalyzer.league_stats import league_stats
from ffanalyzer.lineup import optimal_lineup, start_sit
from ffanalyzer.models import LeagueData, Player, Team, slot_accepts
from ffanalyzer.trades import evaluate_trade, find_trades
from ffanalyzer.waivers import analyze_waivers

SLOTS = {"QB": 1, "RB": 2, "WR": 2, "TE": 1, "RB/WR/TE": 1, "D/ST": 1, "K": 1}


def P(pid, pos, pts, **kw):
    return Player(player_id=pid, name=f"{pos}{pid}", position=pos,
                  weekly_points={1: pts, 2: pts, 3: pts}, proj_week=pts, proj_ros_avg=pts, **kw)


def test_slot_accepts():
    assert slot_accepts("RB/WR/TE", "TE")
    assert not slot_accepts("RB/WR/TE", "QB")
    assert slot_accepts("OP", "QB")
    assert slot_accepts("D/ST", "D/ST")
    assert not slot_accepts("WR", "RB")


def test_optimal_lineup_uses_flex_for_best_leftover():
    roster = [P(1, "QB", 20), P(2, "RB", 15), P(3, "RB", 12), P(4, "RB", 11), P(5, "WR", 14),
              P(6, "WR", 10), P(7, "WR", 9), P(8, "TE", 8), P(9, "D/ST", 7), P(10, "K", 8)]
    res = optimal_lineup(roster, SLOTS, lambda p: p.week_value())
    flex = [p for s, p, _ in res.starters if s == "RB/WR/TE"][0]
    assert flex.player_id == 4  # RB 11 beats WR 9 for the flex
    assert {p.player_id for p, _ in res.bench} == {7}


def test_injured_and_bye_players_sit():
    roster = [P(1, "QB", 20), P(2, "QB", 15), P(3, "RB", 15, injury_status="OUT"), P(4, "RB", 5),
              P(5, "RB", 4), P(6, "WR", 14, on_bye=True), P(7, "WR", 6), P(8, "WR", 5)]
    res = optimal_lineup(roster, {"QB": 1, "RB": 2, "WR": 1}, lambda p: p.week_value())
    starters = {p.player_id for _, p, _ in res.starters}
    assert 3 not in starters and 6 not in starters


def test_trend():
    p = Player(1, "x", "WR", weekly_points={1: 5, 2: 5, 3: 15, 4: 15})
    assert p.trend == 10
    assert Player(2, "y", "WR", weekly_points={1: 5, 2: 5}).trend == 0


def _two_team_league():
    # Team 1: RB-rich, WR-poor. Team 2: the reverse. A RB-for-WR swap helps both.
    t1 = Team(1, "Alpha", roster=[P(1, "QB", 20), P(2, "RB", 18), P(3, "RB", 17), P(4, "RB", 16), P(10, "RB", 15),
                                  P(5, "WR", 6), P(6, "WR", 5), P(7, "TE", 8), P(8, "D/ST", 7), P(9, "K", 8)])
    t2 = Team(2, "Beta", roster=[P(11, "QB", 20), P(12, "RB", 6), P(13, "RB", 5), P(14, "WR", 18),
                                 P(15, "WR", 17), P(16, "WR", 16), P(20, "WR", 15), P(17, "TE", 8), P(18, "D/ST", 7), P(19, "K", 8)])
    for t in (t1, t2):
        for p in t.roster:
            p.fantasy_team_id = t.team_id
    return LeagueData(1, 2026, 4, dict(SLOTS, BE=5), [t1, t2], free_agents=[P(99, "WR", 12)], my_team_id=1)


def test_trade_eval_detects_win_win():
    lg = _two_team_league()
    a, b = lg.teams
    ev = evaluate_trade(lg, a, [lg.find_player("RB4")], b, [lg.find_player("WR16")])  # RB16 for WR16
    assert ev.a_gain > 0 and ev.b_gain > 0
    assert "Win-win" in ev.verdict


def test_trade_finder_finds_positional_swap():
    lg = _two_team_league()
    found = find_trades(lg)
    assert found and all(e.a_gain > 0.5 for e in found)


def test_waivers_recommends_real_upgrade():
    lg = _two_team_league()
    rep = analyze_waivers(lg)
    assert rep.pickups[0].player.player_id == 99
    assert rep.pickups[0].lineup_gain > 0
    assert rep.pickups[0].drop.position not in ("QB", "TE", "D/ST", "K")


def test_demo_end_to_end():
    lg = demo_league()
    res = start_sit(lg)
    assert len(res.starters) == sum(lg.starter_slots.values())
    stats = league_stats(lg)
    assert sorted(s.power_rank for s in stats) == list(range(1, 11))
    # all-play records are internally consistent: 9 opponents x 4 weeks
    assert all(s.all_play_wins + s.all_play_losses == 36 for s in stats)
    assert abs(sum(s.luck for s in stats)) < 1e-6 + 0.05
    analyze_waivers(lg)
    find_trades(lg, max_results=3)
