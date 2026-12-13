---
paths:
  - "xtal/agent/**"
  - "xtalapp/agent_host.py"
  - "xtalapp/agent_server.py"
  - "xtalapp/widgets/agent_strip.py"
---

# The AI assistant surface

## Layout

| Package | What it is |
|---|---|
| `xtal/agent/` | The surface an AI assistant (or a script) drives: `Session` (verbs over a `CommandStack`, logged to the entry), `inspect` (closed diagnostic codes, each with its remedy), `render` (a PNG in a subprocess), `capabilities`. The skill the assistant reads ships in `xtal/agent/skill/`, and `tests/test_agent_skill.py` holds every name in it to the code. `mcp.md` and `prompts/` are what an MCP client is served instead, read by `context.py`. `changes.py` reads an assistant's bursts off a history and plans Revert and Restore. |
| `xtal/agent/tools.py` | The verbs as MCP tools, one per verb with its own keywords, plus `documents`, `switch`, `capabilities` and `help_for`, the `guide` tool, the guides and the current document as resources, three prompts, and `instructions`, over any `Host` that holds the sessions (`build_server(host)`). **Every tool runs on a worker thread**, never the server's event loop. The SDK is the `mcp` extra, imported lazily. |
| `xtal/agent/serve.py` | `xtal mcp`: the tools over stdio. A proxy to the window when one is serving, else a `HeadlessHost` of its own sessions; `--window` and `--headless` insist on one. |
| `xtal/agent/discovery.py`, `proxy.py` | How `xtal mcp` finds a serving window (`mcp.json` in the application-data folder: port, token, pid; `XTAL_APP_DATA` overrides; `launcher()` is the `xtal` a client's line names, and `launcher_command()` the AppImage file instead when running from one), and the stdio-to-HTTP forwarding to it. |
| `xtalapp/agent_host.py` | The window as a `Host`: a `WindowSession` per tab whose verbs go through that tab's `Document.run`, crossing to the GUI thread by `Bridge`. The assistant's current tab is its own (`open`, `switch`), never the one the person clicked, and each answer names it (`data["document"]`). Refuses with `WINDOW_BUSY` during playback or a calculation, except `inspect`, `select`, `view`, `band_path` and `checkpoint`, which change nothing, and `set_view` during a calculation, which holds the structure and not how it is drawn (`set_view` is still refused during playback); an `AgentCalculation` is counted like the panel's. |
| `xtalapp/agent_server.py` | `AgentServer`: the tools over streamable HTTP on `127.0.0.1` (port 7781, any free one if that is taken), behind a per-launch bearer token, on a daemon thread. Switched by Preferences ▸ AI assistant (`agent/serve`, `agent/port`); Help ▸ Connect an AI assistant opens that page. |

## Invariants

- **An agent edits through the same commands as a person.** Every
  `xtal.agent.Session` verb pushes the command the window pushes for
  that gesture -- one undo step, bonds only on `recalculate_bonds()`,
  markers held back by the engine registry, `cap` never by default --
  and, when the window is serving (Help ▸ Connect an AI assistant),
  through the window's own `Document.run` so each verb lands in the
  open tab. Each such command says it was the agent's (`Command.origin`,
  an `xtal.agent.changes.Origin`), and a person's says nothing; the
  *Agent changes* strip reads the bursts off the history from that
  alone, so nothing beside the stack can disagree with Undo.
  Each verb appends a line to `<entry>/agent-session.jsonl`,
  which is how a person opening the entry learns an assistant worked
  on it. A refusal is a `VerbResult` with `ok=False` and a coded
  `Diagnostic`, never an exception and never a no-op left on the
  stack. **Diagnostic codes are closed** (`diagnostics.CODES`): a new
  finding gets a code, a level and a remedy there and a row in the
  skill's `diagnostics.md`, or the skill test fails. **A render runs
  in a subprocess**, except in the window, whose own viewport draws
  it: with no GL, VTK segfaults rather than raising, and an agent's
  session is worth more than a picture. When a verb, parameter or
  code changes, the shipped skill (`mcp.md` and the prompts included)
  changes in the same commit.
