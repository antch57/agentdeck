# Troubleshooting

**`agentdeck: command not found`**

Add `~/bin` to `PATH`, then start a new shell:

```sh
export PATH="$HOME/bin:$PATH"
```

**`invalid harness ...: expected claude`**

`harness` accepts only `claude`. Remove the `harness` key from the settings
file the message names (or drop `--harness`), then rerun:

```sh
./install.sh --check
```

**A client does not appear**

Create its workspace directory and launch AgentDeck again:

```sh
mkdir -p "$(python3 agentdeck.py workspace-home)/<client>/projects"
agentdeck
```
