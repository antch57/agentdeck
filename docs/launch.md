# Launching clients

Start, stop and restart clients, and pick their harness.

## Start AgentDeck

Create a client workspace (the default location is `~/da_lab/clients`; see
[Settings](settings.md) to change it), then launch the client:

```sh
mkdir -p ~/da_lab/clients/<client>/projects
agentdeck                  # list clients
agentdeck <client>         # open or reattach the client
agentdeck <client> fresh   # start a new conversation with the configured harness
agentdeck <client> stop    # stop the client session
```

Pick the harness from the command line with `--harness claude|copilot`, or the
short `--claude` / `--copilot`. It works with any of the commands above and
applies to that launch only; without it, the `harness` setting decides
(default `claude`). A new client is created for the harness you pick.

```sh
agentdeck <client> --copilot                  # open on Copilot
agentdeck <client> restart --harness claude   # switch a running client to Claude
```

A client runs one harness at a time: if it is already open on the other
harness, AgentDeck says so and reattaches; use `restart` with the flag to
switch.

On first launch, AgentDeck creates a default client profile. Add connectors
to the generated profile only when needed. With the settings above, profiles
live under `~/.agentdeck/profiles/<client>/` and workspaces under
`~/agentdeck-workspaces/<client>/`.

## Quick Start

1. **Install the prerequisites.** AgentDeck runs on macOS and needs Python 3,
   Git, tmux, and `gh`, plus the harness you plan to use (Claude Code or
   Copilot CLI). From a checkout, run:

   ```sh
   ./install.sh
   ./install.sh --check
   ```

2. **Launch a client.** Create its workspace and open the dashboard:

   ```sh
   mkdir -p ~/da_lab/clients/acme/projects
   agentdeck acme
   ```

   The first launch creates the client profile. The tmux dashboard shows the
   head-agent chat on the left, **Sub-agents** at upper right, **Board** below
   it, **Lessons & Feedback** to the right of the board, and **Usage** (tokens
   per group) beneath that.

3. **Run Claude and Copilot concurrently.** Use separate clients and set each
   client's `harness` in its `agentdeck.settings.json`:

   ```json
   { "harness": "claude" }
   ```

   ```json
   { "harness": "copilot" }
   ```

   Then run `agentdeck claude-client` and `agentdeck copilot-client` in
   separate terminals. Their conversations, hooks, and state stay
   client-scoped. Copilot also needs the global hook, installed by
   `./install.sh` or `python3 agentdeck.py install-hooks`.

4. **Resume or start over.** For Copilot, the normal launch and `restart`
   resume the latest conversation in persistent autopilot mode. Use `fresh`
   when you want a new conversation:

   ```sh
   agentdeck acme restart   # close and reopen, resuming the last chat
   agentdeck acme fresh     # close and start a brand-new chat
   ```

   AgentDeck supplies Copilot's `--autopilot --add-dir`; do not replace this
   with Copilot's one-shot `--prompt` launch.

5. **Handle decisions.** **Waiting on You** cards appear in **Board** under
   **Needs Your Attention**. Read the requested action and reply in the head
   agent pane; the card's reply hint shows the expected response. **Open
   Threads** are the ledger directly below that section. Keep them current
   when work is paused, promised, or waiting on a decision (`save` prints the
   new id, such as `L1`; `close` takes one or more ids):

   ```sh
   python3 agentdeck.py thread acme save "waiting for the API decision"
   python3 agentdeck.py thread acme list
   python3 agentdeck.py thread acme close L1
   ```

   Open threads are also put back in front of the head agent when a session
   starts, resumes or compacts.

6. **Recover safely.** If the dashboard is stale, use `restart`; use `stop`
   to close a client cleanly, then launch it again. If the launcher or
   dependencies need repair, run:

   ```sh
   ./install.sh --check
   agentdeck update      # source clones only; Homebrew: see install.md
   ```

   If `agentdeck` is not found, add `"$HOME/bin"` to `PATH`. If AgentDeck is
   already inside another tmux session, detach first or run
   `TMUX= agentdeck <client>`.

