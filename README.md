# MLverify

**English** · [繁體中文](README.zh-TW.md)

[PyPI](https://pypi.org/project/mlverify/) · [CI](https://github.com/eric20041027/mlverify/actions/workflows/ci.yml) · [Command reference](docs/reference/cli.md) · [Changelog](CHANGELOG.md) · Python 3.11+ · [MIT license](LICENSE)

MLverify is a command-line tool for auditable model evaluation in image-recognition competitions on Kaggle, AIdea and similar platforms. It manages the steps around training: it audits and splits the data, measures models, decides which candidate may be admitted, tracks submissions and backs up the evidence. Training itself stays in PyTorch, Ultralytics or any other framework.

MLverify is designed to be operated by a coding agent such as Claude Code or Codex, and works the same way when commands are typed by hand. Every command ends with a machine-readable verdict and refuses the shortcuts it can detect, such as a comparison registered after the candidate was measured or a sealed holdout read without a stated reason. Actions it cannot refuse are recorded in append-only ledgers, so every reported score can be traced to the readings behind it.

## Highlights

- **Agent-ready interface.** Every command ends with one `VERDICT` line and an exit code, and never prompts for input. `mlverify next` reads the records of a competition and prints the next permitted command. Ten skills, also distributed as a Claude Code plugin, document the rules for the agent.
- **Pre-registered comparisons.** The claim a candidate must satisfy is recorded before the candidate is measured. `mlverify eval judge` admits the candidate only if it clears the threshold on the required number of independent validation subsets (two by default), and every judgement is kept.
- **Sealed holdout.** Split plans are written once. Reading the sealed holdout requires a stated reason and is logged, and the number of openings is reported at final selection.
- **Training provenance.** Training that reads data through MLverify leaves a receipt listing the subsets it accessed, and each `mlverify train run` attempt snapshots the code it ran, uncommitted changes included.
- **Leakage audit.** `mlverify data audit` detects near-duplicate images and overlap between the training and test data before the split.
- **Dataset revisions.** When the organiser re-releases the data, `mlverify data diff` and `mlverify provenance stale` identify the runs the change invalidates.
- **Submission ledger.** Each upload is tied to the weights that produced it. Quota and deadline are enforced, and the final selection is locked.
- **Verifiable backups.** Backup manifests are generated from a result and verified file by file.

MLverify currently supports image data. Tabular and text data are planned for 2.0; see [Supported data and tasks](#supported-data-and-tasks).

## Contents

- [Installation](#installation)
- [Quick start](#quick-start)
- [Using MLverify with a coding agent](#using-mlverify-with-a-coding-agent)
- [How it works](#how-it-works)
- [Failure modes addressed](#failure-modes-addressed)
- [Supported data and tasks](#supported-data-and-tasks)
- [Command groups](#command-groups)
- [Scope](#scope)
- [Using MLverify in a competition](#using-mlverify-in-a-competition)
- [Related tools](#related-tools)
- [Background](#background)
- [Project status](#project-status)
- [Documentation](#documentation)

## Installation

MLverify requires Python 3.11 or newer.

```bash
pip install mlverify
```

Two optional extras add dependencies for specific features: `eval` for COCO mAP, mIoU and Dice, and `dicom` for the DICOM importer.

```bash
pip install "mlverify[eval,dicom]"
```

If only the command is needed, `uv tool install mlverify` also works.

## Quick start

The quick-start script builds a 240-image synthetic dataset in a temporary directory and runs the first half of a competition, from raw images to an admitted candidate. It downloads nothing else and takes one to two minutes.

```bash
curl -LO https://raw.githubusercontent.com/eric20041027/mlverify/v1.0.0rc2/examples/quickstart.py
python quickstart.py
```

On Windows PowerShell, use `curl.exe` instead of `curl`. Run the script with the Python environment that MLverify is installed in; the script invokes MLverify through that interpreter.

The script performs these steps:

1. Import, validate and split the data.
2. Record the predictions of two simulated models, a baseline and a candidate.
3. Measure the baseline.
4. **Pre-register** the claim that the candidate beats the baseline on accuracy.
5. Measure the candidate and **judge** the claim.
6. Wrap a training run, delete the project directory, and verify the code snapshot the run kept.
7. Ask `mlverify next` for the state of the competition.

Excerpt of the output:

```text
VERDICT cmd=data.split status=OK dataset=demo plan=fixed-v1 train=120 valA=60 valB=60 seed=42
VERDICT cmd=eval.preregister status=OK dataset=demo prereg=p1 candidate=candidate baseline=baseline metric=accuracy subsets=valA,valB …
valA  baseline=0.6833 candidate=0.8833 delta=0.2 t=2.98
valB  baseline=0.6833 candidate=0.9333 delta=0.25 t=4.01
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=PASS bases_positive=2 provenance=declared
VERDICT cmd=code.verify status=OK id=code-… files=1 kept=1
```

The claim on the second line is registered before the candidate is measured. The `verdict=PASS` on the fifth line admits the candidate.

### A failing comparison

Change `CANDIDATE_ACCURACY` in `quickstart.py` from `0.93` to `0.80` and run the script again:

```text
valA  baseline=0.6833 candidate=0.7333 delta=0.05 t=0.60
valB  baseline=0.6833 candidate=0.8 delta=0.1167 t=1.46
reason: bases_positive 0 < 2
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=FAIL bases_positive=0 provenance=declared
```

The candidate still scores higher than the baseline on both subsets, but the verdict is `FAIL`. The `t` column is the score difference divided by its standard error, which MLverify estimates by resampling the subset. The claim requires t ≥ 2.0 on both subsets. At 0.60 and 1.46, the observed gains cannot be distinguished from noise at that threshold.

### Running from source

Development uses [uv](https://docs.astral.sh/uv/), which installs Python 3.12, the version the repository is developed on, if it is not already available.

```bash
git clone https://github.com/eric20041027/mlverify && cd mlverify
uv sync
uv run python examples/quickstart.py
```

## Using MLverify with a coding agent

An agent operates MLverify through its commands: it runs a command, reads the `VERDICT` line and the exit code, and continues. Commands never wait for input.

`mlverify next` reports the state of a competition and the next permitted command:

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

This is the last step of the quick start, with the `next:` line shortened. The demo's training run `trained` has no registered claim, so the next permitted step is to register one before the run is measured. `next` writes nothing except its command log.

Ten skills document the rules for agents, for example: register a claim before measuring, do not open the holdout without a reason, and do not stage a candidate whose verdict was `FAIL`. They are distributed as a Claude Code plugin:

```bash
claude plugin marketplace add eric20041027/mlverify
claude plugin install mlverify@mlverify
```

After installation the skills are available in any project as `/mlverify:<skill>`; `/mlverify:mlverify-orientation` is the entry point. The agent's environment also needs the `mlverify` package. In this repository the same skills are in `.claude/skills/` for Claude Code and `.agents/skills/` for Codex. A local checkout can also serve as a marketplace (`claude plugin marketplace add C:/path/to/mlverify`). Because the plugin is installed as a copy, run `claude plugin update mlverify@mlverify` and restart after pulling changes.

[docs/guides/AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) lists each skill, when it applies, the mistakes it prevents, and a prompt for delegating a complete competition.

## How it works

### Command verdicts

Every command ends with one line in this format:

```text
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=PASS bases_positive=2 provenance=declared
```

| `status` | Exit code | Meaning |
|---|---|---|
| `OK` | 0 | The command completed. |
| `WARN` | 0 | The command completed, and reported something that needs attention. |
| `FAIL` | 1 | A check did not pass, MLverify refused the request, or a run, claim, file or dataset it was given does not exist (`not_found:`). |
| `ABORT` | 2 | The command could not complete: a lock timeout, a nearly full disk, a missing plugin or split plan, a name no registry knows (a metric, an importer), a split plan that does not fit the dataset, an anchor reading that no longer reproduces, or an unexpected exception. Two refusals of `data split` also end here: a plan id already in use, and grouping by an audit that was never run. |

Commands never ask questions. With `--json`, the result is written to stdout and the verdict to stderr, so a script or an agent can read both. A mistyped command or option is rejected before any command runs: MLverify prints the usage error, exits with code 2, and still ends with a `VERDICT` line (`cmd=usage status=ABORT`).

### Records

- **Write-once records.** Split plans, pre-registrations, fusion recipes and backup manifests are never edited. A change requires a new id, so existing evidence keeps its original meaning.
- **Append-only ledgers.** Readings, judgements and submissions are only ever appended.
- **Training provenance.** A training loop that reads data through MLverify's accessor leaves a receipt listing the subsets it accessed. Each `train run` attempt snapshots the source code it uses, and a training script that uses MLverify's `Session` also records which modules the process imported. A run that was only ingested, such as the two runs judged in the quick start, is marked `provenance=declared`: its training is taken on trust.
- **Authorizations.** `mlverify artifact authorize` records what a benchmark established, and the full job is refused if its dataset, ids, code, batch or model differ.

### Enforcement

MLverify refuses the shortcuts it can detect:

- a claim registered after the candidate's predictions were measured, under the candidate's run id or another one;
- a second judgement of the same readings with a different seed;
- reading a sealed subset without a stated reason;
- staging a candidate that has no passing verdict.

A claim is judged `INVALID` if, after it was registered, the same predictions are measured under another run id or a measured prediction file is replaced. Actions MLverify cannot refuse are recorded: every judgement, every opening of the holdout, every replaced file and every upload is kept in a ledger, and the scores used for decisions are read from those ledgers.

### Workflow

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

`mlverify next` checks a competition against seven gates:

1. The audit comes before a split that uses its groups.
2. A baseline reading comes before any candidate.
3. The claim comes before the candidate's first measurement.
4. `verdict=PASS` comes before a candidate is staged.
5. Stage and verify come before any upload.
6. A real upload comes before the sealed final selection.
7. A real result comes before its backup manifest.

The commands themselves refuse to break gates 1, 3, 4, 6 and 7, and an upload requires a staged submission. Gate 2 and the verify step of gate 5 are the order that `next` recommends.

Ensembles follow the same pattern. `mlverify fuse` records the recipe, and each member must pass its own claim comparing the ensemble with and without it. The full lifecycle, including every branch, is in [the visual guide](docs/guides/MLVERIFY_VISUAL_GUIDE.md) (in Chinese).

## Failure modes addressed

The safeguards follow from failures observed in real competitions; see [Background](#background).

| Failure mode | Safeguard |
|---|---|
| **Leakage.** Validation scores do not carry over to the private leaderboard because near-duplicate images span the split, test images overlap the training data, or the holdout has been inspected. | `mlverify data audit` flags near-duplicates and test overlap before the split. The split plan is written once and never edited. The holdout is sealed: reading it through MLverify requires a reason, is logged, and is counted at final selection. |
| **Selection bias.** A candidate appears to win because it was measured repeatedly until it did. | The claim is registered before the candidate is measured. `mlverify eval judge` admits the candidate only if it wins on as many independent validation subsets as the claim requires. Every judgement is appended, and the same readings cannot be judged again with another seed, so failed judgements remain on record after a later candidate passes. Ensemble members are admitted individually in the same way. |
| **Untracked submissions.** It is unclear which model produced a given submission, how much quota remains, or which submissions were selected as final. | Every submission is staged from a pair of runs and identified by the hash of its weights. Staging refuses a deadline that has passed and a candidate that was never admitted. A run whose claim failed, or that was measured and never judged, cannot be staged as a baseline instead; a baseline or a probe requires a written reason, which is kept in the ledger. Uploads count against the quota and are recorded in an append-only ledger. `mlverify submit final` selects from sealed readings and locks the ledger. |
| **Lost evidence.** A score cannot be reproduced later, and a collaborator or agent taking over cannot tell which data a model was trained on. | Every command leaves its evidence on disk. A backup manifest is generated from a result and verified copy by copy. When the organiser changes the data, `mlverify provenance stale` marks the runs the change invalidates. |

## Supported data and tasks

MLverify supports image competitions. The data model requires at least one image per dataset row and an image root on every dataset card. Tabular and text data, K-fold and time-series splits are planned for 2.0, because they change the dataset schema.

| Axis | Built in |
|---|---|
| Tasks | classification, multi-label, regression, detection, segmentation |
| Importers | image folder, image + CSV, CSV boxes, COCO, YOLO, DICOM (multi-sequence studies), JSONL |
| Exporters | COCO, YOLO |
| Metrics | accuracy, macro AUC, macro F1, log loss, COCO mAP, mIoU, Dice, RMSE, MAE |
| Fusers | WBF, mean, rank mean |

COCO mAP, mIoU and Dice require the `eval` extra, and the DICOM importer requires the `dicom` extra.

Twelve axes are registries: task, importer, exporter, decoder, split strategy, audit, converter, metric, σ_p method, fuser, output format and platform. Supporting a new kind adds a registry entry and leaves the schema and the CLI unchanged.

Competition-specific metrics, converters, fusers and output formats belong in the competition's own folder and are loaded with `--plugin <module>`, so MLverify itself contains no competition-specific code. MLverify imports the module the way Python would and, if Python cannot find it, looks once more in the current working directory. Run the command from the folder that contains the module or, for a dotted name such as `projects.my_contest.metrics`, from the folder that contains `projects`.

## Command groups

Each group covers one part of a competition and can be adopted independently.

| Group | Responsibility | Commands |
|---|---|---|
| `mlverify next` | Reads every record of a competition and prints the next permitted command. Writes nothing except its command log. | `next` |
| `mlverify data` | Dataset cards, canonical rows, split plans, entry audit, decode cache, dataset diffs | `import`, `validate`, `split`, `audit`, `export`, `materialize`, `diff` |
| `mlverify eval` | Readings, guardrails, pre-registration, verdicts | `ingest`, `measure`, `anchor`, `sigma`, `preregister`, `judge`, `status`, `report` |
| `mlverify fuse` | Ensemble recipes and member admission | `recipe`, `build`, `ablate` |
| `mlverify train` | Wraps any training command and records what it read and produced | `run`, `upload`, `status` |
| `mlverify submit` | Quota, deadline, candidate identity, final selection, lock | `init`, `stage`, `verify`, `upload`, `record`, `sync`, `final`, `select`, `status` |
| `mlverify backup` | Evidence manifests generated from a result, tiered push and verify | `manifest`, `push`, `verify`, `pull`, `status` |
| `mlverify code` | Snapshots of the code behind a run | `snapshot`, `verify`, `diff`, `export` |
| `mlverify artifact` | The immutable-artifact primitive the other groups are built on | `create`, `show`, `verify`, `lineage`, `authorize`, `status`, `clean` |
| `mlverify provenance` | Which runs a dataset change affects, kept in a derived index (SQLite by default, [PostgreSQL optional](docs/guides/POSTGRESQL_PROVENANCE.md)) | `rebuild`, `sync`, `ingest`, `impact`, `stale`, `explain`, `graph`, `verify-index` |
| `mlverify gc` | A disk inventory that lists large files and the records that refer to them. It never deletes. | `scan` |

Every option and worked example is in [docs/reference/cli.md](docs/reference/cli.md) (in Chinese).

## Scope

MLverify does not:

- **Train models.** Training commands run unchanged inside `mlverify train run`.
- **Provide dashboards, hyperparameter sweeps or AutoML.**
- **Improve leaderboard scores.** MLverify governs model selection and record keeping. It does not speed up training or submission.
- **Store credentials.** The Kaggle CLI, rclone and database connections are configured outside MLverify. MLverify refers to them by command, remote or service name and never reads their secrets.

## Using MLverify in a competition

1. **Install a single version.** Install a release in the environment that runs the commands, for example `pip install "mlverify==1.0.0rc2"`. A training environment needs MLverify only when the training script reads data through its accessor or `Session`; it then needs the same minor version, and `mlverify train run` refuses to start a training environment with a different one.
2. **Give the competition its own folder.** A typical folder holds `prepare.py` (converts the organiser's format to `samples.jsonl`), `train.py` and `predict.py`, a `metrics.py` with the official scorer when MLverify does not include it, and a `RUNBOOK.md` that records every real id, command and verdict, including failures. If the folder contains plugins, its name must be a valid Python module name such as `my_contest`.
3. **Follow the workflow above**, reading each verdict before the next command, or let `mlverify next` name the next command. [`projects/rsna-knee/`](projects/rsna-knee/) is a real competition folder, and its [RUNBOOK](projects/rsna-knee/RUNBOOK.md) shows such a record. Its code imports the package under its former name and runs only with the release that competition was pinned to.

When developing MLverify while a competition is in progress, pin the competition to a detached worktree at a release tag; `.claude/skills/mlverify-release-and-environments` has the commands.

## Related tools

MLverify is used alongside these tools.

| Tool | Purpose | What MLverify adds |
|---|---|---|
| MLflow, Weights & Biases | Log runs, metrics and artifacts, and compare them in a dashboard | Decides whether a run may be admitted: a pre-registered claim, independent validation subsets, and a sealed holdout whose every opening is logged |
| DVC | Versions data and pipelines | Audits the split itself (near-duplicates, test overlap), freezes it as a write-once plan, and records what training actually read |
| Kaggle CLI | Uploads and lists submissions | Ties every submission to the runs and weights behind it, enforces quota and deadline, and keeps an append-only ledger that is locked at final selection |
| Claude Code competition plugins | Skills, commands and checks that keep an agent's competition work in order: leak-safe splits, experiment ledgers with paired tests against a baseline, scores written by the tool rather than the agent, submission limits, alerts when CV and leaderboard disagree | A claim with a pass threshold, registered before the candidate is measured; a sealed holdout whose every opening requires a reason and is counted at final selection; receipts that show which subsets training read; the runs a data re-release invalidates |

## Background

MLverify originated in a postmortem of the 2026 AIdea marine-debris detection competition. The team's validation set predicted the public leaderboard well, but its relationship to the private leaderboard was never estimated, and the most questionable component of the final recipe was never tested outside that validation set. The private score fell by 0.0108, the largest drop among the 16 leading teams that could be matched between the last public snapshot and the final leaderboard. The first rules addressed those failures; the RSNA competition below added more.

MLverify has been used in two competitions:

- **AIdea marine-debris detection (2026).** The competition MLverify was designed from. The [postmortem](docs/postmortems/2026-08-aidea-marine-debris-detection.md) rebuilds the submission ledger from scratch, audits nineteen experiment lines against their pre-registrations, and ends with the design that became the command groups above.
- **RSNA knee abnormality detection (Kaggle, 2026).** DICOM multi-sequence studies, a 12-label macro AUC, and inference in an offline notebook. MLverify, then named vcp, was used for this competition through its final day. [`projects/rsna-knee/`](projects/rsna-knee/) is the worked example, and its [RUNBOOK](projects/rsna-knee/RUNBOOK.md) records the real ids, commands and verdicts of the local baseline, including failures. The [postmortem](docs/postmortems/2026-10-rsna-knee-abnormality-detection.md) covers what was recorded, where the record broke, and which defects were fixed as a result.

## Project status

MLverify is at `1.0.0rc2`, the second release candidate for 1.0.0. [CHANGELOG.md](CHANGELOG.md) describes the changes in each release.

### Stability

From 1.0.0, the artifact and ledger formats, the `VERDICT` fields, the `reason=` words, the exit code classes and the public Python API are stable, and changing any of them requires a major version. The public Python API is what training scripts and plugins import: `Session` and the data accessor, `ArtifactWriter`, and the `register_*` functions that `--plugin` modules call, listed in [docs/reference/python-api.md](docs/reference/python-api.md). A minor version may add fields, events, commands, `reason=` words and Python names, and may add refusals of shortcuts, each under a new `reason=` word. An older MLverify may fail to read records written by a newer one.

### Migrating from vcp

MLverify was named vcp up to 0.18.0. The rename migrates nothing: records written by vcp are read as they are.

- Environment variables are now `MLVERIFY_*`. An old `VCP_*` variable without its new counterpart stops any command that reads it, with a hint.
- The default data root is `~/mlverify-data` (`C:/mlverify-data` on Windows). An existing `vcp-data` directory is never adopted silently.
- A training environment needs `mlverify` installed in place of `vcp`. `train run` passes only the `MLVERIFY_*` names to the training command, so a training script that reads `VCP_SEED` or another `VCP_*` name must be updated; no command can check this.
- The Claude Code plugin is now `mlverify@mlverify`.

The 1.0.0rc1 entry in the changelog has the full list.

### Roadmap

After 1.0: a Python API for notebooks, an accessor that reads selected rows from a dataset stored as one large array, and an end-to-end synthetic plugin flow. In 2.0: tabular and text data, with K-fold and time-series splits.

## Documentation

Most documents under `docs/` are in Traditional Chinese. The code, the CLI help, this README, [AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) and [CONTRIBUTING.md](CONTRIBUTING.md) are in English.

| Document | Contents |
|---|---|
| [docs/guides/MLVERIFY_VISUAL_GUIDE.md](docs/guides/MLVERIFY_VISUAL_GUIDE.md) | Six diagrams: the layers, the lifecycle, where evidence lives, reading a verdict, who decides what, a first run |
| [docs/reference/cli.md](docs/reference/cli.md) | Every command, option and worked example |
| [docs/guides/AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) | The ten agent skills, when each applies, and how to delegate a competition |
| [docs/guides/DATASET_EVOLUTION_PROVENANCE.md](docs/guides/DATASET_EVOLUTION_PROVENANCE.md) | Handling a change to the organiser's data |
| [docs/guides/POSTGRESQL_PROVENANCE.md](docs/guides/POSTGRESQL_PROVENANCE.md) · [docs/benchmarks/](docs/benchmarks/) | The optional PostgreSQL index: operation, and the measurements behind its maintenance policy |
| [docs/postmortems/](docs/postmortems/) | The two competition postmortems: marine debris, the origin of the design, and RSNA knee, a full competition run with MLverify |
| [docs/superpowers/specs/](docs/superpowers/specs/) | Design documents for each command group and for the rules that span them |
| [CONTRIBUTING.md](CONTRIBUTING.md) | Development setup, the rules the test suite enforces, and how to submit a change |

## Contributing

Issues and pull requests are welcome. [CONTRIBUTING.md](CONTRIBUTING.md) describes the development setup and the conventions the review gates enforce. Participation is governed by the [Code of Conduct](CODE_OF_CONDUCT.md). Report security issues as described in [SECURITY.md](SECURITY.md).

## License

MIT. See [LICENSE](LICENSE).
