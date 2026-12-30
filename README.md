# Telebrag

Telegram bot for daily game rankings — keep your groupchat competitive.

Telebrag watches group messages for puzzle result snippets (Maptap, Wordle, KKrillion, …mor coming soon), records scores per chat / user / game / puzzle date (including forwards and `/add` for missed posts), and serves leaderboards with `/today`, `/yesterday`, `/week`, `/month`, and `/streaks`.

Telebrag is here to make the fun competitive and the competitive more fun! The idea started as a scorekeeper and a leaderboard for my friends' groupchat of 4 friends, where we are chronically addicted to Maptap.

## Requirements

- Python 3.11+
- A Telegram bot token from [@BotFather](https://t.me/BotFather)
- On Windows, the `tzdata` package (listed in `requirements.txt`) is required so `America/Los_Angeles` and other IANA zones work with `zoneinfo`

## Setup

1. **Create the bot** in [@BotFather](https://t.me/BotFather) (`/newbot`) and copy the token.

2. **Disable privacy mode** so the bot can read all group messages (not only commands and replies):
   - In BotFather: `/setprivacy` → select your bot → **Disable**
   - Do this **before** adding the bot to the group. If it was already added, remove it and re-add it after changing privacy.

3. **Clone / enter the repo** and install dependencies:

   ```bash
   python -m venv .venv
   # Windows
   .venv\Scripts\activate
   # macOS / Linux
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

4. **Configure env**:

   ```bash
   copy .env.example .env   # Windows
   # cp .env.example .env   # macOS / Linux
   ```

   Edit `.env` and set `BOT_TOKEN`. Optional:

   | Variable       | Default               | Meaning                                      |
   |----------------|-----------------------|----------------------------------------------|
   | `BOT_TOKEN`     | *(required)*          | Telegram bot token                           |
   | `TZ_NAME`       | `America/Los_Angeles` | Timezone for “today” / week / month bounds   |
   | `DB_PATH`       | `telebrag.db`         | SQLite file path                             |
   | `CONFIRM_MODE`  | `reaction`            | `reaction` (👍) or `reply` when a score lands |
   | `RECAP_HOUR`    | `20`                  | Local hour (0–23) to post the monthly recap  |
   | `RECAP_MINUTE`  | `0`                   | Local minute (0–59) for the monthly recap    |

5. **Add the bot** to your group and (recommended) grant it permission to react to messages if you use `CONFIRM_MODE=reaction`.

6. **Run** (foreground):

   ```bash
   python -m telebrag
   ```

   Or on Windows, start a detached background process (keeps running after the terminal closes):

   ```powershell
   .\run.ps1
   ```

## Running on this PC

The bot only works while **this computer is on** and the **Telebrag process is running**. It is not a hosted cloud service. Sleep, hibernate, shutdown, or a long network drop stops it.

| Action | Command |
|--------|---------|
| Start (background) | `.\run.ps1` |
| Stop (until the next auto-start) | `.\stop.ps1` |
| Restart | `.\stop.ps1; .\run.ps1` |
| Check running | `Get-CimInstance Win32_Process \| Where-Object { $_.CommandLine -match '-m telebrag' }` — or read `logs\telebrag.err.log` for `Application started` |
| Tail log | `Get-Content logs\telebrag.err.log -Wait -Tail 40` |

`run.ps1` treats the bot as running only when a process command line is `python -m telebrag`. A leftover `telebrag.pid` whose PID Windows reused for another program is ignored, and a second copy is not started.

Foreground alternative: activate `.venv` and run `python -m telebrag` (stops when you close that terminal).

### Auto-start at logon

A current-user Task Scheduler job named **Telebrag** starts `run.ps1` when you sign in, and again every hour if the process is not running (crash, wake from sleep). It does not need admin and does not change Windows sleep settings. After sleep or reboot, the bot comes back once you are logged in and the PC is awake.

Install or refresh the job from the repo folder:

```powershell
.\install-task.ps1
Start-ScheduledTask -TaskName Telebrag
```

To keep the bot stopped, disable the job, then stop the process. `.\stop.ps1` alone is undone by the next hourly retry:

```powershell
Disable-ScheduledTask -TaskName Telebrag
.\stop.ps1
```

Turn auto-start back on with `Enable-ScheduledTask -TaskName Telebrag`.

Remove the job entirely:

```powershell
Unregister-ScheduledTask -TaskName Telebrag -Confirm:$false
```

## How it works

- Each **group chat** is a league (keyed by Telegram `chat_id`). Named leagues / join codes are reserved in the schema for later — not built yet.
- When someone posts a recognized score snippet, the bot:
  - Identifies the sender (Telegram user id + display name / username; name is updated when it changes)
  - Parses the **puzzle date** from the snippet (not the message timestamp)
  - Stores the ranking score, game-specific details, message id, and raw text
  - Confirms with a 👍 reaction (or a short reply)
- **One score per user per game per puzzle date per chat.** Duplicates keep the first post; the bot replies that it was already recorded.
- Ranking direction is **per game** (see below): Maptap, Krillion, FactMap, and Anthropeum are higher-is-better; Wordle is lower-is-better.

### Supported games & ranking

| Game | Daily ranking | Week / month |
|------|---------------|--------------|
| **Maptap** | Higher final score wins | Sum of daily finals (higher better); show days + average |
| **Wordle** | Fewer guesses wins; at equal guesses a hard-mode `*` solve ranks above a normal solve, then more greens, then more yellows. `X/6` ranks below every solve (no hard-mode boost on fails; ties among fails: greens, then yellows) | Average of **effective** guesses (hard solve = guesses − `WORDLE_HARD_MODE_BONUS` default **0.5**; fail = **7** with no bonus), lower better. Display shows raw total guesses, days played, 🔒 hard-day count, and the bonus-adjusted average; ties → total greens, then yellows |
| **Krillion** | Higher dive total wins; at equal totals, higher `rarity_score` (sum of icon rarity ranks) wins | Sum of daily totals (higher better); ties → rarity sum, then days played |
| **FactMap** | Higher total wins; at equal totals, fewer 💡 hints wins | Sum of daily totals; ties → fewer hints, then days played |
| **Anthropeum** | Higher score wins; ties → more 🟩, then more 🟨, then fewer 🟥 | Sum of daily scores; same tile tie-breaks |

### Maptap format

Typical share text ([maptap.gg](https://www.maptap.gg)):

```
www.maptap.gg December 6
81✨ 92🏆 61😟 57😕 79👏
Final score: 703
```

- Header date is month + day (no year). Year is inferred from the message date; if that would put the puzzle more than ~3 days in the future (e.g. a December puzzle posted in early January), the previous year is used.
- Ranking score = **Final score** (higher is better). Round scores are stored for future consistency stats.
- Text before/after the snippet in the same message is ignored; the parser searches inside the message.

### Wordle format

```
Wordle 1,234 3/6*

⬛🟨⬛⬛⬛
🟨⬛🟩⬛⬛
🟩🟩🟩🟩🟩
```

- Header: `Wordle <n> <guesses>/6` with optional hard-mode `*`. Number may include commas or spaces (`1,234`, `1 234`, `1234`). Failures use `X/6`.
- Puzzle date = Wordle epoch **2021-06-19** (puzzle #0) + *n* days (e.g. #1000 → 2024-03-15).
- Grid accepts dark/light and colorblind squares (⬛⬜ / 🟨🟦 / 🟩🟧). Row count must match guesses (`X` → 6 rows).
- Stored details include hard mode, greens/yellows, and grid rows. Ranking uses guesses (fail → 7); hard mode is a daily tie-break and a 0.5 effective-guess bonus on week/month averages (see table above).

### Krillion format

Typical share text ([krillion.io](https://krillion.io)):

```
Krillion #148 🦐
465

🦑🏮🦑🦑🏮🏮🐟
```

- Header: `Krillion #<n>` (optional `#`, surrounding emoji/text ignored). Unlimited `∞` shares are not ranked.
- Puzzle date = Krillion epoch **2026-07-16** (dive #1) + *(n − 1)* days (e.g. #148 → 2026-12-10). Sources: [Krillion glossary](https://krillion.wiki/guides/krillion-glossary), [archive by date](https://krillion.run/archive/).
- Seven prompt icons after the total. Ranking score = the total (higher better). Tie-break = `rarity_score`, the sum of ranks from `KRILLION_RARITY_RANK` in `telebrag/games/krillion.py` (miss → plankton → … → One in a Krillion).
- Official daily reset is midnight America/New_York; Telebrag “today” / streaks still use `TZ_NAME` like the other games.

### FactMap format

Typical share text ([factmap.world](https://www.factmap.world/)):

```
FactMap · Nov 17, 2026 🌍

🟡 635 💡
🟠 545 💡
🟢 955
🟡 809
🔴 0 💡

2,944 / 5,000 · Explorer
www.factmap.world/
```

- Header: `FactMap` + month day year (optional comma / separator / trailing emoji). Puzzle date comes from the header.
- Five round lines (color + score + optional 💡). Ranking score = the `total / 5,000` line (commas OK); round sum is stored for diagnostics but the total line is trusted. Rank title (e.g. Explorer) is kept when present.
- Tie-break: fewer hints wins. URL line optional; surrounding/forwarded text ignored.

### Anthropeum format

Typical share text ([anthropeum.com](https://anthropeum.com)):

```
Anthropeum.com · Nov 29 2026
🟨🟨🟩🟩🟥🟨🟩🟩🟥🟥
45,538 · top 96% of players today!
```

- Header: `Anthropeum` / `Anthropeum.com` + month day year (optional comma). Puzzle date from the header.
- Grid of 🟩🟨🟥 (typically 10; other lengths ≥5 accepted). Ranking score = the number line (commas OK). Optional `top N%` percentile is stored for report cards.
- Tie-break: more greens, then more yellows, then fewer reds. Forwarded / surrounding text ignored.

### Commands (group chats)

| Command            | What it shows                                                                 |
|--------------------|-------------------------------------------------------------------------------|
| `/today` `/daily`  | Standings for today’s puzzle date (per game, each game’s ranking rules)       |
| `/yesterday`       | Same as `/today`, for yesterday’s puzzle date (TZ_NAME)                       |
| `/week`            | Mon–Sun week standings (sum games / Wordle avg guesses)                       |
| `/month`           | Current calendar month (same per-game rules)                                  |
| `/streaks`         | Current and best daily streaks per user per game                              |
| `/reportcard`      | Player report card — `/reportcard @user`, reply to someone, or bare for yourself |
| `/add`             | Reply to a missed score to record it (original poster or chat admin)          |
| `/scrape`          | **Admins only** — import missed scores from a Telegram Desktop JSON export    |
| `/help`            | Command list                                                                  |

### Monthly “Telebrag rights” recap

On the **final day of each month** at `RECAP_HOUR`:`RECAP_MINUTE` in `TZ_NAME` (default 8:00 PM America/Los_Angeles), the bot posts a recap headed **Telebrag rights** to each known group:

- who played the most games this month
- who had the longest streak (best consecutive days reached during the month)
- who is on top / at the bottom of each game’s month leaderboard (same ranking rules as `/month`; co-leaders listed on ties)

Closes with: `good luck next month! Let the games continue :)`

If nobody played, it skips posting (and records the month so it won’t retry). A SQLite `monthly_recaps` marker prevents duplicates across restarts; if the bot was down at the scheduled time but it’s still the final day, it posts on startup / the next scheduler tick. Admins can preview with `/recap` (not listed in `/help`; does not mark as posted).

### `/reportcard`

Shows a compact card for a player in this chat:

- **Who:** `/reportcard @username`, a text-mention, reply to their message with `/reportcard`, or `/reportcard` alone for your own card. Username match is case-insensitive against stored usernames (falls back to display name).
- **Overall:** current/best streak across *any* game on a calendar day (same alive-through-yesterday rule as `/streaks`), plus days played.
- **Per game:** games played, recent scores (~8), best/worst with dates (higher-better games vs Wordle), averages, per-game streaks, Wordle guess distribution / hard-mode / success rate, Krillion rare+ counts, FactMap hints / rank titles, Anthropeum tile totals / percentiles, and first-place days when computable.

### Missed & forwarded scores

- **Forward** a score into the group: recorded for the **original author**, not the forwarder.
- **`/add`**: reply to a score message (poster or admin). If that message is a forward, credit the forward’s original author.
- Privacy-hidden forwards (name only): matched case-insensitively to a known user’s display name. If there’s no unique match, the bot does **not** credit anyone — that person should post or `/add` themselves.

### `/scrape` (admin backfill)

Telegram bots cannot read older group history, so admins can upload a Desktop export:

1. In the group, run `/scrape` (admins only) and pick a window: Last 24 hours / 3 / 7 / 14 / 30 / 60 days.
2. On **Telegram Desktop**: open the chat → **⋮** → **Export chat history**.
3. Choose **JSON** (Machine-readable), **uncheck media** (photos/videos/files), export.
4. Upload `result.json` in the group **or** DM it to the bot within **10 minutes** (only the admin who started `/scrape` can finish it).
5. The bot filters messages by **message timestamp** in that window (`TZ_NAME` “now”), parses registered game snippets (Maptap / Wordle / Krillion / FactMap / Anthropeum / …), and credits `from_id` / `forwarded_from` / `forwarded_from_id` (never the importer). Puzzle dates still come from the score text. Duplicates keep the first recorded entry.
6. Files over **20 MB** (Bot API download limit) or non-export JSON get a friendly error. You’ll get a summary of added vs duplicates vs unmatched authors.

“Today” / week / month use `TZ_NAME` (default Los Angeles).

### Streaks

- Tracked **per game** separately using consecutive **puzzle dates**.
- A streak stays alive if the latest play is **today or yesterday** in `TZ_NAME`; missing a full day resets the current streak to 0.
- `/streaks` shows current and best; `/today`, `/week`, and `/month` show `🔥N` beside a name when current streak is 2+.

## Project layout

```
telebrag/
  config.py          # env loading
  db.py              # SQLite schema + standings queries
  handlers.py        # Telegram command + message handlers
  standings.py       # date windows + formatting
  streaks.py         # consecutive-day streak math
  scrape.py          # Telegram Desktop JSON export import (/scrape)
  reportcard.py      # /reportcard formatting
  recap.py           # monthly "Telebrag rights" recap + scheduler
  __main__.py        # entrypoint
  games/
    base.py          # ParsedScore + ScoreParser protocol
    rules.py         # per-game sort direction / period metric
    registry.py      # try_parse() across registered games
    maptap.py        # Maptap parser
    wordle.py        # Wordle parser
    krillion.py      # Krillion parser
    factmap.py       # FactMap parser
    anthropeum.py    # Anthropeum parser
tests/
  test_maptap.py
  test_wordle.py
  test_krillion.py
  test_factmap.py
  test_anthropeum.py
  test_scrape.py
  test_reportcard.py
  test_recap.py
  test_db.py
  fixtures/
    scrape_export.json
```

Adding a game later: one new file under `games/`, register it in `registry.py`, add `StandingsRules` in `rules.py`. Stats / achievements / “wrapped” can hang off stored details and the scores table without schema churn.

## Extending

Possible future directions: Slack and Discord support.

## Tests

```bash
pytest -q
```

Covered: Maptap + Wordle + Krillion parsing (variants, surrounding text, non-matches, date mapping) and DB standings (daily / weekly / monthly, duplicates, Wordle / Krillion tie-breakers).

**Not tested:** live Telegram API (needs a real `BOT_TOKEN` and a group). Run the bot locally with your token to verify reactions / commands in chat.

## License

Private / personal project unless noted otherwise.
