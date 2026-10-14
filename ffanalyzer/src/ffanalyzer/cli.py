"""Command-line interface: `ffa <command>`. Run `ffa --help` for the list."""
from __future__ import annotations

import argparse
import pickle
import sys
import time
from pathlib import Path
from typing import List, Optional

from rich.console import Console
from rich.table import Table

from . import __version__
from .config import (Config, load_config, read_config_file, remove_league, save_league,
                     set_default)
from .league_stats import league_stats, weekly_awards
from .lineup import start_sit
from .models import LeagueData, Player
from .trades import evaluate_trade, find_trades, replacement_levels, vor
from .waivers import analyze_waivers

console = Console()
CACHE_DIR = Path.home() / ".cache" / "ffanalyzer"
CACHE_TTL = 30 * 60


# --------------------------------------------------------------------------- data loading
def get_league(args) -> LeagueData:
    if args.demo:
        from .demo import demo_league
        league = demo_league()
        if args.team:
            league.my_team_id = league.find_team(args.team).team_id
        return league
    cfg = load_config(Path(args.config) if args.config else None, league=args.league)
    if not cfg.is_complete:
        console.print("[red]No league configured.[/] Run [bold]ffa setup[/] first (or use --demo).")
        sys.exit(1)
    if args.team:
        cfg.team_id = None  # resolved after load
    cache = CACHE_DIR / f"league_{cfg.league_id}_{cfg.year}_{args.week or 'cur'}.pkl"
    league: Optional[LeagueData] = None
    if not args.refresh and cache.exists() and time.time() - cache.stat().st_mtime < CACHE_TTL:
        try:
            league = pickle.loads(cache.read_bytes())
        except Exception:
            league = None
    if league is None:
        from .espn_source import load_espn
        with console.status("Pulling your league from ESPN…"):
            try:
                league = load_espn(cfg, week=args.week)
            except Exception as e:
                console.print(f"[red]Couldn't load league {cfg.league_id}:[/] {e}")
                console.print("Private league? Make sure espn_s2 and swid are set (see README).")
                sys.exit(1)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        cache.write_bytes(pickle.dumps(league))
    league.my_team_id = cfg.team_id if cfg.team_id is not None else league.my_team_id
    if args.team:
        league.my_team_id = league.find_team(args.team).team_id
    return league


def need_my_team(league: LeagueData):
    if league.my_team_id is None:
        console.print("[yellow]Set your team first:[/] run [bold]ffa teams[/] and put the id in your config "
                      "as team_id, or pass --team \"Your Team Name\".")
        sys.exit(1)
    return league.my_team


# --------------------------------------------------------------------------- formatting helpers
def inj(p: Player) -> str:
    s = p.injury_status or ""
    if s in ("ACTIVE", "NORMAL", ""):
        return ""
    color = {"QUESTIONABLE": "yellow", "DOUBTFUL": "red", "OUT": "red", "INJURY_RESERVE": "red"}.get(s, "red")
    short = {"QUESTIONABLE": "Q", "DOUBTFUL": "D", "OUT": "O", "INJURY_RESERVE": "IR", "SUSPENSION": "SSPD"}.get(s, s)
    return f"[{color}]{short}[/]"


def trend(p: Player) -> str:
    t = p.trend
    if t >= 3:
        return f"[green]▲ {t:+.1f}[/]"
    if t <= -3:
        return f"[red]▼ {t:+.1f}[/]"
    return f"{t:+.1f}" if t else "–"


def matchup(p: Player) -> str:
    if p.on_bye:
        return "[red]BYE[/]"
    if not p.opponent:
        return ""
    r = p.opp_rank
    color = "green" if r >= 24 else "red" if r and r <= 8 else "white"
    return f"[{color}]{p.opponent} ({r})[/]" if r else p.opponent


# --------------------------------------------------------------------------- commands
def cmd_setup(args):
    """Add a league (run it once per league)."""
    cfg_path = Path(args.config) if args.config else None
    cf = read_config_file(cfg_path)
    console.print("[bold]ffanalyzer setup[/] — add an ESPN league\n")
    if cf.leagues:
        console.print("Saved leagues: " + ", ".join(
            f"{n}{' (default)' if n == cf.default else ''}" for n in cf.leagues) + "\n")

    name = args.name
    if not name:
        suggestion = "main" if not cf.leagues else ""
        name = console.input(f"Short name for this league (e.g. friends, work) [{suggestion}]: ").strip() or suggestion
    while not name:
        name = console.input("Please enter a name: ").strip()
    cur = cf.leagues.get(name, Config(year=load_config(cfg_path).year))
    if name in cf.leagues:
        console.print(f"[yellow]'{name}' already exists — press Enter to keep each current value.[/]")

    console.print("\nOpen the league on fantasy.espn.com. The league id is the number after "
                  "[cyan]leagueId=[/] in the URL.")
    league_id = console.input(f"League id [{cur.league_id or ''}]: ").strip() or str(cur.league_id or "")
    year = console.input(f"Season year [{cur.year}]: ").strip() or str(cur.year)

    s2, swid = cur.espn_s2, cur.swid
    if cf.espn_s2 or cf.swid:
        console.print("\nYou already saved ESPN cookies. They work for every league on the same ESPN "
                      "account, so press Enter to reuse them.")
        s2 = console.input("espn_s2 [reuse saved]: ").strip() or s2 or cf.espn_s2
        swid = console.input("SWID [reuse saved]: ").strip() or swid or cf.swid
    else:
        console.print("\nIf the league is [bold]private[/], ESPN needs two cookies. In Chrome on "
                      "fantasy.espn.com: DevTools → Application → Cookies → espn.com, copy "
                      "[cyan]espn_s2[/] and [cyan]SWID[/]. Leave blank for a public league.")
        s2 = console.input("espn_s2: ").strip() or s2
        swid = console.input("SWID (with the curly braces): ").strip() or swid

    cfg = Config(league_id=int(league_id), year=int(year), espn_s2=s2, swid=swid,
                 team_id=cur.team_id, name=name)
    make_default = not cf.leagues or cf.default == name
    if cf.leagues and not make_default:
        make_default = console.input(f"Make '{name}' your default league? [y/N]: ").strip().lower() == "y"
    path = save_league(cfg, name, make_default=make_default, path=cfg_path)
    console.print(f"\nSaved '{name}' to {path}. Loading the league to find your team…")

    args.demo, args.refresh, args.week, args.team, args.league = False, True, None, None, name
    league = get_league(args)
    _print_teams(league)
    tid = console.input("\nWhich team id is yours? ").strip()
    if tid:
        cfg.team_id = int(tid)
        save_league(cfg, name, path=cfg_path)
        console.print(f"[green]Done.[/] In '{name}' you're {league.team(int(tid)).name}.")
    others = "" if make_default else f" --league {name}"
    console.print(f"Try [bold]ffa lineup{others}[/], or [bold]ffa setup[/] again to add another league.")


def cmd_leagues(args):
    cfg_path = Path(args.config) if args.config else None
    if args.action == "default":
        if not args.name:
            raise ValueError("Usage: ffa leagues default NAME")
        console.print(f"[green]Default league is now '{set_default(args.name, cfg_path)}'.[/]")
        return
    if args.action == "remove":
        if not args.name:
            raise ValueError("Usage: ffa leagues remove NAME")
        remove_league(args.name, cfg_path)
        console.print(f"Removed '{args.name}'.")
        return
    cf = read_config_file(cfg_path)
    if not cf.leagues:
        console.print("No leagues saved yet. Run [bold]ffa setup[/].")
        return
    t = Table(title=f"Saved leagues ({cf.path})")
    for c in ("Name", "League id", "Year", "Your team id", "Cookies", ""):
        t.add_column(c)
    for n, c in cf.leagues.items():
        cookies = "own" if (c.espn_s2 or c.swid) else ("shared" if (cf.espn_s2 or cf.swid) else "none (public)")
        t.add_row(n, str(c.league_id), str(c.year), str(c.team_id) if c.team_id is not None else "[yellow]not set[/]",
                  cookies, "[green]default[/]" if n == cf.default else "")
    console.print(t)
    console.print("[dim]Use --league NAME with any command, or --all to run it on every league.[/]")


def _print_teams(league: LeagueData):
    t = Table(title=f"{league.name or 'League'} — teams")
    for c in ("id", "Team", "Owner", "Record", "PF"):
        t.add_column(c)
    for tm in sorted(league.teams, key=lambda x: x.team_id):
        mark = " ★" if tm.team_id == league.my_team_id else ""
        t.add_row(str(tm.team_id), tm.name + mark, tm.owner, f"{tm.wins}-{tm.losses}", f"{tm.points_for:.1f}")
    console.print(t)


def cmd_teams(args):
    _print_teams(get_league(args))


def cmd_lineup(args):
    league = get_league(args)
    team = need_my_team(league)
    res = start_sit(league)
    t = Table(title=f"Week {league.week} lineup — {team.name}  (projected {res.total:.1f})")
    for c, j in (("Slot", "left"), ("Player", "left"), ("Team", "left"), ("Opp (rank)", "left"),
                 ("Inj", "center"), ("Proj", "right"), ("L3", "right"), ("Avg", "right"), ("Exp", "right")):
        t.add_column(c, justify=j, no_wrap=(c == "Player"))
    for slot, p, v in res.starters:
        if p is None:
            t.add_row(slot, "[red]— empty —[/]", "", "", "", "", "", "", "")
            continue
        t.add_row(slot, p.name, p.pro_team, matchup(p), inj(p),
                  f"{p.proj_week:.1f}", f"{p.recent_avg():.1f}", f"{p.season_avg:.1f}", f"[bold]{v:.1f}[/]")
    t.add_section()
    for p, v in res.bench:
        t.add_row(f"[dim]BE {p.position}[/]", f"[dim]{p.name}[/]", p.pro_team, matchup(p), inj(p),
                  f"{p.proj_week:.1f}", f"{p.recent_avg():.1f}", f"{p.season_avg:.1f}", f"{v:.1f}")
    console.print(t)
    if res.changes:
        console.print("[bold]Moves to make:[/]")
        for c in res.changes:
            console.print(f"  • {c}")
    else:
        console.print("[green]Your current lineup already matches the recommendation.[/]")
    for w in res.warnings:
        console.print(f"  [yellow]⚠ {w}[/]")
    console.print("[dim]Proj = ESPN projection, L3 = last-3-game avg, Avg = season avg. "
                  "Exp = ESPN projection blended with recent form and season average, "
                  "adjusted for injury tag and matchup.[/]")


def cmd_waivers(args):
    league = get_league(args)
    team = need_my_team(league)
    rep = analyze_waivers(league, top=args.top, position=args.pos)
    t = Table(title=f"Best pickups for {team.name}")
    for c in ("#", "Add", "Pos", "Inj", "Last 3", "Season", "ROS ppg", "Trend", "% own", "Drop", "Why"):
        t.add_column(c)
    for i, pk in enumerate(rep.pickups, 1):
        p = pk.player
        t.add_row(str(i), p.name, p.position, inj(p), f"{p.recent_avg():.1f}", f"{p.season_avg:.1f}",
                  f"{p.ros_value():.1f}", trend(p), f"{p.pct_owned:.0f}%",
                  pk.drop.name if pk.drop else "", pk.reason)
    console.print(t if rep.pickups else "[green]No free agent beats what you have right now.[/]")
    if rep.streamers:
        s = Table(title=f"Week {league.week} streamers")
        for c in ("Pos", "Player", "Opp (rank)", "Expected", "vs. your best"):
            s.add_column(c)
        for st in rep.streamers:
            s.add_row(st.position, st.player.name, matchup(st.player), f"{st.week_value:.1f}", f"[green]+{st.vs_current:.1f}[/]")
        console.print(s)
    if rep.breakouts:
        b = Table(title="Breakouts to watch (heating up, still available)")
        for c in ("Player", "Pos", "Last 3", "Season", "Trend", "% own"):
            b.add_column(c)
        for p in rep.breakouts:
            b.add_row(p.name, p.position, f"{p.recent_avg():.1f}", f"{p.season_avg:.1f}", trend(p), f"{p.pct_owned:.0f}%")
        console.print(b)


def _names(s: str) -> List[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def cmd_trade(args):
    league = get_league(args)
    me = need_my_team(league)
    give = [league.find_player(n, me.roster) for n in _names(args.give)]
    get_pool = [p for t in league.teams if t.team_id != me.team_id for p in t.roster]
    get = [league.find_player(n, get_pool) for n in _names(args.get)]
    partner = league.find_team(args.with_team) if args.with_team else league.team(get[0].fantasy_team_id)
    ev = evaluate_trade(league, me, give, partner, get)
    _print_trade(ev, league)


def _print_trade(ev, league):
    levels = replacement_levels(league)
    t = Table(title=f"{ev.team_a.name}  ⇄  {ev.team_b.name}")
    for c in ("You give", "ROS ppg", "VOR", "You get", "ROS ppg", "VOR"):
        t.add_column(c)
    for i in range(max(len(ev.a_gives), len(ev.b_gives))):
        a = ev.a_gives[i] if i < len(ev.a_gives) else None
        b = ev.b_gives[i] if i < len(ev.b_gives) else None
        t.add_row(f"{a.name} ({a.position})" if a else "", f"{a.ros_value():.1f}" if a else "",
                  f"{vor(a, levels):+.1f}" if a else "",
                  f"{b.name} ({b.position})" if b else "", f"{b.ros_value():.1f}" if b else "",
                  f"{vor(b, levels):+.1f}" if b else "")
    console.print(t)
    col = lambda x: "green" if x > 0.5 else "red" if x < -0.5 else "yellow"
    console.print(f"  Your weekly lineup:  {ev.a_before:.1f} → {ev.a_after:.1f}  "
                  f"[{col(ev.a_gain)}]({ev.a_gain:+.1f})[/]")
    console.print(f"  Their weekly lineup: {ev.b_before:.1f} → {ev.b_after:.1f}  "
                  f"[{col(ev.b_gain)}]({ev.b_gain:+.1f})[/]")
    console.print(f"  [bold]{ev.verdict}[/]")
    if ev.roster_note:
        console.print(f"  [dim]{ev.roster_note}[/]")
    console.print()


def cmd_trade_finder(args):
    league = get_league(args)
    me = need_my_team(league)
    target = league.find_team(args.with_team) if args.with_team else None
    with console.status("Searching trades…"):
        found = find_trades(league, max_results=args.top, target_team=target)
    if not found:
        console.print("No trades found that help you without hurting the other team.")
        return
    t = Table(title=f"Trade ideas for {me.name} (helps you, fair to them)")
    for c in ("#", "Partner", "You give", "You get", "Your gain", "Their gain"):
        t.add_column(c)
    for i, e in enumerate(found, 1):
        t.add_row(str(i), e.team_b.name,
                  ", ".join(f"{p.name} ({p.position})" for p in e.a_gives),
                  ", ".join(f"{p.name} ({p.position})" for p in e.b_gives),
                  f"[green]{e.a_gain:+.1f}[/]", f"{e.b_gain:+.1f}")
    console.print(t)
    console.print("[dim]Gains are rest-of-season starting-lineup points per week. "
                  "Check any idea in detail with: ffa trade --give ... --get ...[/]")


def cmd_league(args):
    league = get_league(args)
    stats = league_stats(league)
    t = Table(title=f"Power rankings — through week {league.completed_weeks}")
    for c in ("Rk", "Team", "Record", "PF", "PA", "Avg", "Last 3", "All-play", "Luck", "Roster", "Rest SOS", "Power"):
        t.add_column(c, justify="right" if c not in ("Team",) else "left")
    for s in stats:
        mine = s.team.team_id == league.my_team_id
        luck_c = "green" if s.luck >= 0.75 else "red" if s.luck <= -0.75 else "white"
        t.add_row(str(s.power_rank), ("[bold]★ " if mine else "") + s.team.name + ("[/]" if mine else ""),
                  s.record, f"{s.points_for:.0f}", f"{s.points_against:.0f}", f"{s.avg_score:.1f}",
                  f"{s.recent_avg:.1f}", f"{s.all_play_wins}-{s.all_play_losses}",
                  f"[{luck_c}]{s.luck:+.1f}[/]", f"{s.roster_strength:.1f}",
                  f"{s.remaining_sos:.1f}", f"[bold]{s.power_score:.1f}[/]")
    console.print(t)
    console.print("[dim]All-play = record if you played every team every week. Luck = actual wins − "
                  "all-play expected wins. Roster = projected ROS starting-lineup ppg. Rest SOS = average "
                  "roster strength of remaining opponents (higher = harder).[/]")
    for line in weekly_awards(league):
        console.print(f"  🏈 {line}")


def cmd_player(args):
    league = get_league(args)
    p = league.find_player(args.name)
    owner = league.team(p.fantasy_team_id).name if p.fantasy_team_id else "Free agent"
    levels = replacement_levels(league)
    console.print(f"[bold]{p.name}[/] — {p.position}, {p.pro_team} · {owner} {inj(p)}")
    console.print(f"  Season avg {p.season_avg:.1f} · last 3 {p.recent_avg():.1f} · trend {trend(p)}")
    console.print(f"  Week {league.week}: ESPN proj {p.proj_week:.1f}, expected {p.week_value():.1f}, vs {matchup(p)}")
    console.print(f"  Rest of season: {p.ros_value():.1f} ppg · value over replacement {vor(p, levels):+.1f}")
    console.print("  Weekly: " + "  ".join(f"W{w}:{pts:.1f}" for w, pts in sorted(p.weekly_points.items())))


def cmd_report(args):
    """Everything at once, saved as a text file you can re-read or share."""
    rec = Console(record=True, width=140)
    global console
    old, console = console, rec
    try:
        for fn in (cmd_lineup, cmd_waivers, cmd_trade_finder, cmd_league):
            fn(args)
            console.print()
    finally:
        console = old
    tag = f"{args.league}_" if getattr(args, "league", None) else ""
    out = Path(args.out or f"ffa_{tag}week{get_league(args).week}_report.txt")
    if args.out and getattr(args, "all", False) and args.league:
        out = out.with_name(f"{out.stem}_{args.league}{out.suffix}")
    out.write_text(rec.export_text())
    html = out.with_suffix(".html")
    rec.save_html(str(html))
    console.print(f"[green]Saved[/] {out} and {html}")


# --------------------------------------------------------------------------- entry point
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--demo", action="store_true", help="use a fictional league (no ESPN needed)")
    common.add_argument("--week", type=int, help="analyse a specific NFL week (default: current)")
    common.add_argument("--team", help="analyse a different team (id or name)")
    common.add_argument("--refresh", action="store_true", help="ignore the 30-minute cache")
    common.add_argument("--config", help="path to a config .toml")
    common.add_argument("-L", "--league", help="which saved league to use (default: your default league)")
    common.add_argument("--all", action="store_true", help="run the command for every saved league")

    p = argparse.ArgumentParser(prog="ffa", description="ESPN fantasy football analyzer (Full PPR).")
    p.add_argument("--version", action="version", version=f"ffanalyzer {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    su = sub.add_parser("setup", parents=[common], help="add a league (run once per league)")
    su.add_argument("--name", help="short name for the league, e.g. friends")
    su.set_defaults(fn=cmd_setup)

    lg = sub.add_parser("leagues", parents=[common], help="list saved leagues, or change/remove one")
    lg.add_argument("action", nargs="?", choices=["list", "default", "remove"], default="list")
    lg.add_argument("name", nargs="?")
    lg.set_defaults(fn=cmd_leagues)
    sub.add_parser("teams", parents=[common], help="list teams and their ids").set_defaults(fn=cmd_teams)
    sub.add_parser("lineup", parents=[common], help="start/sit recommendations for this week").set_defaults(fn=cmd_lineup)

    w = sub.add_parser("waivers", parents=[common], help="best pickups, streamers and breakouts")
    w.add_argument("--pos", help="only this position (QB, RB, WR, TE, D/ST, K)")
    w.add_argument("--top", type=int, default=10)
    w.set_defaults(fn=cmd_waivers)

    t = sub.add_parser("trade", parents=[common], help="evaluate a specific trade")
    t.add_argument("--give", required=True, help='your players, comma-separated: "Player A, Player B"')
    t.add_argument("--get", required=True, help="their players, comma-separated")
    t.add_argument("--with", dest="with_team", help="partner team (optional; inferred from --get)")
    t.set_defaults(fn=cmd_trade)

    tf = sub.add_parser("trade-finder", parents=[common], help="search for win-win trades")
    tf.add_argument("--with", dest="with_team", help="only look at this team")
    tf.add_argument("--top", type=int, default=10)
    tf.set_defaults(fn=cmd_trade_finder)

    sub.add_parser("league", parents=[common], help="power rankings, luck and schedule strength").set_defaults(fn=cmd_league)

    pl = sub.add_parser("player", parents=[common], help="look up one player")
    pl.add_argument("name")
    pl.set_defaults(fn=cmd_player)

    r = sub.add_parser("report", parents=[common], help="run everything and save a report")
    r.add_argument("--out", help="output file (default ffa_weekN_report.txt)")
    r.add_argument("--top", type=int, default=10)
    r.add_argument("--pos", default=None)
    r.set_defaults(fn=cmd_report, with_team=None)
    return p


def _run_all(args):
    """Run one command across every saved league."""
    cf = read_config_file(Path(args.config) if args.config else None)
    if not cf.leagues:
        console.print("No leagues saved yet. Run [bold]ffa setup[/].")
        sys.exit(1)
    for name in cf.leagues:
        console.rule(f"[bold]{name}[/]")
        args.league = name
        try:
            args.fn(args)
        except SystemExit:
            pass  # keep going with the other leagues
        except (KeyError, ValueError) as e:
            console.print(f"[red]{e.args[0] if isinstance(e, KeyError) else e}[/]")
        console.print()


def main(argv: Optional[List[str]] = None):
    args = build_parser().parse_args(argv)
    try:
        if getattr(args, "all", False) and args.fn not in (cmd_setup, cmd_leagues) and not args.demo:
            _run_all(args)
            return
        args.fn(args)
    except KeyError as e:
        console.print(f"[red]{e.args[0]}[/]")
        sys.exit(1)
    except ValueError as e:
        console.print(f"[red]{e}[/]")
        sys.exit(1)


if __name__ == "__main__":
    main()
