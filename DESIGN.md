# hermes-ideas: design

A place to dump fuzzy ideas, let your Hermes agents shape them, and promote them onto the
Hermes kanban when *you* decide. Built as a native Hermes plugin so everything lives in the
Hermes data volume and survives image upgrades.

## Principles

1. **Capture is instant.** Any profile, any channel: one tool call, no questions asked.
2. **Ideas are not tasks.** Ideas sit outside the kanban (whose triage column auto-decomposes)
   until a human promotes them.
3. **Right-sized.** A *quick* idea becomes one kanban task. A *project* idea becomes a small
   graph of work items, each owned by the profile whose purview it falls in.
4. **Each agent owns what it owns.** Routing uses the same profile descriptions Hermes's own
   decomposer uses (`profile.yaml`). An idea can span several profiles.
5. **One human gate.** Promotion is the only step that creates work. A deterministic check
   (not a model) decides whether a plan is promotable.
6. **Your policy is yours.** Generic workflow defaults ship with the plugin. Personal policy
   lives in `RULES.md` in the data volume, written through an onboarding interview.

## Storage

Shared across all profiles at the Hermes **root** (not per-profile):
`<hermes root>/plugin-data/hermes-ideas/`

- `ideas.db`: SQLite (WAL). Several profile processes write concurrently, so no flat files.
- `RULES.md`: user policy, overrides the defaults in `defaults/RULES.default.md`.
- `export/`: optional markdown snapshot (`hermes ideas export`).

### Tables

- **ideas**: id, title, summary, stage, size, lead, tags, source_profile, raw, root_task, timestamps
- **notes**: idea_id, author, kind (`note|context|question|answer`), body, resolved, created
- **items**: idea_id, ord, title, assignee, spec, done_when, verify, repo, depends (ords), task_id

## Lifecycle

```
spark ─► exploring ─► shaped ─[human: promote]─► promoted ─► done
  └──────────── parked (any time) ─────────────┘
```

| Stage | Meaning |
|---|---|
| spark | raw capture |
| exploring | lead agent has summarized, added context, asked questions |
| shaped | has a plan (1 item if quick, a graph if project) that passes `check` |
| promoted | kanban tasks exist |
| done | all promoted tasks done (synced from the kanban) |
| parked | not now; never deleted |

### Size

- **quick**: exactly one work item, one kanban task. Minimal spec: goal + done-when.
- **project**: 2–8 work items with dependencies. Promotion creates each item as a kanban task
  (parents = its dependencies) plus a **root** task owned by the idea's `lead` profile that
  waits on every item and wakes to judge the whole outcome. Mirrors Hermes's decomposer shape.

## Readiness check (deterministic)

- summary present, size set
- no unresolved `question` notes
- quick → exactly 1 item; project → 2..8 items
- every item: title, done_when, assignee is a known profile or a declared external lane
- items with a repo need a `verify` command
- dependencies reference real items and are acyclic

## Surfaces

- **Agent tools** (toolset `ideas`): capture, list, get, update, note, plan, check, roster, rules.
  No promote tool by default (`RULES.md` can allow chat promotion).
- **CLI**: `hermes ideas add|ls|show|check|promote|park|sync|export|setup`
- **Desktop tab**: board by stage, drawer with notes, plan editor view, live kanban status per item.

## External lanes

Assignees that are not Hermes profiles (e.g. `claude`, `codex`) are declared in `RULES.md`.
The kanban dispatcher skips non-profile assignees, so external agents claim those tasks
themselves. Access for them is a separate, scoped concern (not v1).
