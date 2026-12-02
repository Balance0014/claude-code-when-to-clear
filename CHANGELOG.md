# Changelog

## 0.2.0 · 2026-12-02

- New: the cache countdown, `when_to_clear.py statusline`. A Claude Code status line that shows when the prompt cache goes cold and what the next turn will cost then, at API list price for your model. It turns yellow in the last minute (`--warn` changes that) and red once the cache is cold, and past 200k tokens (`--at`) it says when to write the handoff or `/clear`. It reads the `prompt_cache` object Claude Code passes to status line commands, so it needs Claude Code 2.1.251 or later.

## 0.1.1 · 2026-11-27

- The reminder always keeps its state in `~/.claude/when-to-clear/nudged.json`. The `WHEN_TO_CLEAR_STATE` environment variable is gone, so a project can no longer choose where the hook writes.

## 0.1.0 · 2026-10-28

First public release.
