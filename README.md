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
- **One human gate, deterministic.** A plain-code check (not a model) decides if a plan is
  promotable: summary, owners, done-when, verify commands for code, no open questions, no cycles.
- **Your rules stay yours.** Defaults ship here; your policy lives in `RULES.md` in your data
  volume, written by an onboarding interview with your agent.

## Install

```bash
hermes plugins install garrison-shoop/hermes-ideas --enable
```

Hermes plugins are per profile, so install it in each profile you want to **talk to** about ideas
(capture, grooming, planning):

```bash
hermes -p <profile> plugins install garrison-shoop/hermes-ideas --enable
```

Every install shares one backlog at the Hermes root. Profiles that only **do** the work don't need
it: routing reads every profile's description, and promoted kanban tasks carry the full spec.
Everything lives under the Hermes data folder, so it survives image upgrades.

### The Ideas page in Hermes Desktop

The plugin ships a desktop page (`desktop/plugin.js`) next to its agent half. It appears in the
sidebar as **Ideas**.

- **Hermes on the same machine as the app:** the install above is enough. Turn it on in
  **Hermes Market → Installed → Ideas** (desktop halves are off until you switch them on).
- **Hermes on a server (Docker, a VPS) that the app connects to:** install the plugin on the
  server as above, so its backend runs there. The app loads plugin pages from the computer it
  runs on, so also put the page on that computer:

  ```bash
  mkdir -p ~/.hermes/desktop-plugins/hermes-ideas && curl -fsSL https://raw.githubusercontent.com/garrison-shoop/hermes-ideas/main/desktop/plugin.js -o ~/.hermes/desktop-plugins/hermes-ideas/plugin.js
  ```

  Then run **Reload desktop plugins** from ⌘K. The page talks to the plugin backend on whichever
  Hermes the app is connected to.
- **Browser:** `hermes webapp` serves the same desktop UI, page included.

The old web dashboard (`hermes dashboard`, deprecated upstream) still gets an Ideas tab
([screenshot](docs/screenshots/legacy-dashboard.png)).

### Set up

Tell your general agent: **"set up my idea backlog"**. It asks a few questions (which
profile grooms, whether profile descriptions are accurate, external agents, push policy) and
saves your `RULES.md`.

## Use

- **Chat:** float an idea in any profile ("I'm thinking about…", "we should…"); no keyword needed. "Shape the idea about X." "What's waiting on me?"
- **Ideas page:** capture box (`n` to focus), board by stage with drag and drop, drawer with
  notes, inline answers to agent questions, plan view with live kanban status per item, and
  the Promote button. ⌘K has **Ideas: Capture an idea** and **Ideas: Open backlog**.
- **CLI:** `hermes ideas add|ls|show|note|check|promote|park|sync|roster|rules|export`

Grooming on a schedule:

```bash
hermes -p <groomer> cron create "0 2 * * *" "Groom the idea backlog: read ideas_rules, groom sparks, shape exploring ideas whose questions are answered, then send me a short digest." --name ideas-grooming
```

## Agent tools (toolset `ideas`)

`ideas_capture`, `ideas_list`, `ideas_get`, `ideas_update`, `ideas_note`, `ideas_plan`,
`ideas_check`, `ideas_roster`, `ideas_rules`, `ideas_promote` (off unless your rules allow it).

## External lanes

Non-profile assignees (for example `claude` or `codex`) can own work items when your rules
declare them. The kanban dispatcher skips them; those agents claim their own tasks.

## Data

`<hermes root>/plugin-data/hermes-ideas/ideas.db` (SQLite, WAL) and `RULES.md`.
`hermes ideas export` writes a markdown snapshot. No network calls, no telemetry.

## Compatibility

Tested on Hermes 1.0.6 (desktop page on the 1.0.8 app); declares `requires_hermes: >=1.0.4`.

The plugin talks to Hermes only through supported surfaces: the plugin API, and the `hermes`
CLI for the kanban and profiles (`hermes kanban create|list --json`, `hermes kanban assignees
--json`, `hermes profile describe`). It imports no Hermes internals, so an upgrade that
reshuffles Hermes's own code doesn't break it, and `hermes plugins validate` passes clean.

- Each CLI call starts a short-lived process, so the profile list is cached for 5 minutes and
  task status for 5 seconds. A new profile shows up in routing within 5 minutes.
- If `hermes` isn't on PATH (some container images), the plugin runs the CLI through Hermes's
  own Python. Set `HERMES_IDEAS_HERMES_BIN` to point at a specific `hermes` instead.
- If promotion fails part-way, promoting again finishes the job without duplicating tasks:
  every task carries an idempotency key.

## Development

```bash
python3 tests/test_core.py
```

See [DESIGN.md](DESIGN.md).
