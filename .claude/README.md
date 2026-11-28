# MLverify plugin for Claude Code

This folder is the Claude Code plugin `mlverify`. It holds ten skills that teach a coding agent how to run an image-recognition contest with the MLverify command-line tool: orientation, the contest lifecycle, day-one onboarding, the data layer, measurement and fusion admission, training, submission and backup, provenance and its graph, releases and environments, and adding registry entries.

The skills are instructions only. The CLI is a separate install:

```
pip install mlverify
claude plugin marketplace add eric20041027/Vision-contest-pipeline
claude plugin install mlverify@mlverify
```

## What the plugin runs, sends and fetches

The plugin contains skills and a manifest. It has no hooks, no MCP servers, no commands and no agents, so installing it runs nothing and sends nothing.

When a skill applies, it tells the agent to run commands that you install and configure yourself:

- `mlverify`, for every step of a contest
- `kaggle`, to download contest data
- `uv` or `pip`, to install MLverify and set up training environments
- `git` and `gh`, in the release skill, which tags a release, pushes the tag and creates the GitHub release

`mlverify` itself works on local files under your data root and configs root. It sends or fetches data only when you run one of these commands:

- `mlverify submit upload` and `mlverify submit sync` call the Kaggle CLI. Upload sends a submission file; both read the competition's submission list.
- `mlverify backup push`, `mlverify backup verify --dest`, `mlverify backup pull`, `mlverify train upload` and `mlverify train run --upload` call rclone to copy or check weights, ledgers, records and code snapshots at a destination you name.
- `mlverify provenance ... --backend postgresql` keeps an optional index in a PostgreSQL database named by a libpq service.

Kaggle, rclone and PostgreSQL are configured outside MLverify. MLverify passes them a command, remote or service name and never reads their credentials. It does not scan your training code for secrets: a key written into the code goes into the code snapshot and from there into the data root and any backup, so keep secrets in environment variables or credential files.

## More

- Full documentation: the repository [README](https://github.com/eric20041027/Vision-contest-pipeline#readme) and the [command reference](https://github.com/eric20041027/Vision-contest-pipeline/blob/main/docs/reference/cli.md)
- License: MIT, see [LICENSE](https://github.com/eric20041027/Vision-contest-pipeline/blob/main/LICENSE)
