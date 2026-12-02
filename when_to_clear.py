#!/usr/bin/env python3
"""when-to-clear: how much of your Claude Code usage goes to re-reading long conversations.

Every reply re-sends the whole conversation so far. Early in a session that is cheap; at
300k tokens, every "ok, next" re-reads 300k tokens. This script reads the usage numbers
Claude Code already writes to ~/.claude/projects and tells you:

  * how much of your usage happened while a conversation was past a size you choose,
  * how much you would have saved by starting fresh at that size with a short handoff note,
  * how often a long session had to be re-sent at full price after its cache expired,
  * how big a brand-new session is before you type anything.

Usage:
  when_to_clear.py [--days 7] [--at 200k] [--dir ~/.claude/projects] [--json]
  when_to_clear.py hook [--at 200k]     Stop hook: a one-line reminder when a session passes
                                        the size (once per size step, never blocks)
  when_to_clear.py statusline [--warn 60] [--at 200k]
                                        Status line: when the prompt cache goes cold and what
                                        the next turn costs then (Claude Code 2.1.251+)

Costs are weighted the way the API prices them, relative to a fresh input token:
cache reads 0.1x, cache writes 1.25x, output 5x. Anthropic doesn't publish how plan limits
weigh each kind, so read the percentages as "share of the work", not as exact plan usage.
Standard library only. Python 3.9+. Reads local files, sends nothing anywhere.
"""
import glob
import json
import os
import re
import statistics
import sys
import time
from datetime import datetime, timedelta, timezone

ROOT = os.path.expanduser('~/.claude/projects')
# A fixed path, not an environment variable: a project's env block can set variables, and it shouldn't choose where the hook writes.
STATE = os.path.expanduser('~/.claude/when-to-clear/nudged.json')
W_READ, W_WRITE, W_OUT = 0.1, 1.25, 5.0
# What a restart costs, on the cautious side: the new session starts from the same fixed overhead as
# this one (system prompt, tools, CLAUDE.md), plus a ~5k handoff note and ~25k of files the agent
# has to read again; writing the note takes ~2k output tokens.
HANDOFF = 30_000
HANDOFF_COST = 2_000
BREAK = 300               # seconds of quiet before a full re-send counts as "after a break"

# API list prices in dollars per million tokens: (5-minute cache write, 1-hour cache write, cache read).
# From https://platform.claude.com/docs/en/about-claude/pricing, checked 2026-12-02. Only the status
# line uses them; models not listed get a token count without a dollar figure.
PRICES = {
    'fable-5-2': (10, 16, 0.20), 'mythos-5-2': (10, 16, 0.20),
    'fable-5-1': (12.5, 20, 0.25), 'mythos-5-1': (12.5, 20, 0.25),
    'fable-5': (12.5, 20, 1.00), 'mythos-5': (12.5, 20, 1.00),
    'opus-5-5': (5, 8, 0.20), 'opus-5': (6.25, 10, 0.50),
    'opus-4-8': (6.25, 10, 0.50), 'opus-4-7': (6.25, 10, 0.50), 'opus-4-6': (6.25, 10, 0.50),
    'opus-4-5': (6.25, 10, 0.50), 'opus-4-1': (18.75, 30, 1.50), 'opus-4': (18.75, 30, 1.50),
    'sonnet-5-5': (2.5, 4, 0.10), 'sonnet-5': (2.5, 4, 0.20),
    'sonnet-4-6': (3.75, 6, 0.30), 'sonnet-4-5': (3.75, 6, 0.30), 'sonnet-4': (3.75, 6, 0.30),
    'haiku-5-5': (0.125, 0.20, 0.01), 'haiku-4-5': (1.25, 2, 0.10),
}
HAIKU_LONG = (0.625, 1.00, 0.05)   # Claude Haiku 5.5 when the prompt is over 100k tokens


def size(text):
    """'200k' -> 200000, '1.5m' -> 1500000."""
    t = str(text).strip().lower().replace(',', '').replace('_', '')
    mult = 1_000 if t.endswith('k') else 1_000_000 if t.endswith('m') else 1
    return int(float(t.rstrip('km')) * mult)


def calls(path):
    """One record per API reply in a transcript: (time, input, cache_write, cache_read, output).

    Claude Code writes a line per content block, all carrying the same usage, so replies are
    de-duplicated by message id.
    """
    seen, out = set(), []
    with open(path, encoding='utf-8', errors='replace') as f:
        for line in f:
            if '"usage"' not in line:
                continue
            try:
                e = json.loads(line)
            except ValueError:
                continue
            m = e.get('message') or {}
            u = m.get('usage')
            if e.get('type') != 'assistant' or not isinstance(u, dict):
                continue
            key = m.get('id') or e.get('requestId') or e.get('uuid')
            if key in seen or m.get('model') == '<synthetic>':     # API errors are logged as empty replies
                continue
            seen.add(key)
            c = (e.get('timestamp') or '', u.get('input_tokens') or 0, u.get('cache_creation_input_tokens') or 0,
                 u.get('cache_read_input_tokens') or 0, u.get('output_tokens') or 0)
            if sum(c[1:4]):
                out.append(c)
    return out


def weight(inp, cw, cr, out):
    return inp + W_WRITE * cw + W_READ * cr + W_OUT * out


def analyze(sessions, at):
    """sessions: {name: [call, ...]}. Returns the numbers the report prints."""
    tot_w = over_w = saved_w = 0.0
    raw = over_raw = 0
    rewrites, after_break, rewrite_w, starts, n_calls, clears = 0, 0, 0.0, [], 0, 0
    biggest = []
    for name, cs in sessions.items():
        if not cs:
            continue
        base = sum(cs[0][1:4])
        if '/subagents/' not in name.replace(os.sep, '/'):
            starts.append(base)                        # main sessions only; subagents start smaller
        floor = base + HANDOFF                         # where a fresh session would start
        peak, offset, s_w, prev = 0, 0, 0.0, None
        for n, (ts, inp, cw, cr, out) in enumerate(cs):
            ctx = inp + cw + cr
            w = weight(inp, cw, cr, out)
            n_calls += 1
            tot_w += w
            s_w += w
            raw += ctx
            peak = max(peak, ctx)
            if ctx > at:
                over_w += w
                over_raw += ctx
            if n and ctx > 50_000 and cw > ctx / 2:    # the whole conversation re-sent (a session's first reply doesn't count)
                rewrites += 1
                rewrite_w += W_WRITE * cw
                if prev and _gap(prev, ts) >= BREAK:
                    after_break += 1
            prev = ts
            # Start fresh at `at` with a handoff note: everything above the note is not re-read.
            if ctx < offset:                            # the real session was compacted or cleared
                offset = 0
            if ctx - offset > at and floor < at:
                offset = ctx - floor
                clears += 1
                saved_w -= W_WRITE * HANDOFF + W_OUT * HANDOFF_COST
            cut = max(0, min(ctx - floor, offset))
            saved_w += W_READ * min(cut, cr) + W_WRITE * min(max(0, cut - cr), cw) + max(0, cut - cr - cw)
        biggest.append((s_w, peak, len(cs), name))
    biggest.sort(reverse=True)
    return {
        'sessions': len([1 for cs in sessions.values() if cs]), 'calls': n_calls, 'tokens_read': raw,
        'share_over': over_w / tot_w if tot_w else 0.0, 'raw_share_over': over_raw / raw if raw else 0.0,
        'saved_share': max(0.0, saved_w) / tot_w if tot_w else 0.0, 'clears': clears,
        'rewrites': rewrites, 'rewrites_after_break': after_break, 'rewrite_share': rewrite_w / tot_w if tot_w else 0.0,
        'start_median': int(statistics.median(starts)) if starts else 0,
        'biggest': [{'session': n, 'share': w / tot_w if tot_w else 0, 'peak': p, 'calls': c}
                    for w, p, c, n in biggest[:5]],
    }


def _gap(a, b):
    try:
        t = [datetime.fromisoformat(x.replace('Z', '+00:00')) for x in (a, b)]
        return (t[1] - t[0]).total_seconds()
    except ValueError:
        return 0


def load(root, days):
    since = (datetime.now(timezone.utc) - timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%S')
    sessions = {}
    for path in glob.glob(os.path.join(root, '**', '*.jsonl'), recursive=True):
        try:
            if datetime.fromtimestamp(os.path.getmtime(path), timezone.utc) < datetime.now(timezone.utc) - timedelta(days=days):
                continue
            cs = [c for c in calls(path) if c[0] >= since]
        except OSError:
            continue
        if cs:
            sessions[os.path.relpath(path, root)] = sorted(cs)
    return sessions


def human(n):
    return f'{n / 1e9:.1f}B' if n >= 1e9 else f'{n / 1e6:.1f}M' if n >= 1e6 else f'{n / 1e3:.0f}k'


def report(r, days, at):
    k = human(at)
    print(f'when-to-clear · last {days} days · {r["sessions"]} transcripts · {r["calls"]:,} replies')
    print(f'Tokens re-read as context: {human(r["tokens_read"])}')
    print(f'  {r["share_over"]:.0%} of the work happened while a conversation was over {k} tokens.')
    print(f'  Starting fresh at {k} with a short handoff note would have saved about {r["saved_share"]:.0%}'
          f' ({r["clears"]} restarts).')
    print(f'  Long conversations were re-sent from scratch {r["rewrites"]} times, {r["rewrites_after_break"]} of them'
          f' after a break of 5+ minutes ({r["rewrite_share"]:.0%} of the work).')
    print(f'  A new session holds about {human(r["start_median"])} tokens by its first reply'
          ' (system prompt, tools, MCP servers, CLAUDE.md, memory, your first message).')
    if r['biggest']:
        print('Heaviest sessions:')
        for b in r['biggest']:
            print(f'  {b["share"]:5.1%} of the work · peaked at {human(b["peak"])} · {b["calls"]} replies · {b["session"]}')


def _save(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE, 'w', encoding='utf-8') as f:
        json.dump(dict(list(state.items())[-200:]), f)


def hook(at):
    """Stop hook: remind once per size step (at, 1.5x, 2x, ...). Never blocks, never fails loudly."""
    try:
        at = size(at)
        buf = getattr(sys.stdin, 'buffer', None)
        payload = json.loads((buf.read().decode('utf-8', 'replace') if buf else sys.stdin.read()) or '{}')
        cs = calls(payload['transcript_path'])
        if not cs:
            return 0
        ctx = sum(cs[-1][1:4])
        step = at // 2
        level = 0 if ctx < at else (ctx - at) // step + 1
        try:
            with open(STATE, encoding='utf-8') as f:
                state = json.load(f)
        except (OSError, ValueError):
            state = {}
        sid = str(payload.get('session_id'))
        seen = state.get(sid, 0)
        if level <= seen:
            if level < seen:                            # shrank after /compact: start counting again from here
                state[sid] = level
                _save(state)
            return 0
        state[sid] = level
        _save(state)
        print(json.dumps({'systemMessage': (
            f'when-to-clear: this conversation is at {human(ctx)} tokens, and every reply re-reads all of it. '
            'At your next stopping point, ask Claude to write a handoff note, then /clear and paste it.')}))
    except Exception:
        pass
    return 0


def prices(model_id, tokens=0):
    """List prices for a model id as Claude Code reports it, such as 'claude-opus-5-5[1m]',
    'claude-sonnet-4-5-20250929' or 'us.anthropic.claude-haiku-4-5-20251001-v1:0'. None if unknown."""
    m = re.search(r'claude-(fable|mythos|opus|sonnet|haiku)-(\d+)(?:-(\d{1,2}))?(?!\d)', str(model_id or '').lower())
    if not m:
        return None
    key = '-'.join(p for p in m.groups() if p)
    return HAIKU_LONG if key == 'haiku-5-5' and tokens > 100_000 else PRICES.get(key)


def seconds(text):
    """'60' or '60s' -> 60, '2m' -> 120."""
    t = str(text).strip().lower()
    return int(float(t[:-1]) * 60) if t.endswith('m') else int(float(t[:-1] if t.endswith('s') else t))


def _clock(ts):
    return datetime.fromtimestamp(ts).strftime('%H:%M')


def _left(s):
    s = max(0, int(s))
    return f'{s // 60}:{s % 60:02d}' if s < 120 else f'{s // 60}m'


def _usd(x):
    return '<$0.01' if x < 0.005 else f'${x:,.2f}'


def _version(v):
    try:
        return tuple(int(p) for p in str(v).split('.')[:3])
    except ValueError:
        return None


def statusline(data, now=None, at=200_000, warn=60, width=None):
    """Status line text: when the prompt cache goes cold, and what the next turn costs once it has.

    Reads the `prompt_cache` object Claude Code passes to status line commands (2.1.251 and later):
    `warm`, `ttl`, `expires_at` and `recache_tokens_if_cold`. Returns (text, state), state being
    'warm', 'soon', 'cold' or None. With `width`, picks the longest wording that fits.
    """
    pc = data.get('prompt_cache')
    if not isinstance(pc, dict):
        v = _version(data.get('version'))
        if v and v < (2, 1, 251):
            return 'when-to-clear: the cache countdown needs Claude Code 2.1.251 or later', None
        return '', None                                  # no reply in this session yet
    if not pc.get('caching_observed'):
        return "prompt cache: none reported (caching is off, or your provider doesn't report it)", None
    now = time.time() if now is None else now
    ttl = pc.get('ttl') if pc.get('ttl') in ('5m', '1h') else '5m'
    exp = pc.get('expires_at')
    exp = exp if isinstance(exp, (int, float)) and not isinstance(exp, bool) else None
    left = exp - now if exp is not None and pc.get('warm') else None
    tokens = pc.get('recache_tokens_if_cold')
    tokens = tokens if isinstance(tokens, int) and not isinstance(tokens, bool) and tokens > 0 else None

    full = brief = ''                                    # what the next turn costs if the cache is cold
    if tokens:
        full, brief = f're-caches {human(tokens)} tokens', f'{human(tokens)} re-cached'
        p = prices((data.get('model') or {}).get('id'), tokens)
        if p:
            cold, warm = tokens * p[0 if ttl == '5m' else 1] / 1e6, tokens * p[2] / 1e6
            full += f': {_usd(cold)} instead of {_usd(warm)}'
            brief += f', {_usd(cold)} instead of {_usd(warm)}'
    big = tokens is not None and tokens >= at
    if left is not None and left > warn:
        state, tip, tip_short = 'warm', '', ''
        head, short = f'cache warm until {_clock(exp)} ({_left(left)} left of {ttl})', f'cache warm until {_clock(exp)} ({_left(left)} left)'
        full, brief = full and f' · if it goes cold, the next turn {full}', brief and f' · if it goes cold: {brief}'
    elif left is not None and left > 0:
        state = 'soon'
        tip, tip_short = (' · leaving? write the handoff now', ' · leaving? write a handoff') if big else ('', '')
        head, short = f'cache goes cold in {_left(left)}, at {_clock(exp)}', f'cache cold in {_left(left)}'
        full, brief = full and f' · then the next turn {full}', brief and f' · then {brief}'
    else:
        state = 'cold'
        tip, tip_short = (' · done with this task? /clear costs less', ' · done? /clear costs less') if big else ('', '')
        head = f'cache cold since {_clock(exp)}' if exp is not None and exp <= now else 'cache cold'
        short = 'cache cold'
        full, brief = full and f' · the next turn {full}', brief and f' · next turn: {brief}'
    options = [head + full + tip, head + brief + tip_short, short + brief + tip_short, short + brief, short]
    if width:
        return next((o for o in options if len(o) <= width), short), state
    return options[0], state


COLORS = {'warm': '32', 'soon': '1;33', 'cold': '31'}   # green, bold yellow, red


def status_main(at, warn):
    """Status line command: Claude Code sends session JSON on stdin and shows what this prints."""
    try:
        at, warn = size(at), seconds(warn)
    except ValueError:
        print('when-to-clear: --at takes a size like 200k, --warn a time like 60 or 2m')
        return 0
    try:
        buf = getattr(sys.stdin, 'buffer', None)
        data = json.loads((buf.read().decode('utf-8', 'replace') if buf else sys.stdin.read()) or '{}')
        cols = int(os.environ.get('COLUMNS') or 0)
        text, state = statusline(data, at=at, warn=warn, width=cols - 4 if cols > 4 else None)
        if text and state and not os.environ.get('NO_COLOR'):
            text = f'\033[{COLORS[state]}m{text}\033[0m'
        print(text)
    except Exception:
        pass
    return 0


def main(argv):
    args = argv[1:]
    opt = {'--days': '7', '--at': '200k', '--dir': ROOT, '--warn': '60'}
    mode = args[0] if args[:1] in (['hook'], ['statusline']) else 'report'
    args = args[1:] if mode != 'report' else args
    as_json = '--json' in args
    args = [a for a in args if a != '--json']
    bad = len(args) % 2 or any(args[i] not in opt for i in range(0, len(args), 2))
    if bad and mode == 'statusline':                    # one line: whatever this prints is the status line
        print('when-to-clear: statusline takes --warn (like 60 or 2m) and --at (like 200k)')
        return 0
    if bad:
        print(__doc__)
        return 2
    for i in range(0, len(args), 2):
        opt[args[i]] = args[i + 1]
    if mode == 'hook':
        return hook(opt['--at'])
    if mode == 'statusline':
        return status_main(opt['--at'], opt['--warn'])
    try:
        at = size(opt['--at'])
    except ValueError:
        print(__doc__)
        return 2
    days = int(opt['--days'])
    r = analyze(load(os.path.expanduser(opt['--dir']), days), at)
    if as_json:
        print(json.dumps(r, indent=1))
    elif not r['calls']:
        print(f'No Claude Code usage found in {opt["--dir"]} for the last {days} days.')
    else:
        report(r, days, at)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
