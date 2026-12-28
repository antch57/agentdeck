# The dashboard

`agentdeck <client>` opens a tmux window with five panes:

| Pane | Shows |
| --- | --- |
| Head agent (left) | The chat with the head agent |
| **Sub-agents** (upper right) | Every sub-agent that is running or just finished |
| **Board** (below it) | What needs you, open threads, active and completed changes |
| **Lessons & Feedback** | The feedback log ([how it works](workflow.md#lessons--feedback)) |
| **Usage** | Tokens per group |

## Board

The board has four sections, each with a count:

- **Needs Your Attention**: waiting cards. Read the requested action and reply
  in the head agent pane; the card's reply hint shows the expected response.
  A sub-agent quiet for `quiet_minutes` gets a card too.
- **Open Threads**: the ledger of paused, promised or waiting work.
- **Active Changes**: OpenSpec changes with unticked tasks, found from each
  repo's `openspec/changes/*/tasks.md`. Each shows task progress, the next task
  and, when known, the change's branch, pull request and checks (read-only,
  refreshed about once a minute).
- **Completed Changes**: fully ticked changes waiting to be reviewed, pushed or
  archived.

Print it once instead of watching it:

```sh
python3 agentdeck.py board <client> --once
```

## Open threads

```sh
python3 agentdeck.py thread acme save "waiting for the API decision"
python3 agentdeck.py thread acme list
python3 agentdeck.py thread acme close L1
```

`save` prints the new id (such as `L1`); `close` takes one or more ids. Open
threads are also put back in front of the head agent when a session starts,
resumes or compacts.

## Models and settings

```sh
python3 agentdeck.py models <client>   # model per role and where it was set
python3 agentdeck.py config <client>   # every setting's value and source
```

See [Settings](settings.md) to change them.

## Usage

The **Usage** pane shows how much each group is using. Print it once:

```sh
python3 agentdeck.py usage <client> --once            # last 30 days
python3 agentdeck.py usage <client> --once --days 0   # all recorded runs
```

Every row starts with the group name, then its configured model (with
`(ran <family>)` when its runs mostly used another model), its share of the
window's tokens with a bar, the token total (`n/a` when no transcript was
found) and its run count, for example
`build · sonnet · 34% ###....... · 1.2M tokens · 5 runs`. Tokens are read from
Claude Code subagent transcripts and include cache reads and writes. The
window defaults to 30 days, standing in for the monthly token reset; drop
`--once` to keep it refreshing like the board.
