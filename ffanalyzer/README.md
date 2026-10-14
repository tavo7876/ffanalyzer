# ffanalyzer

A command-line fantasy football analyzer for **ESPN leagues**, tuned for **Full PPR**.
It pulls your league through the [`espn_api`](https://github.com/cwendt94/espn-api) package and gives you:

| Command | What it does |
|---|---|
| `ffa lineup` | Start/sit: best lineup for this week and the exact moves to make |
| `ffa waivers` | Best pickups *for your roster* (with who to drop), weekly streamers, breakouts to watch |
| `ffa trade --give "A" --get "B"` | Evaluate a specific trade for both sides |
| `ffa trade-finder` | Search the league for trades that help you and are fair to the other team |
| `ffa league` | Power rankings, all-play records, luck, remaining strength of schedule, weekly awards |
| `ffa player "Name"` | One player's weekly log, trend, projections and value over replacement |
| `ffa report` | Runs everything and saves a `.txt` + `.html` report |
| `ffa teams` | List teams and their ids |
| `ffa leagues` | List saved leagues; change the default or remove one |

Every command also works with `--demo` (a fictional 10-team league) so you can try it without logging in.

## Install

```bash
cd ffanalyzer
python -m venv .venv && source .venv/bin/activate   # optional but recommended
pip install -e ".[dev]"
ffa lineup --demo        # try it on the demo league
```

Requires Python 3.11+.

## Connect your ESPN league

```bash
ffa setup
```

It asks for:

1. **League id**: the number after `leagueId=` in your league URL on fantasy.espn.com.
2. **Season year**: e.g. `2026`.
3. **Cookies (private leagues only)**: in Chrome, open fantasy.espn.com while logged in →
   DevTools (⌥⌘I / Ctrl+Shift+I) → **Application** → **Cookies** → `https://fantasy.espn.com` →
   copy the values of `espn_s2` and `SWID` (keep the `{curly braces}` on SWID).
4. **Your team id**: shown in a table after it loads the league.

Settings are saved to `~/.config/ffanalyzer/config.toml` (permissions 600, since the cookies act as a login).
You can also use environment variables: `FF_LEAGUE_ID`, `FF_YEAR`, `FF_TEAM_ID`, `ESPN_S2`, `ESPN_SWID`.

### More than one league

Run `ffa setup` once per league and give each a short name (`friends`, `work`, …). Your ESPN cookies belong to your
account, not a league, so the second time setup offers to reuse them (just press Enter). If a league is on a different
ESPN account, paste that account's cookies instead and they're stored for that league only.

```bash
ffa setup --name friends
ffa setup --name work
ffa leagues                    # list saved leagues and which one is the default
ffa leagues default work       # change the default
ffa leagues remove work        # forget one

ffa lineup                     # uses the default league
ffa lineup --league work       # or -L work (a prefix like -L wo works too)
ffa lineup --all               # every league, one after another
ffa report --all               # one report file per league
```

League data is cached for 30 minutes. Add `--refresh` to force a fresh pull (for example, right after waivers clear or on Sunday morning for injury news).

## Everyday use

```bash
ffa lineup                                   # Tuesday–Sunday: set your lineup
ffa waivers                                  # Tuesday night before waivers run
ffa waivers --pos RB --top 15                # only running backs
ffa trade --give "Player A, Player B" --get "Player C"
ffa trade-finder --with "Team Name"          # trade ideas with one team
ffa league                                   # who's actually good vs. lucky
ffa lineup --week 7                          # look ahead
ffa lineup --team "Rival"                    # scout an opponent
ffa report                                   # everything, saved to a file
```

## How the numbers work

**Expected points this week (start/sit)**: 60% ESPN's weekly projection, 25% last-3-game average, 15% season average.
That total is then multiplied by an injury factor (Questionable ×0.85, Doubtful ×0.25, Out/IR ×0) and a matchup factor
(±8% based on ESPN's opponent-vs-position rank). Bye weeks count as 0.

**Rest-of-season value (trades, waivers)**: 45% ESPN's season projection per game, 30% last 3 games, 25% season average.
Long-term injuries are discounted.

**Trades are judged by lineups, not totals.** A trade's value is how much it changes each team's *best possible
starting lineup*, measured in points per week for the rest of the season, with a small credit for the top 3 bench players.
This is why 2-for-1 deals often grade worse than they look: only one of the two players can start.
**VOR** (value over replacement) compares a player to the first player at his position who wouldn't start in your league.

**Waivers** tries every possible drop on your roster for each free agent and keeps the best swap. It never leaves you
without a starter at QB, TE, K or D/ST. A pickup counts if it improves your starting lineup, or if it's a better bench stash
than your worst player compared with what's freely available. Backup QBs and TEs count for less, since they rarely play.
Players whose last 2 games beat their earlier average by 3+ points are flagged as **heating up**.

**Luck** = actual wins − expected wins, where expected wins come from your **all-play** record (how you'd do if you played
every team every week). Positive luck means you've won more than your scoring earned.

**Power score** = 40% season scoring, 25% last-3-week scoring, 35% current roster strength (all relative to the league average).

## Caveats

- ESPN's unofficial API can change without notice; if a command breaks, try `pip install -U espn_api` first.
- The matchup factor assumes a higher ESPN opponent rank means an easier matchup. If your league's ranks look reversed, the effect is small (±8%). You can turn it off by editing `matchup_factor` in `src/ffanalyzer/models.py`.
- Projections are only as good as ESPN's. This tool is a second opinion, so read injury news before kickoff.
- IDP, 2-QB/superflex (`OP`) and other slot types are handled by the lineup optimizer, but the weights were tuned for a standard 1-QB Full PPR league.

## Development

```bash
pytest            # runs offline: analysis tests plus an ESPN-adapter test with stand-in objects
```

Code layout (`src/ffanalyzer/`):

- `models.py`: Player / Team / LeagueData plus the value formulas
- `espn_source.py`: ESPN → models adapter
- `lineup.py`, `waivers.py`, `trades.py`, `league_stats.py`: the analysis
- `demo.py`: the fictional demo league
- `cli.py`: the `ffa` command
