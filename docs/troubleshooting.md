# Troubleshooting



## Troubleshooting

**`agentdeck: command not found`**

Add `~/bin` to `PATH`, then start a new shell:

```sh
export PATH="$HOME/bin:$PATH"
```

**A configured harness cannot be started**

Check the command in `harness_command` (or install the selected harness), then
rerun:

```sh
./install.sh --check
```

**A client does not appear**

Create its workspace directory and launch AgentDeck again:

```sh
mkdir -p "$(python3 agentdeck.py workspace-home)/<client>/projects"
agentdeck
```
