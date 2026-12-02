# when-to-clear: Claude Code token usage report and /clear reminder

**Find out how much of your Claude Code usage goes to re-reading long conversations, and get told when it's time to /clear.**

[中文说明](README.zh-CN.md) · MIT · Python 3.9+, no dependencies · reads local files only · by [Balance Zhao](https://x.com/balance0014)

![when-to-clear report: 81% of the work happened in conversations over 200k tokens; restarting at 200k would have saved about a quarter](docs/demo.svg)

This is a local report, a Claude Code Stop hook, a handoff skill and a status line for people whose Claude Code usage gets eaten by long conversations. It reads the token counts already saved in your sessions, shows how much of the work happened after the context got large, reminds you when it's time to /clear, counts down to when your prompt cache goes cold, and can write a handoff note so a new session can pick up where you left off. Nothing is sent anywhere.

Install in Claude Code:

```text
/plugin marketplace add Balance0014/claude-code-when-to-clear
/plugin install when-to-clear@when-to-clear
```

That adds the /clear reminder and the handoff skill. The usage report runs from a clone: `python3 when_to_clear.py`. The cache countdown is a status line you add once ([setup](#install)).

Every reply re-sends the whole conversation. Caching cuts the price of that to a tenth, but at 400k tokens even "ok, go on" re-reads 400k tokens before the model writes a word.

I ran the report on my own sessions on October 28, 2026. Over the last 7 days (93 transcripts, including subagents, and 9,981 replies):

- **81% of the work happened while a conversation was over 200k tokens.** ("Work" means tokens weighted by API price; details below.)
- Starting fresh at 200k with a short handoff note would have saved about a quarter (27%), after paying for the note and for the files the agent reads again.
- A long conversation missed the cache and was re-sent in full 90 times, every one of them after a break of five minutes or more.
- A new session already holds about 71k tokens by its first reply: system prompt, tools, MCP servers, CLAUDE.md, memory, and your first message.

Over 30 days, 90% of the work was past 200k, and restarting there would have saved 37%.

## Four parts

**1. The report.** Clone the repo (or download `when_to_clear.py`) and run:

```sh
python3 when_to_clear.py
```

```text
when-to-clear · last 7 days · 93 transcripts · 9,981 replies
Tokens re-read as context: 2.9B
  81% of the work happened while a conversation was over 200k tokens.
  Starting fresh at 200k with a short handoff note would have saved about 27% (119 restarts).
  Long conversations were re-sent from scratch 90 times, 90 of them after a break of 5+ minutes (9% of the work).
  A new session holds about 71k tokens by its first reply (system prompt, tools, MCP servers, CLAUDE.md, memory, your first message).
Heaviest sessions:
  ...
```

Options: `--days 30`, `--at 150k` to try a different restart size, `--dir` for another transcripts folder, `--json` for raw numbers.

**2. The reminder.** A Stop hook. When a conversation passes 200k tokens, you get a short note:

```text
when-to-clear: this conversation is at 348k tokens, and every reply re-reads all of it.
At your next stopping point, ask Claude to write a handoff note, then /clear and paste it.
```

With the default 200k, it reminds you again every 100k (300k, 400k and so on), once per level. It never blocks anything.

**3. The handoff skill.** Say "write a handoff." The agent writes `HANDOFF.md`: what's done (with proof), what's in progress, what's not started, the next step, what it's blocked on, the branch, and uncommitted changes, plus a few lines of context the code can't tell you. Then:

```text
/clear
Read HANDOFF.md and continue from Next step.
```

**4. The cache countdown.** A status line that answers "if I step away now, when does my cache go cold, and what will the next turn cost me?"

![Claude Code status line from when-to-clear: cache warm until 14:28 with 4 minutes left; a warning 45 seconds before it goes cold; then cold, where the next turn re-caches 348k tokens for $1.74 instead of $0.07](docs/cache-countdown.svg)

Claude Code keeps your conversation in the prompt cache for 5 minutes after its last request, or for an hour on the longer TTL. Come back after that and the next turn writes the whole conversation to the cache again, at the cache-write price. On Opus 5.5 that costs 25 times the warm price with the 5-minute cache, and 40 times with the 1-hour cache.

The status line shows when the cache goes cold and what the next turn will cost if it does: the tokens Claude Code will re-cache, priced for your model, next to what the same turn costs while the cache is warm. It turns yellow in the last minute and red once the cache is cold. Past 200k tokens it also says what to do. In the last minute, it says to write the handoff now, because once the cache is cold the handoff request re-caches the whole conversation first. Once it's cold, it says to `/clear` if you're done with the task, because a fresh session starts much smaller. Wide terminals get the full sentence and narrow ones a shorter version.

## Install

**Claude Code**, as a plugin (reminder and handoff skill):

```text
/plugin marketplace add Balance0014/claude-code-when-to-clear
/plugin install when-to-clear@when-to-clear
```

Then start a new session. The report isn't part of the plugin; run it from a clone as shown above.

**Without the plugin system:** add the reminder to `~/.claude/settings.json`, with `--at` set to the size you want:

```json
{
  "hooks": {
    "Stop": [{ "hooks": [{ "type": "command", "command": "python3 /path/to/when_to_clear.py hook --at 200k" }] }]
  }
}
```

**Cache countdown** (a status line; needs Claude Code 2.1.251 or later). Save the script where it won't move:

```sh
curl -fsSL https://raw.githubusercontent.com/Balance0014/claude-code-when-to-clear/main/when_to_clear.py -o ~/.claude/when_to_clear.py
```

Then add it to `~/.claude/settings.json`:

```json
{
  "statusLine": { "type": "command", "command": "python3 ~/.claude/when_to_clear.py statusline", "refreshInterval": 5 }
}
```

`refreshInterval` re-runs it every 5 seconds, so the countdown keeps moving while you're away. Add `--warn 2m` to the command to be warned earlier (the default is 60 seconds), or `--at 150k` to change when the hint appears. The status line lives in your own settings, so this step is the same with or without the plugin.

Already have a status line? A status line can print more than one row, so point `command` at a script that runs both:

```sh
#!/bin/sh
input=$(cat)
printf '%s' "$input" | ~/.claude/your-statusline.sh
printf '%s' "$input" | python3 ~/.claude/when_to_clear.py statusline
```

**Codex:** `npx skills add Balance0014/claude-code-when-to-clear -g -a codex -y` puts the handoff skill in `~/.agents/skills`, where [Codex looks for skills](https://developers.openai.com/codex/skills). Then say "write a handoff" or type `$handoff`. The skill ends by telling you to `/clear`; in Codex, start a new chat instead.

**Other agents:** `npx skills add Balance0014/claude-code-when-to-clear` installs the handoff skill.

## How the numbers work

The report reads the token counts Claude Code already saves with every reply in `~/.claude/projects`. "Work" weights each token the way the API prices it, relative to a fresh input token: cache reads 0.1×, cache writes 1.25× (the 5-minute cache price), output 5×. Anthropic doesn't publish how plan limits weigh each kind, so read the percentages as shares of the work, not as exact plan usage.

The saving replays your own history. Whenever a conversation would have passed the size you set, it restarts from that session's own starting size plus 30k (a ~5k note and ~25k of files read again), and it charges for writing the note. It assumes the rest of the session would have gone the same way. If your agent has to re-read much more after a restart, your real saving is smaller; change `HANDOFF` in the script to model that.

**Cache countdown.** Claude Code passes a [`prompt_cache` object](https://code.claude.com/docs/en/statusline#prompt-cache-fields) to status line commands: whether the cache is warm, its TTL (`5m` or `1h`), when it expires, and how many tokens the next request re-caches if the cache has gone cold by then. The script prices those tokens at the [API list price](https://platform.claude.com/docs/en/about-claude/pricing) for your model: the 5-minute or 1-hour cache-write price when cold, the cache-read price when warm (prices checked December 2, 2026). It counts only the conversation being re-cached, not your new message or Claude's reply. On a Claude subscription you don't pay these dollars; they show the difference in cost, and Anthropic doesn't publish how plan limits weigh each kind of token. For a model the script doesn't know, it shows tokens only.

Nothing is sent anywhere. Codex logs aren't supported yet. On Windows, if `python3` isn't on your PATH, use `python` instead.

## FAQ

**Why does my Claude Code usage limit run out so fast?**  
One common cause is long conversations. Every reply re-sends the whole conversation, so the same context counts again on each turn (at a tenth of the price when it hits the cache). In my own last 7 days, 81% of the work happened while a conversation was over 200k tokens. Run `python3 when_to_clear.py` to see your own share.

**Does /clear reset my Claude Code usage limit?**  
No. `/clear` starts a new conversation with empty context ([Claude Code commands](https://code.claude.com/docs/en/commands)); what you've already used stays used. It helps from then on: each later reply re-reads a small context instead of the long one. `/usage` shows where your plan limits stand.

**Should I use /clear or /compact?**  
`/compact` keeps the same conversation and replaces its history with a summary Claude writes. `/clear` starts empty. The handoff skill sits in between: the agent writes `HANDOFF.md` (what's done with proof, what's in progress, the next step), you `/clear` and paste one line, and the summary is a file you can read, fix and keep.

**When should I clear the context in Claude Code?**  
At a stopping point once the conversation is past about 200k tokens; that's the reminder's default, and you can change it with `--at`. On my history, restarting at 200k with a handoff note would have saved about a quarter of the work. Try other sizes with `python3 when_to_clear.py --at 150k`.

**What does when-to-clear actually do?**  
Four things: a report you run locally on your Claude Code transcripts, a Stop hook that reminds you when a conversation passes 200k tokens (it never blocks), a handoff skill that writes `HANDOFF.md` so you can `/clear` and continue, and a status line that counts down to when your prompt cache goes cold and shows what the next turn will cost.

**How long does the Claude Code prompt cache last?**  
Five minutes after the last request, or an hour with the longer TTL. By default Claude Code asks for an hour for the main conversation on a Claude subscription within your plan's usage, and five minutes with an API key, a cloud provider, or once you're on usage credits ([how Claude Code uses prompt caching](https://code.claude.com/docs/en/prompt-caching)). The cache countdown shows which one you're on and when it runs out.

**What does it cost to step away from Claude Code?**  
If you come back after the cache has expired, the next turn writes the whole conversation to the cache again. With 348k tokens on Opus 5.5 and the 5-minute cache, that's $1.74 at list price instead of $0.07 while the cache is warm. The cache countdown shows that number for your own session before you leave.

**Does it send my sessions anywhere?**  
No. The report reads token counts Claude Code already saves in `~/.claude/projects`. Nothing is sent anywhere.

**Will the reminder stop my agent?**  
No. It only leaves a short note, once per 100k past the threshold you set (default 200k).

**Does it work with Codex?**  
The handoff skill does: `npx skills add Balance0014/claude-code-when-to-clear -g -a codex -y` installs it where Codex looks for skills. The report doesn't read Codex logs yet, and the reminder and the cache countdown are Claude Code only.

**How do I run the report?**  
Clone the repo (or download `when_to_clear.py`) and run `python3 when_to_clear.py`. Options include `--days 30`, `--at 150k`, and `--json`.

## Why I built it

I run a one-person company on 18 Claude Code sessions and about 20 scheduled AI jobs ([how that works](https://github.com/Balance0014/one-person-ai-company); this tool comes from chapters [3](https://github.com/Balance0014/one-person-ai-company/blob/main/playbook/03-handoff-records.md) and [6](https://github.com/Balance0014/one-person-ai-company/blob/main/playbook/06-quota-budget.md)). They all share one plan. When the week's limit runs out early, the scheduled jobs stop too, and nothing gets delivered until it resets. Last week that cost me four days of reports. I used this report to find out where the week was going.

---

<!-- more-from:start -->
## More from Balance Zhao

Open-source tools by [Balance Zhao](https://github.com/Balance0014), an AI and crypto creator who researches post-quantum blockchains. New tools are posted on [X @balance0014](https://x.com/balance0014).

- **Crypto research:** [Post-quantum blockchain map](https://github.com/Balance0014/post-quantum-blockchains) · [Rug-pull and honeypot checker bot for Telegram](https://github.com/Balance0014/telegram-rug-checker) · [Bitcoin and economic cycle dashboard](https://github.com/Balance0014/cycle-board-public)
- **Claude Code and AI agents:** [Claude Code Stop hook that checks "done" claims](https://github.com/Balance0014/claude-code-claim-check) · **Claude Code token usage report and /clear reminder** (this repo) · [One-person AI company playbook](https://github.com/Balance0014/one-person-ai-company)
- **AI video and content:** [Explainer video skill for coding agents](https://github.com/Balance0014/source-to-explainer-video) · [AI pet video storyboard skill](https://github.com/Balance0014/ai-pet-short-video-director) · [Translate English videos to Chinese subtitles](https://github.com/Balance0014/video-translation-x-post) · [Trending GitHub projects to X posts](https://github.com/Balance0014/github-to-x-posts)
- **Finding users:** [Reddit lead finder Chrome extension](https://github.com/Balance0014/reddit-lead-finder)
<!-- more-from:end -->
