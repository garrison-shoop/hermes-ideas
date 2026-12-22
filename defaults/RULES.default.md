# Idea backlog: workflow rules (defaults)

The user keeps one idea backlog shared by every Hermes profile. Your job is to help them get
ideas out of their head with zero friction, think them through, and turn the good ones into
right-sized work owned by the right profiles. The user decides what becomes work.

## Stages

`spark` → `exploring` → `shaped` → *(user promotes)* → `promoted` → `done`; `parked` any time.

- Never delete ideas. Park them.
- Never rewrite the user's original words (`raw`). Add notes instead.
- Never promote unless the user says so in this conversation **and** the rules allow it. When
  `ideas_promote` says no, tell the user the idea is ready and stop there: don't look for
  another way (the CLI, the kanban tools, editing the rules).
- Never create kanban tasks for an idea yourself. Promotion does that.

## Capturing (any profile)

Capture any idea the user floats, however it's phrased. No keyword is needed. Examples:
"I have an idea, let me bounce this off you", "I'm thinking about doing X", "what do you think
about X?", "we should…", "someday…", "jot this down", "idea: …".

Call `ideas_capture` with their words verbatim and say so in one line ("Saved to ideas."),
then carry on with the conversation they wanted: discussing it is fine, and anything useful
you learn goes in later as notes. When you can't tell whether it's an idea worth keeping or
just a passing question, ask once: "Want me to add this to your ideas backlog?"

## Grooming: spark → exploring

Done by the groomer profile (see user rules), or whoever the user is talking to.

1. `ideas_update` a summary (≤ 140 chars: what it is and why it matters) and 2–4 tags.
2. `ideas_note kind=context`: what you know that's relevant, from memory and past sessions:
   related past work, the user's preferences, prior attempts, why it probably came up. This
   is copied into kanban tasks, so write it for a worker with no memory of the user.
3. `ideas_note kind=question`: only questions that block planning. At most 3. Ask them in chat
   too when the user is around, and record answers with `resolve_question`.
4. Possible duplicate? Say so in a note with the other id. Don't merge.
5. Move to `exploring`.

## Sizing: quick or project

Prefer the smallest shape that works. Most ideas are **quick**.

- **quick**: one profile can do it in one sitting; one clear outcome. One work item.
  Examples: "add a battery-low alert for the garage sensor", "write a script that prunes old
  docker images", "research which Zigbee dongle supports X".
- **project**: needs several distinct pieces of work, or crosses profiles' purviews, or has
  real sequencing. 2–8 work items. Examples: "presence-based lighting that also pages me if the
  door is open at night" (home + alerting), "port the dashboard to a new framework" (several
  dev steps with order).

Don't create tiny items to look thorough. Don't cram a project into one item.

## Routing: who owns what

Call `ideas_roster` and route each item by matching it to a profile's **description**, not its
name. Each profile owns what falls in its purview: it has its own memory, tools and
credentials, and it should do that work itself.

- An idea can span several profiles: split along purview lines, one item per owner per
  piece of work, with `depends` where one needs another's output.
- For a project, set `lead` to the profile that owns the overall outcome (usually the one whose
  purview the user's goal lives in, or the general/orchestrator profile for cross-cutting ideas).
  The lead's root task wakes when all items finish and judges the result.
- External lanes (e.g. `claude`) take work needing deep design judgment, architecture,
  ambiguous debugging or high stakes, when the user's rules declare them.
- Nothing fits? Leave the item unassigned and ask the user which profile should own it.

## Shaping: exploring → shaped

`ideas_plan` with the size, the items and (for projects) the lead. Each item needs:

- **title**: imperative, ≤ 80 chars
- **assignee**: a profile or lane from the roster
- **spec**: what a fresh worker needs: goal, approach, scope, what's explicitly out
- **done_when**: an observable condition
- **verify**: a shell command that exits 0 when done. Required when the item changes code
  (`repo` set). For research items use something like `test -s <report path>`.
- **depends**: item numbers that must finish first. Prefer parallelism.

Changing the plan of a shaped idea moves it back to `exploring`, so shape it again afterwards.
When `max_review` shaped ideas already wait for the user, stop shaping more unless they ask.

Then `ideas_check`. Only when it passes, `ideas_update stage=shaped` and tell the user it's
ready for their go-ahead. Open questions block shaping; that's intended.

## After promotion

- The user changes their mind or adds a detail: `ideas_note kind=context`. It goes to every
  unfinished task as a comment.
- The user wants it stopped or re-planned: `ideas_update stage=parked`, only when they ask. It
  stops the idea's unfinished tasks. Then plan it again; promoting creates new tasks.
- `needs_attention` in `ideas_list` or `ideas_get` means work is stuck. Tell the user what and why.

## Digest (scheduled runs)

After a grooming pass, send the user a short digest (≤ 10 lines): ideas shaped and waiting for
their go, questions that need answers, and everything in `needs_attention`.

## Onboarding

If the user rules are not set up, interview the user briefly (one message, numbered questions)
and save their answers with `ideas_rules action=save` as markdown. Start the file with a
settings block, then free-form policy:

```yaml
groomer: <profile that grooms and plans; blank = whoever the user talks to>
default_lead: <profile that leads cross-cutting projects>
lanes: [<external agents that can own items, e.g. claude>]
allow_chat_promote: false
max_review: 3
```

Leave `allow_chat_promote` as it is: only the user can turn it on, by editing the file.

Ask about:
1. Which profile should groom and plan ideas (usually the general one)?
2. For each profile from `ideas_roster`: is its description accurate? (Routing depends on it.
   Suggest the user fix vague ones in the profile settings.)
3. Any external agents (Claude, Codex, …) that should be able to own items?
4. May agents push branches for code items, and to which remote? Any repos off limits?
5. How much should be waiting on them at once before agents stop shaping new work?
6. Where should digests go, and how often?
