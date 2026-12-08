<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/hero-dark.svg">
    <img src="docs/assets/readme/hero.svg" width="100%" alt="MLverify. Your agent trains. MLverify decides which score counts. For image-recognition contests, with or without an agent. In the example an agent reports that its candidate wins on both validation subsets, and mlverify eval judge returns verdict=FAIL because neither gain clears the pre-registered threshold.">
  </picture>
</p>

[![CI](https://github.com/eric20041027/Vision-contest-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/eric20041027/Vision-contest-pipeline/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/mlverify.svg)](https://pypi.org/project/mlverify/)
[![Python versions](https://img.shields.io/pypi/pyversions/mlverify.svg)](https://pypi.org/project/mlverify/)
[![Tests 4333](https://img.shields.io/badge/tests-4333%20passed-success.svg)](CONTRIBUTING.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

**English** · [繁體中文](README.zh-TW.md)

**Your agent trains. MLverify decides which score counts.**

MLverify is a command-line tool for image-recognition contests on Kaggle, AIdea and similar platforms. Your coding agent (Claude Code, Codex or another) keeps training with PyTorch, Ultralytics or anything else. MLverify runs the steps around the training: checking and splitting the data, measuring models, deciding which one to trust, submitting, and backing up. Without an agent it works the same way, and you type the commands yourself.

Left alone, an agent can measure a candidate until it wins, look at the holdout, or quote the last score it saw. MLverify does not rely on the agent being careful. Where it can see the shortcut, the command refuses: a claim written after the candidate's predictions were measured, under its own run id or another one, a verdict asked for again with another seed, a sealed subset opened without a reason, a candidate staged without a passing verdict. A claim is judged INVALID if, after it was written, the same predictions are measured under another run id or a measured prediction file is swapped for another. Where it cannot refuse, it keeps the record: every judgement, every opening of the holdout, every replaced file and every upload stay in ledgers you can read later. The scores that count come from those ledgers, not from what the agent remembers.

## What you get

- **Built for an agent to drive.** Every command ends with one machine-readable `VERDICT` line and an exit code, and never prompts. `mlverify next` reads a contest's records and prints the next legal command. Ten skills, also shipped as a Claude Code plugin, teach the agent the rules before it starts.
- **Claims before measurements.** Before a new model is measured, you or the agent write down what it must beat. `mlverify eval judge` admits it only if it clears the threshold on two independent validation subsets (the default), and every judgement stays on record.
- **A sealed holdout.** A split plan is written once. Reading the sealed holdout through MLverify needs a reason and is logged, and the number of openings shows at the final pick.
- **Receipts for what training read.** Training that reads data through MLverify leaves a receipt naming the subsets it touched, and each `mlverify train run` attempt snapshots the code it ran, uncommitted changes included. "This model never saw the holdout" becomes something you can check.
- **The impact of a data change.** When the organiser re-releases the data, `mlverify data diff` and `mlverify provenance stale` mark the runs the change invalidates.
- **Leak checks before you split.** `mlverify data audit` finds near-duplicate images and overlap between the training and test data.
- **A submission ledger.** Every upload made through MLverify is tied to the weights behind it. Quota and deadline are enforced, and the final pick is locked.
- **Backups you can check.** A backup list is generated from a result and verified file by file.

MLverify works on image data today. Tabular and text data are planned for 2.0; see [What ships today](#what-ships-today).

## Contents

- [Try it in two minutes](#try-it-in-two-minutes)
- [Working with a coding agent](#working-with-a-coding-agent)
- [Why MLverify exists](#why-mlverify-exists)
- [How it works](#how-it-works)
- [Commands](#commands)
- [What ships today](#what-ships-today)
- [What MLverify does not do](#what-mlverify-does-not-do)
- [Use it in a real contest](#use-it-in-a-real-contest)
- [How MLverify compares](#how-mlverify-compares)
- [Where it has been used](#where-it-has-been-used)
- [Status and roadmap](#status-and-roadmap)
- [Documentation](#documentation)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/section-01-see-it-dark.svg">
    <img src="docs/assets/readme/section-01-see-it.svg" width="100%" alt="01 See it run. Looking better is not enough: t=1.46 is below 2.0, so the verdict is FAIL.">
  </picture>
</p>

## Try it in two minutes

You need Python 3.11 or newer.

```bash
pip install mlverify
curl -LO https://raw.githubusercontent.com/eric20041027/Vision-contest-pipeline/v1.0.0rc1/examples/quickstart.py
python quickstart.py
```

On Windows PowerShell, type `curl.exe` instead of `curl`. The script calls MLverify through the Python that runs it, so run it with the Python you installed into; a virtual environment works the same way.

The script downloads nothing else and takes a minute or two. It builds a 240-image synthetic dataset in a temporary directory and runs the first half of a small contest, from raw images to an admitted candidate:

1. Import, validate and split the data.
2. Record the predictions of two fake models, a baseline and a candidate.
3. Measure the baseline.
4. **Pre-register** the claim "the candidate beats the baseline on accuracy".
5. Measure the candidate and **judge** the claim.
6. Wrap a training run, delete the project directory, and verify the code snapshot that the run kept.
7. Ask `mlverify next` where the contest stands.

The steps print their `VERDICT` lines. These are taken from the output:

```text
VERDICT cmd=data.split status=OK dataset=demo plan=fixed-v1 train=120 valA=60 valB=60 seed=42
VERDICT cmd=eval.preregister status=OK dataset=demo prereg=p1 candidate=candidate baseline=baseline metric=accuracy subsets=valA,valB …
valA  baseline=0.6833333333333333 candidate=0.8833333333333333 delta=0.19999999999999996 t=2.98
valB  baseline=0.6833333333333333 candidate=0.9333333333333333 delta=0.25 t=4.01
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=PASS bases_positive=2 provenance=declared
VERDICT cmd=code.verify status=OK id=code-… files=1 kept=1
```

The claim on the second line was written down before the candidate was measured. The `verdict=PASS` on the fifth line is what admits the candidate.

### Now make it fail

Open `quickstart.py`, lower `CANDIDATE_ACCURACY` from `0.93` to `0.80`, and run it again:

```text
valA  baseline=0.6833333333333333 candidate=0.7333333333333333 delta=0.04999999999999993 t=0.60
valB  baseline=0.6833333333333333 candidate=0.8 delta=0.1166666666666667 t=1.46
reason: bases_positive 0 < 2
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=FAIL bases_positive=0 provenance=declared
```

The candidate still scores higher on both subsets, and the verdict is `FAIL`. Neither subset clears the pre-registered threshold (t ≥ 2.0), so the difference could be noise. A model that only looks better does not get in. That is the idea MLverify is built around.

### From a clone

To read the code or change it, run the same script from a checkout. This route needs [uv](https://docs.astral.sh/uv/), which installs the Python 3.12 the repository develops on if you do not have it.

```bash
git clone https://github.com/eric20041027/Vision-contest-pipeline && cd Vision-contest-pipeline
uv sync
uv run python examples/quickstart.py
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/section-02-agent-dark.svg">
    <img src="docs/assets/readme/section-02-agent.svg" width="100%" alt="02 With an agent. The agent asks what is next: mlverify next answers step=claim.">
  </picture>
</p>

## Working with a coding agent

An agent drives MLverify through its commands. It runs one, reads the `VERDICT` line and the exit code, and never meets a prompt.

When the agent does not know what comes next, it asks:

```text
$ mlverify next --dataset demo
dataset demo | plan fixed-v1 | test none
gate 1 data       ok
gate 2 baseline   ok
gate 3 claim      pending
gate 4 admission  pending
gate 5 upload     not_yet
gate 6 final      not_yet
gate 7 backup     not_yet
next: mlverify eval preregister --dataset demo --id <claim-id> --claim "<what the candidate improves>" … --candidate-run trained --metric accuracy --subsets valA,valB
      why: Write the claim before measuring this run; a claim written after the reading is refused.
also: mlverify data split --name demo --plan-id <new-plan-id>
VERDICT cmd=next status=OK dataset=demo plan=fixed-v1 gate=3 step=claim pending=2
```

This is the last step of the quickstart, with the `next:` line shortened. The demo's training run `trained` has no claim yet, so the next legal step is to write one before anything measures it. `next` writes nothing but its command log.

Ten skills teach an agent the rules, so it does not have to guess. An agent learns, for example, not to pre-register after measuring, not to open the holdout casually, and not to stage a candidate whose verdict was `FAIL`. They ship as a Claude Code plugin:

```bash
claude plugin marketplace add eric20041027/Vision-contest-pipeline
claude plugin install mlverify@mlverify
```

In any project the skills then answer to `/mlverify:<skill>`; start a session with `/mlverify:mlverify-orientation`. The agent also needs the tool itself, so install `mlverify` in the environment it runs commands from. Inside this repository the same skills live in `.claude/skills/` for Claude Code and `.agents/skills/` for Codex. A local checkout works as a marketplace too (`claude plugin marketplace add C:/path/to/Vision-contest-pipeline`); the plugin is installed as a copy, so after a `git pull`, update it (`claude plugin update mlverify@mlverify`) and restart.

[docs/guides/AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) lists every skill, when it fires, what it stops the agent from doing wrong, and the prompt to delegate a whole contest.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/section-03-why-dark.svg">
    <img src="docs/assets/readme/section-03-why.svg" width="100%" alt="03 Why. Every rule answers a real failure: the private score fell by 0.0108.">
  </picture>
</p>

## Why MLverify exists

MLverify grew out of a postmortem. In the 2026 AIdea marine-debris detection contest our validation set predicted the public leaderboard well. Its link to the private leaderboard was never estimated, and the most suspect part of the final recipe was never checked outside that validation set. The private score fell by 0.0108, the largest drop among the 16 front-of-board teams we could match between the last public snapshot and the final board.

The first rules answered the failures we could not catch that time, and the RSNA contest further down added more. A command refuses, or a record shows what happened, so the outcome does not depend on anyone, agent or human, remembering to be careful.

| What goes wrong | What MLverify does about it |
|---|---|
| **Leakage.** Validation looks great and the private leaderboard collapses. Near-duplicate images sit on both sides of the split, test images overlap the training data, or the holdout gets peeked at. | `mlverify data audit` flags near-duplicates and test overlap before you split. The split plan is written once and never edited. The holdout is sealed: opening it through MLverify needs a reason, is logged and is counted at the final pick. |
| **Wishful model selection.** A candidate "wins" because it was measured until it did. | The claim is written down before the candidate is measured. `mlverify eval judge` admits the candidate only if it wins on as many independent validation subsets as the claim requires. Every judgement is appended, and the same readings cannot be judged again with another seed, so when the fifth candidate passes, the four that failed are still on record. Ensemble members are admitted one by one in the same way. |
| **Submission chaos.** Which model was submission 37? How much quota is left? Which two did you pick as final? | Every submission is staged from a pair of runs and identified by its weights hash. Staging refuses a deadline that has passed and a candidate that was never admitted. A run whose claim failed, or that was measured and never judged, cannot be staged as a baseline instead; a baseline or a probe needs a written reason, which stays in the ledger. Uploads count against the quota, and everything lands in an append-only ledger. `mlverify submit final` picks from sealed readings and locks the ledger. |
| **Lost evidence.** A week later nobody can rebuild the score. A teammate or an agent picking the work up cannot tell what was trained on what. | Every command leaves its evidence on disk. A backup manifest is generated backwards from a result and verified copy by copy. When the organiser changes the data, `mlverify provenance stale` marks the runs the change invalidates. |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/section-04-how-dark.svg">
    <img src="docs/assets/readme/section-04-how.svg" width="100%" alt="04 How it works. Every command ends with a verdict: OK, WARN, FAIL or ABORT.">
  </picture>
</p>

## How it works

### Every command ends with a verdict

```text
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=PASS bases_positive=2 provenance=declared
```

| `status` | Exit code | Meaning |
|---|---|---|
| `OK` | 0 | The command did its work. |
| `WARN` | 0 | The command did its work, and there is something you should read. |
| `FAIL` | 1 | A check did not pass, MLverify refused the request, or a run, claim, file or dataset it was given does not exist (`not_found:`). |
| `ABORT` | 2 | The command could not do its work: a lock timeout, a nearly full disk, a missing plugin or split plan, a name no registry knows (a metric, an importer), a split plan that does not fit the dataset, an anchor reading that no longer reproduces, an unexpected exception. Two refusals of `data split` end here too: a plan id already taken, and grouping by an audit that was never run. |

Commands never ask questions. With `--json` the result goes to stdout and the verdict to stderr, so a script or an agent can read both. A mistyped command or option is refused before any command runs: it prints the usage error, exits 2, and still ends with a `VERDICT` line (`cmd=usage status=ABORT`).

### Records are written once or only grow

- **Written once.** Split plans, pre-registrations, fusion recipes and backup manifests are never edited. To change one you create a new id, so old evidence keeps meaning what it meant.
- **Append-only.** MLverify only appends to the ledgers of readings, judgements and submissions.
- **What training read, and which code ran.** A training loop that reads through MLverify's accessor leaves a receipt naming the subsets it touched. Each `train run` attempt snapshots the source it uses, and a training script that uses MLverify's `Session` also gets a trace of what the process imported. A run that was only ingested, like the two the quickstart judges, is marked `provenance=declared`: its training is taken on trust.
- **What a benchmark proved.** `mlverify artifact authorize` records it, and the full job is refused if its dataset, ids, code, batch or model differ.

### The steps run in a fixed order

```mermaid
flowchart TD
    A["Check the data<br/>mlverify data import · validate · audit"] --> B["Split once<br/>mlverify data split: train, valA, valB, sealed holdout"]
    B --> C["Train with your own command<br/>mlverify train run -- python train.py"]
    C --> D["Measure a baseline<br/>mlverify eval ingest · measure · anchor"]
    D --> E["Claim first, then measure<br/>mlverify eval preregister → measure → judge"]
    E -- "verdict=PASS" --> F["Submit<br/>mlverify submit stage · verify · upload"]
    E -- "FAIL" --> C
    F --> G["Pick the final submissions<br/>mlverify eval measure --unseal → mlverify submit final"]
    G --> H["Back up the evidence<br/>mlverify backup manifest · push · verify"]
    A -. "the organiser changes the data" .-> I["Find what to redo<br/>mlverify data diff → mlverify provenance ingest · stale"]
    I -.-> C
```

`mlverify next` checks a contest against seven gates:

1. The audit comes before a split that uses its groups.
2. A baseline reading comes before any candidate.
3. The claim comes before the candidate's first measurement.
4. `verdict=PASS` comes before a candidate is staged.
5. Stage and verify come before any upload.
6. A real upload comes before the sealed final pick.
7. A real result comes before its backup manifest.

The commands themselves refuse to break gates 1, 3, 4, 6 and 7, and an upload needs a staged submission. Gate 2 and the verify step of gate 5 are the order `next` recommends.

Ensembles follow the same pattern. `mlverify fuse` records the recipe, and each member has to pass its own with-it versus without-it claim. The full lifecycle with every branch is in [the visual guide](docs/guides/MLVERIFY_VISUAL_GUIDE.md) (in Chinese).

## Commands

Each group covers one part of a contest. You can adopt one group without the rest.

| Group | What it owns | Key commands |
|---|---|---|
| `mlverify next` | Reads every record of a contest and prints the next legal command. Writes nothing but its command log. | `next` |
| `mlverify data` | Dataset cards, canonical rows, split plans, entry audit, decode cache, dataset diffs | `import`, `validate`, `split`, `audit`, `export`, `materialize`, `diff` |
| `mlverify eval` | Readings, guardrails, pre-registration, verdicts | `ingest`, `measure`, `anchor`, `sigma`, `preregister`, `judge`, `status`, `report` |
| `mlverify fuse` | Ensemble recipes and member admission | `recipe`, `build`, `ablate` |
| `mlverify train` | Wraps any training command and records what it read and produced | `run`, `upload`, `status` |
| `mlverify submit` | Quota, deadline, candidate identity, final selection, lock | `init`, `stage`, `verify`, `upload`, `record`, `sync`, `final`, `select`, `status` |
| `mlverify backup` | Evidence manifests generated backwards from a result, tiered push and verify | `manifest`, `push`, `verify`, `pull`, `status` |
| `mlverify code` | Snapshots of the code behind a run | `snapshot`, `verify`, `diff`, `export` |
| `mlverify artifact` | The immutable-artifact primitive the other groups are built on | `create`, `show`, `verify`, `lineage`, `authorize`, `status`, `clean` |
| `mlverify provenance` | Which runs a dataset change affects, kept in a derived index (SQLite by default, [PostgreSQL optional](docs/guides/POSTGRESQL_PROVENANCE.md)) | `rebuild`, `sync`, `ingest`, `impact`, `stale`, `explain`, `graph`, `verify-index` |
| `mlverify gc` | A disk inventory that lists large files and what refers to them. It never deletes. | `scan` |

Every option and worked flow is in [docs/reference/cli.md](docs/reference/cli.md) (in Chinese).

## What ships today

MLverify handles image contests. The name is general, but the data model is not yet: every dataset row needs at least one image, and every dataset card an image root. Tabular and text data, K-fold and time-series splits are planned for 2.0, because they change the dataset schema.

| Axis | Built in |
|---|---|
| Tasks | classification, multi-label, regression, detection, segmentation |
| Importers | image folder, image + CSV, CSV boxes, COCO, YOLO, DICOM (multi-sequence studies), JSONL |
| Exporters | COCO, YOLO |
| Metrics | accuracy, macro AUC, macro F1, log loss, COCO mAP, mIoU, Dice, RMSE, MAE |
| Fusers | WBF, mean, rank mean |

COCO mAP, mIoU and Dice need the `eval` extra, and the DICOM importer needs the `dicom` extra: `pip install "mlverify[eval,dicom]"`.

New tasks, formats and metrics are additions. Twelve axes (task, importer, exporter, decoder, split strategy, audit, converter, metric, σ_p method, fuser, output format, platform) are registries, so adding a kind adds an entry and leaves the schema and the CLI unchanged.

Contest-specific metrics, converters, fusers and output formats live in your own contest folder and load with `--plugin <module>`, so no contest-specific code goes into MLverify itself. MLverify imports the module the way Python would, and when Python cannot find it, looks once more in the folder you run the command from. Run the command from the folder that holds the module, or for a dotted name such as `projects.my_contest.metrics`, from the folder that holds `projects`.

## What MLverify does not do

- **Train models.** Your training command, or your agent's, runs unchanged inside `mlverify train run`.
- **Dashboards, sweeps or AutoML.**
- **Climb the leaderboard for you.** MLverify makes it harder to fool yourself. It does not make you faster at submitting.
- **Hold credentials.** The Kaggle CLI, rclone and database connections are configured outside MLverify. It refers to them by command, remote or service name and never reads their secrets.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/section-05-use-dark.svg">
    <img src="docs/assets/readme/section-05-use.svg" width="100%" alt="05 In a real contest. Your training code stays yours: mlverify train run -- python train.py.">
  </picture>
</p>

## Use it in a real contest

1. **Install one version.** Install a release in the environment you run commands from, for example `pip install "mlverify==1.0.0rc1"`; `uv tool install` works too if you only need the command. A training environment needs MLverify only when the training script reads data through its accessor or `Session`. Then it needs the same minor version: `mlverify train run` refuses to start a training venv that has another one.
2. **Give the contest its own folder.** A typical folder holds `prepare.py` (organiser format to `samples.jsonl`), `train.py` and `predict.py`, a `metrics.py` with the official scorer when MLverify does not ship it, and a `RUNBOOK.md` that records every real id, command and verdict, failures included. If the folder holds plugins, give it a valid Python module name such as `my_contest`.
3. **Walk the chart above** and read each verdict before the next command, or let `mlverify next` name the next one. [`projects/rsna-knee/`](projects/rsna-knee/) is a real contest folder, and its [RUNBOOK](projects/rsna-knee/RUNBOOK.md) shows what such a record looks like. Its code imports the package under the name it had then, so read it as a record: it runs only from the release that contest was pinned to.

If you also work on MLverify itself while a contest runs, pin the contest to a detached worktree at a release tag instead; `.claude/skills/mlverify-release-and-environments` has the exact commands.

## How MLverify compares

MLverify sits next to the tools you already use rather than replacing them.

| Tool | What it does | What MLverify adds |
|---|---|---|
| MLflow, Weights & Biases | Log runs, metrics and artifacts, and compare them in a dashboard | Decides whether a run may be admitted: a pre-registered claim, independent validation subsets, a sealed holdout whose every opening is logged |
| DVC | Versions data and pipelines | Audits the split itself (near-duplicates, test overlap), freezes it as a write-once plan, and records what training actually read |
| Kaggle CLI | Uploads and lists submissions | Ties every submission to the runs and weights behind it, enforces quota and deadline, keeps an append-only ledger and locks it at the final pick |
| Claude Code competition plugins | Skills, commands and checks that keep an agent's contest work in order: leak-safe splits, experiment ledgers with paired tests against a baseline, scores written by the tool rather than the agent, submission limits, alarms when CV and leaderboard disagree | A claim with a pass threshold, written before the candidate is measured; a sealed holdout whose every opening needs a reason and counts at the final pick; receipts that show which subsets training read; the runs a data re-release invalidates |

## Where it has been used

- **2026 AIdea marine-debris detection.** This is the contest MLverify was designed from. The [postmortem](docs/postmortems/2026-08-aidea-marine-debris-detection.md) rebuilds our submission ledger from scratch, audits nineteen experiment lines against their pre-registrations, and ends with the design blueprint that became the command groups above.
- **RSNA knee abnormality detection (Kaggle, 2026).** DICOM multi-sequence studies, a 12-label macro AUC, and inference in an offline notebook. MLverify, then called vcp, ran this competition through its final day. [`projects/rsna-knee/`](projects/rsna-knee/) is the worked example, and its [RUNBOOK](projects/rsna-knee/RUNBOOK.md) records the real ids, commands and verdicts of the local baseline, failures included. The [postmortem](docs/postmortems/2026-10-rsna-knee-abnormality-detection.md) covers what was recorded, where the record broke, and which defects were fixed because of it.

## Status and roadmap

MLverify is at `1.0.0rc1`, the release candidate for 1.0.0. [CHANGELOG.md](CHANGELOG.md) says what each release changed.

- **1.0.0.** From 1.0.0 on, the artifact and ledger formats, the `VERDICT` fields, the `reason=` words, the exit code classes and the public Python API are a promise. The Python API is what training scripts and plugins import: `Session` and the data accessor, `ArtifactWriter`, and the `register_*` functions that `--plugin` modules call, listed name by name in [docs/reference/python-api.md](docs/reference/python-api.md). Changing any of them means a major version. A minor version may add fields, events, commands, `reason=` words and Python names. It may also add refusals of shortcuts, each under a new `reason=` word. An older MLverify may still fail to read records that a newer one wrote.
- **Coming from vcp.** MLverify was called vcp up to 0.18.0. The rename migrates nothing: records that vcp wrote are read as they are. Environment variables are now `MLVERIFY_*`; an old `VCP_*` variable without its new counterpart stops any command that reads it, with a hint. The default data root moved to `~/mlverify-data` (`C:/mlverify-data` on Windows), and an old `vcp-data` directory is never adopted silently. A training environment needs `mlverify` installed in place of `vcp`. `train run` passes the training command only the `MLVERIFY_*` names, so a training script that reads `VCP_SEED` or another `VCP_*` name itself has to switch; no command can check that for you. The Claude Code plugin is now `mlverify@mlverify`. The 1.0.0rc1 entry in the changelog has the full list.
- **After 1.0.** A Python API for notebooks, an accessor that reads selected rows from a dataset stored as one large array, an end-to-end synthetic plugin flow, and, in 2.0, tabular and text data with K-fold and time-series splits.

## Documentation

Most documents under `docs/` are in Traditional Chinese. The code, the CLI help, this README, [AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) and [CONTRIBUTING.md](CONTRIBUTING.md) are in English.

| Where | What |
|---|---|
| [docs/guides/MLVERIFY_VISUAL_GUIDE.md](docs/guides/MLVERIFY_VISUAL_GUIDE.md) | Six diagrams: the layers, the lifecycle, where evidence lives, reading a VERDICT, who decides what, a first run |
| [docs/reference/cli.md](docs/reference/cli.md) | Every command, option and worked flow |
| [docs/guides/AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) | The ten agent skills, when each fires, and how to delegate a contest |
| [docs/guides/DATASET_EVOLUTION_PROVENANCE.md](docs/guides/DATASET_EVOLUTION_PROVENANCE.md) | What to do when the organiser changes the data |
| [docs/guides/POSTGRESQL_PROVENANCE.md](docs/guides/POSTGRESQL_PROVENANCE.md) · [docs/benchmarks/](docs/benchmarks/) | The optional PostgreSQL index: how to run it, and the measurements behind its maintenance policy |
| [docs/postmortems/](docs/postmortems/) | The two contest write-ups: marine debris, where the design came from, and RSNA knee, a full contest run on the tool |
| [docs/superpowers/specs/](docs/superpowers/specs/) | Design documents for each command group and for the rules that cut across them |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, the rules the test suite enforces, how to send a change |

## Contributing

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) has the development setup and the conventions the review gates enforce. By participating you agree to the [Code of Conduct](CODE_OF_CONDUCT.md). Security reports go through [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
