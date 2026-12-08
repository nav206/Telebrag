# Telebrag

Telegram bot for daily game rankings — keep your groupchat competitive.

Telebrag watches group messages for puzzle result snippets (starting with **Maptap**), records scores per chat / user / game / puzzle date, and serves leaderboards with `/today`, `/week`, and `/month`.

Telebrag is here to make the fun competitive and the competitive more fun! The idea started as a scorekeeper and a leaderboard for my friends' groupchat of 4 friends, where we are chronically addicted to Maptap.

## Requirements

- Python 3.11+
- A Telegram bot token from [@BotFather](https://t.me/BotFather)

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
   | `BOT_TOKEN`    | *(required)*          | Telegram bot token                           |
   | `TZ_NAME`      | `America/Los_Angeles` | Timezone for “today” / week / month bounds   |
   | `DB_PATH`      | `telebrag.db`         | SQLite file path                             |
   | `CONFIRM_MODE` | `reaction`            | `reaction` (👍) or `reply` when a score lands |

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

The bot only works while **this computer is on** and the **Telebrag process is running**. It is not a hosted cloud service.

| Action | Command |
|--------|---------|
| Start (background) | `.\run.ps1` |
| Stop | `.\stop.ps1` |
| Restart | `.\stop.ps1; .\run.ps1` |
| Check running | `Get-Content telebrag.pid` then `Get-Process -Id <pid>` — or read `logs\telebrag.out.log` / `logs\telebrag.err.log` |
| Tail log | `Get-Content logs\telebrag.out.log -Wait -Tail 40` |

Foreground alternative: activate `.venv` and run `python -m telebrag` (stops when you close that terminal).

## How it works

- Each **group chat** is a league (keyed by Telegram `chat_id`). Named leagues / join codes are reserved in the schema for later — not built yet.
- When someone posts a recognized score snippet (Maptap today), the bot:
  - Identifies the sender (Telegram user id + display name / username; name is updated when it changes)
  - Parses the **puzzle date** from the snippet (not the message timestamp)
  - Stores the final score, round scores, message id, and raw text
  - Confirms with a 👍 reaction (or a short reply)
- **One score per user per game per puzzle date per chat.** Duplicates keep the first post; the bot replies that it was already recorded.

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

### Commands (group chats)

| Command            | What it shows                                                                 |
|--------------------|-------------------------------------------------------------------------------|
| `/today` `/daily`  | Standings for today’s puzzle date (per game), ranked by final score           |
| `/week`            | Mon–Sun week: **sum of daily finals**, days played, average                   |
| `/month`           | Current calendar month: same ranking rules                                    |
| `/help`            | Command list                                                                  |

“Today” / week / month use `TZ_NAME` (default Los Angeles).

## Project layout

```
telebrag/
  config.py          # env loading
  db.py              # SQLite schema + standings queries
  handlers.py        # Telegram command + message handlers
  standings.py       # date windows + formatting
  __main__.py        # entrypoint
  games/
    base.py          # ParsedScore + ScoreParser protocol
    registry.py      # try_parse() across registered games
    maptap.py        # Maptap parser
tests/
  test_maptap.py
  test_db.py
```

Adding a game later: one new file under `games/`, register it in `registry.py`. Stats / achievements / “wrapped” can hang off stored round details and the scores table without schema churn.

## Extending

Possible future directions: Slack and Discord support.

## Tests

```bash
pytest -q
```

Covered: Maptap parsing (sample, surrounding text, URL variants, year rollover, non-matches) and DB standings (daily / weekly / monthly, duplicates, name updates).

**Not tested:** live Telegram API (needs a real `BOT_TOKEN` and a group). Run the bot locally with your token to verify reactions / commands in chat.

## License

Private / personal project unless noted otherwise.
