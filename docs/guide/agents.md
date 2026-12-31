# Connect your own agent

An agent you already use, one that speaks MCP (the Model Context Protocol), can read your Studio
and answer questions such as "where does this project stand", "what do I shoot next" and "why is
my job waiting". It is optional: Recce works the same without one. The agent reads; it cannot
start, change or delete anything.

## What an agent can read

| Tool | Gives |
| --- | --- |
| `list_projects` | Your projects: name, tags, photograph count, the share the last full pass placed |
| `project_state` | One project's runs, latest reconstructions and jobs |
| `quality_report` | The quality report's figures and its statements of what it does not know |
| `list_gaps` | The places the live preview's photographs do not cover well. After a full pass they carry no instruction |
| `capture_advice` | What to photograph next: after a full pass, "Before the next pass" as the Studio shows it |
| `list_photos` | Photographs, a page at a time, with those not placed and why |
| `photo` | One photograph's details: camera, exposure and why it is not placed |
| `job` | One job's state, why it waits, its warnings and its error |
| `list_nodes` | Your servers and render nodes, and what is queued |
| `coach_analysis` | The coach's analysis of the latest full pass: a plan of what to run differently or measure, each step with the number that should change, and the findings behind it. It is computed on request and may answer "being computed" first |

How sure the size is, is given as one standard deviation (`uncertainty_rel`), and the answer says
so beside the figure. A "±" that the Studio shows is twice it: the truth is within that 19 times in
20. Ask your agent to double the figure before it writes a "±".

The gap list is the live preview's, not one computed from a full pass. A gap's viewpoints are
candidates: Recce does not know where a person or a robot can stand. When the size of a model is
unknown, the answer says that lengths are not metres.

## Make a login

A login belongs to one agent. It has a name and a scope: `read`, or `act` (read and act). No tool
acts yet, so choose `read`. The command writes the token to standard output, once; keep it in a
file only you can read.

```bash
(umask 077; uv run recon studio --agent-login my-agent --scope read > ~/.recce-agent-token)
```

The Studio can be running. With a Studio folder other than the default, add the same `--home` the
Studio runs with. The Studio keeps only a hash of the token; if you lose the file, make a new
login.

Logins are listed, with when each was made and last used, and revoked through the Studio's API
with the Studio's own token. The Studio's pages have no panel for them yet.

```bash
auth() { printf 'Authorization: Bearer %s' "$(cat STUDIO_HOME/token)"; }
auth | curl -H @- http://127.0.0.1:8710/api/v1/agent-logins
auth | curl -H @- -X DELETE http://127.0.0.1:8710/api/v1/agent-logins/LOGIN_ID
```

`STUDIO_HOME` is the Studio's folder, by default `~/.local/share/recce/studio`. A revoked login is
refused at its next call.

## Add it to your MCP client

Most MCP clients take a list of servers in a configuration file, in this form. Use full paths.
`recon` is at `.venv/bin/recon` in the Recce folder.

```json
{
  "mcpServers": {
    "recce": {
      "command": "/path/to/recon",
      "args": ["mcp", "--token-file", "/path/to/.recce-agent-token"]
    }
  }
}
```

Without `--studio`, `recon mcp` reads the Studio on this computer. The token can also come from the
environment variable `RECCE_AGENT_TOKEN`; it is never an argument, because other programs can read
a process's arguments.

For a Studio on another computer, install Recce on the agent's computer too, and add the Studio's
address and certificate pin, which the Studio prints when it starts:

```json
"args": ["mcp", "--studio", "https://studio.example:8710", "--pin", "sha256/...",
         "--token-file", "/path/to/.recce-agent-token"]
```

Plain HTTP is accepted only for the computer the agent runs on.

## What leaves your machine

`recon mcp` sends nothing anywhere itself. It hands the Studio's answers to your agent, and your
agent hands what it reads to its model.

- **A model on your own machines:** nothing leaves them.
- **A hosted model:** every answer the agent asks for goes to the agent's provider. That includes
  project names and tags, photograph file names, camera and lens names, figures, gap positions, and
  the names of your servers and nodes, including those of other people's nodes on a server you
  use.

No photograph, thumbnail or model file is ever sent. Nor are server addresses, share links,
logins, pairing codes or folder locations.

Names, file names and error messages come from files, people and other machines, and could be
written to read like instructions to an agent. Recce marks every such value as data. A model can
still follow it; what it cannot do through Recce is change anything.

## What an agent cannot do

An agent login cannot upload or delete photographs, start or cancel a pass, export, share, pair a
phone, manage members or nodes, change a setting or read a secret.

This limits what an agent does with its own token. It does not contain an agent that can also run
commands as you on the Studio's computer: such a program can read the Studio's own token.
