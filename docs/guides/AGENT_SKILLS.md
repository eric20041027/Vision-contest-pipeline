# Working with an agent: the mlverify skills and when they fire

The repository ships ten skills — `.claude/skills/` for Claude Code, mirrored byte-for-byte to `.agents/skills/` for Codex. They are how an agent learns the contest rules instead of guessing them. Load `mlverify-orientation` first in any session; the lifecycle entry then routes to a specialist skill for the step you are on.

```mermaid
flowchart LR
    O["mlverify-orientation<br/>read first, every session:<br/>layers, ledgers, VERDICT, what counts as proof"] --> R["mlverify-running-contests<br/>lifecycle entry: start, resume, hand off"]
    R --> S1["mlverify-contest-onboarding<br/>Day 1 checklist"]
    R --> S2["mlverify-data-pipeline<br/>import / audit / split / export,<br/>any data WARN · FAIL · ABORT"]
    R --> S3["mlverify-eval-and-fuse<br/>readings, claims, verdicts,<br/>fusion admission"]
    R --> S4["mlverify-train-submit-backup<br/>train run, submissions, backups,<br/>disk inventory (gc scan),<br/>where to stop for authorisation"]
    R --> S5["mlverify-provenance<br/>new dataset versions, index,<br/>PostgreSQL, benchmarks"]
    S5 --> S8["mlverify-provenance-graph<br/>draw the index as one picture:<br/>what is broken or stale"]
    O --> S6["mlverify-release-and-environments<br/>releases, tagged worktrees + venvs,<br/>what not to touch during a live run"]
    O --> S7["mlverify-extend-registry<br/>new importer / metric / fuser / writer"]
```

## When each skill applies

| When | Skill | What it stops you from doing wrong |
|---|---|---|
| Any new session, or someone asks "what is this?" | `mlverify-orientation` | Treating a RUNBOOK line as evidence; reading `judge status=OK` as admission; editing a ledger |
| Starting, resuming or handing off a contest | `mlverify-running-contests` | Reordering the gates; reporting a pending command as done |
| First day of a new contest | `mlverify-contest-onboarding` | Wrong `--downloaded-at`; test set left outside the framework; running from the development checkout |
| Importing, auditing, splitting, exporting | `mlverify-data-pipeline` | Tuning options to silence a WARN; splitting without audit groups; faking labels for a test set |
| Predictions → readings → claims → verdicts; ensembles | `mlverify-eval-and-fuse` | Post-hoc pre-registration (including re-ingesting measured weights under a new run id); measuring on a contaminated base; opening the holdout casually |
| Wrapping training, staging and uploading, backing up, listing what is on disk before freeing space (`mlverify gc scan`) | `mlverify-train-submit-backup` | Staging a FAILed candidate; uploading without authorisation; mistaking a local copy for an off-machine backup; deleting a file only because it shows as `unreferenced` |
| The organiser changes the data | `mlverify-provenance` | Overwriting the old version; hand-editing the index; using `auto` where the policy is known to pick wrong |
| Someone wants to see the contest's provenance (a check, a handover, slides) | `mlverify-provenance-graph` | Rebuilding and re-verifying the index "to be safe" (two full scans that replace an index another session may be using); drawing the default data root instead of the contest's; writing the picture into the data root |
| Releasing, setting up venvs, working while a run is live | `mlverify-release-and-environments` | Bumping the version for a `projects/` change; pulling `main` into a checkout a training run is using |
| Adding a format, metric or fuser | `mlverify-extend-registry` | Putting a contest name into `src/mlverify`; registering without updating the CLI help and reference |

## Using the skills in other projects

Project skills load only in sessions opened in this repository. The same directory is also the Claude Code plugin `mlverify`: `.claude/` is the plugin root (`.claude/.claude-plugin/plugin.json`, skills in `.claude/skills/`) and the repository root is the marketplace `mlverify` (`.claude-plugin/marketplace.json`). Add the marketplace once, then install:

| Source | Add the marketplace | Keeps up to date by |
|---|---|---|
| A local checkout (your own machine) | `claude plugin marketplace add C:/path/to/Vision-contest-pipeline` | Loading in place: after `git pull`, the next session has the new skills |
| GitHub (another machine, other people) | `claude plugin marketplace add eric20041027/Vision-contest-pipeline` (append `@v<X.Y.Z>` to pin a release; a tag before 1.0 has the old names, plugin `vcp` in marketplace `vision-contest-pipeline`) | `claude plugin marketplace update mlverify`; the plugin's `version` follows `__version__` |

```bash
claude plugin install mlverify@mlverify --scope user
```

`--scope project` records the plugin in one project's `.claude/settings.json` instead. Plugin skills are namespaced: `/mlverify:mlverify-orientation`, `/mlverify:mlverify-provenance-graph`, and so on; in the desktop app they are also under **+ → Slash commands**. In this repository itself a user-scope install shows both `/mlverify-orientation` (project) and `/mlverify:mlverify-orientation` (plugin); they are the same files. Personal skills in `~/.claude/skills/` would outrank project skills, which is why the skills are not linked there.

## How to delegate a whole contest

Give the agent the rules URL, raw-data location, task and metric, grouping unit (patient / study / source), compute and time budget, data and config roots, backup destination, exactly which external uploads are already authorised, and whether the sealed holdout may be opened. The ready-to-paste prompt is in [`.claude/skills/mlverify-running-contests/operator-guide.md`](../../.claude/skills/mlverify-running-contests/operator-guide.md); the agent will read `mlverify-orientation`, verify the ledgers, report the current stage, and stop only at real decision points (external submission, unsealing, unauthorised destinations, budget).

## For a person

The same order applies without an agent: the [visual guide](MLVERIFY_VISUAL_GUIDE.md) is the orientation, [`docs/reference/cli.md`](../reference/cli.md) is the specialist, and the contest's `projects/<contest>/RUNBOOK.md` is the ledger of what was actually done. Each skill file is short and readable on its own; `mlverify-orientation/SKILL.md` is the fastest summary of the rules for a human too.

## Keeping the skills honest

Skills describe contracts that live in code. When a command, VERDICT field or ruling changes, update the matching skill in the same PR, keep `SKILL.md` under ~450 words with details in its reference file, and copy the directory to `.agents/skills/`. The set was last verified on 2026-09-21 by giving each new skill a realistic scenario to a fresh agent that had read nothing else; `mlverify-provenance-graph` was added on 2026-09-23 after the same scenario was first run by an agent without it.
