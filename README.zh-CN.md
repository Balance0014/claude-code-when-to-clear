# when-to-clear

**看清 Claude Code 的用量有多少花在重读长对话上。到该 /clear 的时候，它会提醒你。**

[English](README.md) · MIT · Python 3.9+，不用装任何依赖 · 只读本机文件 · 作者 [Balance Zhao](https://x.com/balance0014)

![when-to-clear 报告：81% 的用量发生在对话超过 20 万 token 之后；到 20 万就重开，大约能省四分之一](docs/demo.svg)

这是一份本机报告、一个 Claude Code Stop 钩子、一个交接技能和一条状态栏，写给用量被长对话吃掉的 Claude Code 用户。它读取会话里本来就存着的 token 数，算出有多少用量发生在上下文变长之后；到该 /clear 的时候提醒你；倒数提示缓存还有多久变冷；还能写一张交接便条，让新会话从你停下的地方接着干。数据不会发到任何地方。

在 Claude Code 里安装：

```text
/plugin marketplace add Balance0014/claude-code-when-to-clear
/plugin install when-to-clear@when-to-clear
```

装上就有 /clear 提醒和交接技能。用量报告要克隆仓库后运行 `python3 when_to_clear.py`。缓存倒计时是一条状态栏，加一次就行（[安装](#安装)）。

AI 每回一句话，都要把整段对话重新发一遍。有缓存，这部分只收一折，可对话到了 40 万 token，你哪怕只说一句「好，继续」，模型动笔之前也要先把这 40 万重读一遍。

2026 年 10 月 28 日，我拿自己的记录跑了一下。最近 7 天，93 份对话记录（含子代理），9,981 次回复：

- **81% 的用量发生在对话超过 20 万 token 之后。**（这里的「用量」按 API 价格加权，算法见文末。）
- 如果每到 20 万就带一张交接便条换新会话，大约能省四分之一（27%），写便条、重新读文件的成本已经算进去了。
- 长对话没命中缓存、整段重新发送，一共 90 次，每一次都发生在我离开 5 分钟以上之后。
- 一个新会话，到第一次回复时就已经占了约 7.1 万 token：系统提示、工具、MCP 服务、CLAUDE.md、记忆，加上你的第一句话。

按 30 天算，90% 的用量发生在 20 万之后，到 20 万就重开能省 37%。

## 四样东西

**1. 报告。** 克隆仓库（或者只下载 `when_to_clear.py`），然后运行：

```sh
python3 when_to_clear.py
```

可选参数：`--days 30` 看更长时间；`--at 150k` 试试换一个重开的大小；`--dir` 指定别的记录目录；`--json` 输出原始数字。

**2. 提醒。** 一个 Stop 钩子（AI 每轮停下时自动运行）。对话超过 20 万 token 时，你会看到：

```text
when-to-clear: this conversation is at 348k tokens, and every reply re-reads all of it.
At your next stopping point, ask Claude to write a handoff note, then /clear and paste it.
```

默认设置下，之后每多 10 万（30 万、40 万……）再提醒一次，同一档只提醒一次，从不拦你。

**3. 交接技能。** 跟 AI 说「写个交接」，它会写好 `HANDOFF.md`：已完成（带证据）、正在做、未开始、下一步、卡在哪、代码分支、没提交的改动，再加几行代码里看不出来的背景。然后：

```text
/clear
Read HANDOFF.md and continue from Next step.
```

**4. 缓存倒计时。** 一条状态栏，回答「我现在走开，缓存几点变冷？变冷后下一句要花多少？」

![when-to-clear 在 Claude Code 状态栏里的缓存倒计时：缓存热到 14:28，还剩 4 分钟；变冷前 45 秒提醒；变冷后，下一句要重新写入 34.8 万 token 的缓存，花 $1.74 而不是 $0.07](docs/cache-countdown.svg)

Claude Code 会把对话放进提示缓存，从最后一次请求算起保留 5 分钟；用更长的 TTL 则保留 1 小时。过了这个时间再回来，下一句话要把整段对话按缓存写入价重新写进缓存。在 Opus 5.5 上，用 5 分钟缓存，这一句是缓存还热时的 25 倍价钱；用 1 小时缓存是 40 倍。

状态栏显示缓存几点变冷，以及变冷后下一句要花多少：Claude Code 要重新写入缓存的 token 数，按你用的模型定价，旁边是缓存还热时同一句话的价钱。最后一分钟变黄，变冷后变红。对话超过 20 万 token 时还会多一句建议：最后一分钟，让你现在就写交接，因为变冷之后，写交接这一句本身就要先把整段对话重新写进缓存；变冷之后，如果手上的事已经做完，让你 `/clear`，因为新会话小得多。终端宽就显示整句，窄就显示短句。

## 安装

**Claude Code 插件**（提醒 + 交接技能）：

```text
/plugin marketplace add Balance0014/claude-code-when-to-clear
/plugin install when-to-clear@when-to-clear
```

装完开一个新会话。报告不在插件里，要像上面那样从克隆的仓库里运行。

**不用插件：** 在 `~/.claude/settings.json` 里加上提醒，`--at` 改成你想要的大小：

```json
{
  "hooks": {
    "Stop": [{ "hooks": [{ "type": "command", "command": "python3 /path/to/when_to_clear.py hook --at 200k" }] }]
  }
}
```

**缓存倒计时**（状态栏，需要 Claude Code 2.1.251 或更新）。先把脚本放到一个固定的位置：

```sh
curl -fsSL https://raw.githubusercontent.com/Balance0014/claude-code-when-to-clear/main/when_to_clear.py -o ~/.claude/when_to_clear.py
```

再加进 `~/.claude/settings.json`：

```json
{
  "statusLine": { "type": "command", "command": "python3 ~/.claude/when_to_clear.py statusline", "refreshInterval": 5 }
}
```

`refreshInterval` 让它每 5 秒重跑一次，你离开键盘时倒计时也照样走。想早点提醒，在命令后面加 `--warn 2m`（默认 60 秒）；`--at 150k` 改变出现建议的对话大小。状态栏写在你自己的设置里，所以装不装插件，这一步都一样。

已经有状态栏了？状态栏可以输出多行，把 `command` 指向一个同时运行两者的脚本：

```sh
#!/bin/sh
input=$(cat)
printf '%s' "$input" | ~/.claude/your-statusline.sh
printf '%s' "$input" | python3 ~/.claude/when_to_clear.py statusline
```

**Codex：** `npx skills add Balance0014/claude-code-when-to-clear -g -a codex -y` 会把交接技能装进 `~/.agents/skills`，也就是 [Codex 找技能的位置](https://developers.openai.com/codex/skills)。装好后说「写个交接」或输入 `$handoff`。技能最后会让你 `/clear`，在 Codex 里改成开一个新对话。

**其他 agent:** `npx skills add Balance0014/claude-code-when-to-clear` 安装交接技能。

## 数字怎么算的

报告读的是 Claude Code 每次回复时本来就记在 `~/.claude/projects` 里的 token 数。「用量」按 API 价格加权，以一个新输入 token 为 1：读缓存 0.1、写缓存 1.25（5 分钟缓存的价格）、输出 5。Anthropic 没有公开套餐额度怎么给这几类算权重，所以这些百分比请当作「工作量占比」看，不是套餐用量的精确值。

「能省多少」是拿你自己的历史重放出来的：对话一超过你设的大小，就当作在那里重开，新会话从这个会话自己的起步大小再加 3 万开始（约 5 千的便条，加约 2.5 万要重新读的文件），并算上写便条的成本。它假设会话后面的内容不变。如果你的 AI 重开后要重读的东西多得多，实际能省的会更少，可以改脚本里的 `HANDOFF` 来估。

**缓存倒计时。** Claude Code 会把一个 [`prompt_cache` 对象](https://code.claude.com/docs/en/statusline#prompt-cache-fields)传给状态栏命令：缓存热不热、TTL（`5m` 或 `1h`）、几点过期，以及缓存变冷后下一次请求要重新写入多少 token。脚本按你所用模型的 [API 标价](https://platform.claude.com/docs/en/about-claude/pricing)给这些 token 定价：变冷时用 5 分钟或 1 小时的缓存写入价，还热时用读缓存价（价格核对于 2026 年 12 月 2 日）。只算重新写入缓存的那段对话，不含你新发的话和 Claude 的回复。用 Claude 订阅套餐的话，这些美元不用你付，它只是让你看清差多少；Anthropic 没有公开套餐额度怎么给各类 token 算权重。脚本不认识的模型，只显示 token 数。

数据不发往任何地方。暂不支持 Codex 的记录。Windows 上如果没有 `python3` 命令，改用 `python`。

## 为什么做这个

我一个人经营一家公司，同时跑着 18 个 Claude Code 会话和大约 20 个定时 AI 任务（[具体怎么管](https://github.com/Balance0014/one-person-ai-company/blob/main/README.zh-CN.md)；这个工具来自其中的[第 3 章](https://github.com/Balance0014/one-person-ai-company/blob/main/playbook/zh-CN/03-handoff-records.md)和[第 6 章](https://github.com/Balance0014/one-person-ai-company/blob/main/playbook/zh-CN/06-quota-budget.md)），全都用同一个套餐。一周的额度提前用完，定时任务也跟着停，要等重置才能恢复。上周就因为这个，少了四天的报告。那一周的额度花在哪了，我就是用这份报告查出来的。

---

作者 [Balance Zhao](https://github.com/Balance0014)。新工具会发在 [X](https://x.com/balance0014) 上。
