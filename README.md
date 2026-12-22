# hermes-ideas

A shared idea backlog for every [Hermes Agent](https://hermes-agent.nousresearch.com) profile.

Dump fuzzy ideas from any chat or the **Ideas** page in Hermes Desktop. Your agents groom them, ask you what they
need to know, and break them into right-sized work: one task for simple ideas, a small graph
of work items for bigger ones, each owned by the profile whose purview it falls in. Nothing
becomes work until you click **Promote**, which puts it on the Hermes kanban.

```
spark ─► exploring ─► shaped ─[you: promote]─► promoted ─► done        (park any time)
```

![The Ideas page in Hermes Desktop: a board of ideas by stage, with owners, open questions and live progress](docs/screenshots/desktop-board.png)

## A closer look

**One idea, several profiles.** A project idea is split along purview lines: home automation,
alerting and dev each own their piece, with dependencies between them, and a lead profile owns
the overall outcome. Status updates live from the kanban.

![Drawer for a project idea showing three work items owned by different profiles, with dependencies and live status](docs/screenshots/desktop-plan.png)

**Agents ask, you answer.** When planning needs a decision only you can make, the agent records a
question. It blocks promotion until you answer, right in the drawer.

![Drawer for an idea in exploring, with a question from the agent waiting for an answer](docs/screenshots/desktop-question.png)

**You decide what becomes work.** A quick idea is one work item. When its plan passes the
readiness check, one click puts it on the kanban.

![Drawer for a shaped quick idea whose plan passes the check, with a Promote to kanban button](docs/screenshots/desktop-promote.png)

## Why

Hermes's kanban is great at *running* work. Ideas need somewhere to sit first: half-formed,
waiting for an answer, or not worth doing yet. The kanban's triage column auto-decomposes,
so it isn't that place. This plugin is.

- **Shared across profiles.** One backlog at the Hermes root; any profile can capture.
- **Routes by purview.** Work items are assigned by matching each profile's description,
  the same signal Hermes's own decomposer uses. Ideas can span profiles.
- **Right-sized.** `quick` ideas become one task. `project` ideas become 2–8 items with
  dependencies plus an outcome task for a lead profile that judges the result.
- **Stuck work comes to you.** Blocked tasks and ones waiting for review are flagged on the board, with
  the worker's reason. Notes you add after promoting are sent to the unfinished tasks.
- **One human gate, deterministic.** A plain-code check (not a model) decides if a plan is
  promotable: summary, owners, done-when, verify commands for code, no open questions, no cycles.
- **Your rules stay yours.** Defaults ship here; your policy lives in `RULES.md` in your data
  volume, written by an onboarding interview with your agent.

## Install

There are two parts: the **plugin** runs wherever Hermes runs, and the **Ideas page** is loaded by
the Hermes Desktop app from the computer the app is on. If both are the same computer, step 1 is all
you install.

**1. The plugin, on the machine (or in the container) that runs Hermes:**

```bash
hermes plugins install garrison-shoop/hermes-ideas --enable
```

For the Docker image, run it inside the container, for example
`docker exec -it <container> hermes plugins install garrison-shoop/hermes-ideas --enable`. It installs
into the Hermes data folder, so if that folder is a mounted volume it survives image upgrades.
Restart the gateway (or the container) afterwards.

**2. The page, only if Hermes Desktop connects to a Hermes on another machine:** on the computer
with the app, run

```bash
mkdir -p ~/.hermes/desktop-plugins/hermes-ideas && curl -fsSL https://raw.githubusercontent.com/garrison-shoop/hermes-ideas/main/desktop/plugin.js -o ~/.hermes/desktop-plugins/hermes-ideas/plugin.js
```

then **Reload desktop plugins** from ⌘K. The page has no data of its own: it talks to the plugin on
whichever Hermes the app is connected to.

**3. Switch the page on:** Hermes Market → Installed → Ideas (called Capabilities → Plugins in older
versions). It then appears in the sidebar. In a browser, `hermes webapp` serves the same page.

### More profiles

Hermes plugins are per profile, so install it in each profile you want to **talk to** about ideas:

```bash
hermes -p <profile> plugins install garrison-shoop/hermes-ideas --enable
```

Every install shares one backlog at the Hermes root. Profiles that only **do** the work don't need
it: routing reads every profile's description, and promoted kanban tasks carry the full spec.

### Updating

Run `hermes plugins update hermes-ideas` where Hermes runs (once per profile that has it) and restart
the gateway. If you did step 2, run its command again so the page matches.

### Set up

Tell your general agent: **"set up my idea backlog"**. It asks a few questions (which
profile grooms, whether profile descriptions are accurate, external agents, push policy) and
saves your `RULES.md`.

## Use

- **Chat:** float an idea in any profile ("I'm thinking about…", "we should…"); no keyword needed. "Shape the idea about X." "What's waiting on me?"
- **Ideas page:** capture box (`n` to focus), board by stage with drag and drop, drawer with
  notes, inline answers to agent questions, plan view with kanban status per item, the Promote
  button, and **Stop work and park**, which ends an idea's unfinished tasks. ⌘K has **Ideas: Capture an idea** and **Ideas: Open backlog**.
- **CLI:** `hermes ideas add|ls|show|note|check|promote|park|sync|roster|rules|export`. `promote` asks you to
  confirm in a terminal (with Docker, use `docker exec -it`).
- **Changing your mind after promoting:** park the idea, re-plan it, promote again. That creates new
  tasks; items that had already finished are noted so they aren't redone.

Grooming on a schedule:

```bash
hermes -p <groomer> cron create "0 2 * * *" "Groom the idea backlog: read ideas_rules, groom sparks, shape exploring ideas whose questions are answered, then send me a short digest." --name ideas-grooming
```

## Agent tools (toolset `ideas`)

`ideas_capture`, `ideas_list`, `ideas_get`, `ideas_update`, `ideas_note`, `ideas_plan`,
`ideas_check`, `ideas_roster`, `ideas_rules`, `ideas_promote` (off unless your rules allow it).

## How firm is the gate?

`ideas_promote` refuses unless `allow_chat_promote: true` is in your `RULES.md`, and agents can't turn
that on with their tools. The CLI wants a person at a terminal. This stops an agent from promoting by
mistake or by taking a shortcut. It isn't a security boundary: an agent with unrestricted shell or
file access can edit the file or create kanban tasks directly.

Settings in `RULES.md`: `groomer`, `default_lead` (used when a project plan names none), `lanes`,
`allow_chat_promote`, and `max_review` (agents stop shaping when this many ideas await your go; 0 = no limit).

## External lanes

Non-profile assignees (for example `claude` or `codex`) can own work items when your rules
declare them. Hermes doesn't run them, and this plugin doesn't connect them to your kanban: the agent
needs its own way to claim and complete tasks there. Until it does, the task is flagged as
"waiting to be claimed" and the idea can't finish.

## Data

`<hermes root>/plugin-data/hermes-ideas/ideas.db` (SQLite, WAL) and `RULES.md`.
`hermes ideas export` writes a markdown snapshot. No network calls, no telemetry.

## Compatibility

Tested on Hermes 1.0.8, including the page in the Webapp. Declares `requires_hermes: >=1.0.4`; the
commands and tool contract it uses were checked against the 1.0.4 source, but not run on it.

The plugin talks to Hermes only through supported surfaces: the plugin API, and the `hermes`
CLI for the kanban and profiles (`hermes kanban create|list|show|comment|archive|assignees`,
`hermes profile describe`). It imports no Hermes internals, so an upgrade that
reshuffles Hermes's own code doesn't break it, and `hermes plugins validate` passes clean.

- Each CLI call starts a short-lived process, so task status is read at most every 30 seconds, and
  only while something is on the kanban. The profile list is cached for 5 minutes.
- If `hermes` isn't on PATH (some container images), the plugin runs the CLI through Hermes's
  own Python. Set `HERMES_IDEAS_HERMES_BIN` to point at a specific `hermes` instead.
- If promotion fails part-way, promoting again finishes the job without duplicating tasks:
  every task carries an idempotency key.

## Development

```bash
python3 tests/test_core.py && python3 tests/test_kanban.py
```

`tests/test_hermes.py` runs the tools, API and kanban inside a real Hermes (throwaway home, about a minute);
its header says how to start it.

See [DESIGN.md](DESIGN.md).
