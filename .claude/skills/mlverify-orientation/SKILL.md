---
name: mlverify-orientation
description: Use at the start of any session in the mlverify repository, or whenever an agent or person needs to understand what mlverify is, how its layers, ledgers, VERDICT contract and immutability rules fit together, where files live, which document is authoritative for a question, or which mlverify-* skill to load next.
---

# 三分鐘理解 mlverify

## 一句話
mlverify 管**流程、身分、證據與治理**：資料 → 切分 → 訓練 → 量測 → 融合 → 提交 → 備份，每一步留下可驗證、不可竄改的紀錄。模型、訓練迴圈、比賽格式都在 `projects/<contest>/`，`src/mlverify` 永遠不出現比賽名。

## 八層與它們留下的證據
| 層 | 命令群 | 留下什麼 |
|---|---|---|
| 資料 | `mlverify data import/validate/audit/split/lineage/export/materialize/diff/labels` | card + `samples.jsonl`、不可變 plan、export manifest、`source_audit`、`dataset_diff`、`label_set` |
| 量測 | `mlverify eval ingest/measure/anchor/sigma/preregister/judge/status/report` | run 預測檔、`readings.jsonl`、預登記（git）、`judgements.jsonl` |
| 融合 | `mlverify fuse recipe/build/ablate` | 配方（git）、`runs/fuse-<id>/fuse.json` |
| 訓練 | `mlverify train run/upload/status` | `run.yaml`、`train.yaml`、checkpoint sha、access receipt |
| 提交 | `mlverify submit init/stage/verify/upload/record/score/sync/final/select/lock/unlock/status/report`、`mlverify submit ledger adopt` | `submit.yaml`、`submissions.jsonl`（`ledger: shared` 時在 data root；`select --record` / `--none` 記平台上實際勾選的最終提交）、`stage.json` |
| 備份 | `mlverify backup manifest/push/verify/pull/status` | manifest（git）、`backup.log.jsonl` |
| 產物 | `mlverify artifact create/show/verify/lineage/status/relink/clean` | `artifacts/<kind>/<id>/manifest.json`（有它才是產物） |
| provenance | `mlverify provenance rebuild/sync/ingest/impact/stale/explain/graph/status/verify-index` | 可刪除的衍生索引（SQLite 預設；PostgreSQL optional）；`graph` 把它畫成 Mermaid 圖 |
| 盤點（不是第九層） | `mlverify gc scan` | `artifacts/gc_scan/<id>/`（`scan.json` + `items.jsonl`）；只列不刪，引用只讀正本、不讀 provenance 索引 |
| 程式碼（不是第九層，`src/mlverify/code`，0.18.0） | `mlverify code snapshot/verify/diff/export`、`mlverify artifact authorize`；`train run` 每個 attempt 自動做 | `artifacts/code_snapshot/code-<hex>/`（內容定址的原始碼快照）、`artifacts/code_trace/`（import 追蹤）、`artifacts/authorization/<id>/`（benchmark 綁正式 job）；VERDICT `code=` 是等級 `traced > snapshot > commit > declared`，`submit.yaml` 的 `require_code` 可以擋 |

## 三條鐵則與 VERDICT
1. 取時只用 `mlverify.core.time.utc_now()/stamp()`。
2. 每個命令以 `VERDICT cmd=… status=OK|WARN|FAIL|ABORT k=v…` 收尾：OK/WARN exit 0、FAIL 1（資料或行為不合格，沒動手）、ABORT 2（環境或程式）。`--json` 時 JSON 到 stdout、VERDICT 到 stderr。命令永不互動提問。
3. 核心 venv 只裝 mlverify；訓練框架各自 venv、editable 裝 mlverify；量測 venv 凍結後禁 install。

`judge status=OK` 只代表判決完成，準入看 `verdict=PASS|FAIL|INVALID`。`reason=` 以 `newer_format:` 開頭的 FAIL 表示紀錄有這一版不認得的欄位、事件或更高的 `schema_version`：較新的 mlverify 寫的（升級這一版）或被手改過，不要改紀錄去遷就舊版。integration 測試 `skipped` 不是 pass。

## 四種不可變等級
- **永不改**：`raw/<name>/`。
- **只增**：`readings/judgements/sigma/submissions/backup.log/history/prereg.log/supersession.jsonl`。
- **寫一次不改，要改就換 id**：plan、預登記、融合配方、backup manifest、每個 artifact 的檔案。
- **換寫留痕**：`run.yaml`、預測檔（`--replace` 舊 sha 進 `history.jsonl`）、`anchors.json`（先寫 `anchors.log.jsonl`）。

## 怎麼證明「做了」
文件與 RUNBOOK 是主張，不是證據。證據 = 該命令的 VERDICT + 磁碟上的產物 + 台帳列 + sha。例：「baseline 量過 valA/valB」要在 `mlverify eval report --dataset D` 看到該 run × valA、valB 的讀數列（或 `measure/D/readings.jsonl` 有列），不是 RUNBOOK 寫了就算。核對用唯讀命令：`next`、`eval status/report`、`train status`、`submit status/report`、`backup status`、`artifact status`、`provenance status`、`code verify/diff`。「這個 run 跑的是哪些程式碼」同樣看 VERDICT 的 `code=` 與 `artifacts/code_snapshot/`，不是 RUNBOOK 寫的 commit。

## 哪裡找答案（由權威到背景）
`uv run mlverify <group> <cmd> --help` → `docs/reference/cli.md` → `docs/guides/*` → `docs/superpowers/specs/*-design.md` → 對應 plan 的 `*-followups.md`（裁決與待辦）→ `docs/handover/HANDOVER.md`。比賽現況只看 `projects/<contest>/RUNBOOK.md` 與台帳。細節地圖在 [map.md](map.md)。

## 接下來讀哪個 skill
不確定現在該做什麼時，先跑 `mlverify next --dataset D`。

| 情境 | skill |
|---|---|
| 跑或接手一場比賽 | `mlverify-running-contests` |
| 新比賽 Day 1 | `mlverify-contest-onboarding` |
| 匯入 / 稽核 / 切分 / 匯出，或 data 命令的 WARN/FAIL | `mlverify-data-pipeline` |
| 預測 → 讀數 → 預登記 → 判決；融合準入 | `mlverify-eval-and-fuse` |
| 訓練包裝、checkpoint、程式碼快照與授權、提交、備份 | `mlverify-train-submit-backup` |
| 清磁碟：列出大檔、類別與誰引用它（`mlverify gc scan`） | `mlverify-train-submit-backup` |
| 資料集改版、provenance 索引、PostgreSQL、基準量測 | `mlverify-provenance` |
| 看 / 畫 / 交出比賽的 provenance 圖（lineage、哪些壞了或過期） | `mlverify-provenance-graph` |
| 發版、venv / worktree、訓練中能不能動 main、PR 慣例 | `mlverify-release-and-environments` |
| 新增匯入器 / 指標 / 融合器等登記項 | `mlverify-extend-registry` |
