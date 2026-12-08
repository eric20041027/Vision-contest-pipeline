# mlverify 地圖：檔案落點、文件與版本

## 兩個根目錄
- `MLVERIFY_DATA_ROOT`（預設 Windows `C:/mlverify-data`、Linux `~/mlverify-data`；比賽工作區常自帶 `<repo>/mlverify-data`）：
  `raw/<name>/`、`datasets/<name>/{samples.jsonl,raw_manifest.txt,cache/}`、`runs/<run>/`、`measure/<name>/`、
  `submit/<test>/<id>/`、`submit/<test>/submissions.jsonl`（`ledger: shared` 的台帳正本）、`locks/`（台帳鎖與 `code_snapshot-<id>.lock`，別刪）、`artifacts/<kind>/<id>/`、`indexes/provenance-<configs root id>.sqlite3`（provenance 索引，每個 checkout 一份）、`logs/`。不進 git。
- `MLVERIFY_CONFIGS_ROOT`（預設 repo 的 `configs/`）：`datasets/<name>/{dataset.yaml,splits/*.json,prereg/*.yaml,prereg.log.jsonl,fuse/*.yaml,submit.yaml,submissions.jsonl,backup/*.json,backup.log.jsonl}`。進 git（`submissions.jsonl` 只在 `ledger: configs` 時用）。
- 比賽膠水：`projects/<contest>/`（README / RUNBOOK / DESIGN、prepare.py、train.py、predict.py、metrics 模組、notebook 打包腳本、`requirements-*.txt`、專案 `.venv`）。

## `runs/<run>/`
`run.yaml`（身分、`trained_on`、`access` 收據、`source.weights_hash`）、`predictions/<subset>.jsonl`、`history.jsonl`、`train.yaml` + `train.log.jsonl` + `train/{config.N.json,env.N.json,git.N.patch,console.N.log}`（`env.N.json` 0.18.0 起多 `code` `distributions` `identity` 三段）、`fuse.json`（融合 run）。

## `measure/<name>/`
`readings.jsonl`、`judgements.jsonl`、`sigma.jsonl`（只增）；`anchors.json`（整份換寫，先寫 `anchors.log.jsonl`）。

## artifacts 的 kind
`access_receipt`（存取器收據）、`source_audit`（逐列 sha 索引）、`dataset_diff`（版本差異，`changes.jsonl` + `summary.json`）、`label_set`（`mlverify data labels` 驗過的訓練標籤集）、`evidence`（run 讀過的證據檔副本，`<run>-<name>-<sha12>`）、`provenance_policy`（adaptive policy）、`gc_scan`（`mlverify gc scan` 的稽核紀錄，`scan.json` + `items.jsonl`）、`code_snapshot`（`code-<16 hex>`，`snapshot.json` + `index.jsonl` + `files/`，內容定址的程式碼快照）、`code_trace`（`<run>-a<n>-t<seq>`，`trace.json`，子程序的 import 追蹤）、`authorization`（`authorization.json`，benchmark 綁正式 job，撤銷 = supersede）、比賽自訂 kind。目錄有 `spec.json` 沒 `manifest.json` = 半途；`failure.json` = 例外離開；`supersession.jsonl` 只增。

## 十二個登記表（加一種形態 = 加一個登記項）
任務 `register_task`、匯入器 `register_importer`、匯出器 `register_exporter`、解碼器 `register_decoder`、切分策略（函式）、稽核 `register_check`、轉換器 `register_converter`、指標 `register_metric`、σ_p 方法 `register_sigma_method`、融合器 `register_fuser`、輸出格式 `register_writer`、平台 `register_platform`；另有 provenance 的 `register_impact_policy`。比賽專屬的以 `--plugin projects.<contest>.<module>` 匯入登記。

## 文件
| 問題 | 讀 |
|---|---|
| 某命令的選項 | `--help`，其次 `docs/reference/cli.md` |
| 資料改版與索引語意 | `docs/guides/DATASET_EVOLUTION_PROVENANCE.md` |
| PostgreSQL 安裝、service、flags、修復 | `docs/guides/POSTGRESQL_PROVENANCE.md` |
| 圖解 | `docs/guides/MLVERIFY_VISUAL_GUIDE.md` |
| 某層為什麼這樣設計 | `docs/superpowers/specs/<date>-mlverify-<layer>-design.md` |
| 合併後的裁決與開放待辦 | `docs/superpowers/plans/*-followups.md` 最後一節 |
| 現況、程式碼地圖、陷阱 | `docs/handover/HANDOVER.md`；provenance 另有 `docs/handover/POSTGRESQL_ADAPTIVE_PROVENANCE_HANDOFF.md` |
| PostgreSQL 研究的證據與數字 | `docs/benchmarks/postgres-provenance-v1.md`（acceptance record）、`-report-v1.md`（十項總結）、`-course-brief-v1.md`（簡報素材） |
| 稽核發現與 wave 規劃 | `docs/audits/2026-09-11-vcp-improvement-audit.md` |
| 起點與教訓 | `docs/postmortems/2026-08-aidea-marine-debris-detection.md` |
| 版本規則與發版四步 | `CHANGELOG.md` 表頭 |

## 版本與 build string
`src/mlverify/__init__.py` 的 `__version__` 是唯一來源。產物用 `mlverify.core.build.build_string()` 寫 `X.Y.Z[rcN][+g<commit>[.dirty]]`（候選版帶 `rcN`，從 checkout 執行帶 `+g<commit>`，有未提交變更再加 `.dirty`）。`mlverify version` 印同一字串。GitHub 上的歷史在 2026-10 改寫過一次：改寫前寫下的 `+g<舊 hash>` 用 `docs/reference/commit-map-2026-10.tsv` 對到新 hash。MINOR = 產物／台帳內容或 CLI 契約改變；PATCH = 其餘。

## 歷史（看 CHANGELOG 才是權威）
0.2 資料層 → 0.3 量測 → 0.4 不可變產物（Wave 1a）→ 0.5 access receipt（1b-1）→ 0.6 source audit（1b-2）→ 0.7 dataset evolution provenance → 0.8 PostgreSQL adaptive provenance → 0.8.1 串流 replay、`python -m mlverify`、receipt nonce、開源門面 → 0.9.0 `mlverify provenance graph` 與 graph skill → 0.9.1 skill 打包成 Claude Code plugin `mlverify`（別的專案用 `/mlverify:<skill>`）、SQLite 索引保存 graph gaps（舊索引 rebuild 一次）→ 0.10.0 第二輪回報的五件（kernel 權重受檢、Kaggle 上傳回讀、配額不重算、多折同名 checkpoint、`MLVERIFY_ATTEMPT`）→ 0.11.0 run 的證據檔與標籤集（`--evidence` / `--labels`）、dirty 工作樹（`--require-clean`）→ 0.12.0 共用台帳（`ledger: shared`、`submit ledger adopt`、檔案鎖、上傳前同步）→ 0.13.0 provenance 索引每個 checkout 一份、備份清單的完整性與本機副本、Kaggle CLI 失敗時回讀（第三輪回報 VCP-044～047）→ 0.14.0 平台做完卻沒有分數的提交記成台帳事件 `errored`，`status` 不再當成 unscored、`final` 不選它（VCP-048）→ 0.15.0 PostgreSQL adaptive provenance 的 policy v2 → 0.15.1 平台 CLI 印在列表前的警告行不再讓 `submit sync` 失敗 → 0.16.0 最終選取的記錄與核對（台帳事件 `selected`、`mlverify submit select --record`、`selection_warn_hours`、`status` 的 `selection=`，核對只在 `board_rule: best`）、`sync` / `upload` 的 `cli_warnings=`、`train run` 的磁碟檢查（`--min-free-gib`、`low_disk:` / `disk_full:`）與 `train status` 的 `tmp=`、yaml 重寫改成原子替換 → 0.17.0 選取的兩個缺口（`select --none` 記什麼都沒勾、`<id>@<ref>` 指同一個 id 重傳過的某一發、`foreign:<ref>` 讀取時解析、`selection=unticked`）、失敗的 `sync` 與上傳前同步也帶 `cli_warnings=`、磁碟盤點 `mlverify gc scan`（只列不刪，寫 `gc_scan` 產物）→ 0.18.0 Wave 1c 的程式碼快照與產物授權（VCP-004/006）：`train run` 每個 attempt 做程式碼快照並追蹤 import、程式碼等級 `traced > snapshot > commit > declared`、`mlverify code snapshot|verify|diff|export`、`mlverify artifact authorize` 與 `--authorization`、`submit.yaml` 的 `require_code`（舊 mlverify 讀不動新紀錄，整個 data root 與每個訓練 venv 先升級；每個 checkout `provenance rebuild` 一次）。`1.0.0` 在 Wave 1（1a、1b、1c）全部落地之後，1c 已隨 0.18.0 落地。
