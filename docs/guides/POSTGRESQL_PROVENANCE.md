# PostgreSQL Adaptive Provenance 操作指南

## 權威與支援邊界

PostgreSQL backend 是 **optional**、**noncanonical**、可丟棄再建的 provenance index。canonical
authority 仍是 MLverify 的 YAML/JSONL、不可變 artifact、source audit 與 append-only ledger。PostgreSQL
只提供與 SQLite 相同 graph/status/query 語意及額外的 full、incremental、adaptive maintenance；它不是
證據來源，也沒有任意 graph mutation API。

未指定 `--backend` 時，一律維持 SQLite default：

```powershell
uv run mlverify provenance rebuild
uv run mlverify provenance ingest --artifact DIFF_ID
```

SQLite index 在 `<data_root>/indexes/provenance-<configs root id>.sqlite3`，每個 checkout 一份（0.13.0 起；
0.12 以前的 `provenance.sqlite3` 不再讀）。base install 不需要 PostgreSQL driver；只有
明確選 `--backend postgresql` 才 lazy 載入 optional dependency。

## 安裝與 libpq service

```powershell
uv sync --extra postgres
```

支援 PostgreSQL 17.x；repository 的可重現 integration image 固定為 `postgres:17.11-bookworm`。MLverify
只接受 libpq service 名稱；名稱必須符合 `[A-Za-z0-9_.-]{1,128}`。它沒有 host、port、database、role、
secret 或完整 connection URI 的 CLI flags。

在 operator 管理的 libpq service file 建立不含 secret 的 section，並讓 libpq 找到它：

```text
[<SERVICE>]
host=127.0.0.1
port=<PORT>
dbname=<DATABASE>
user=<ROLE>
```

若檔案不在 libpq 平台預設位置，只設定 `PGSERVICEFILE` 指到它。認證資料放在 operator 管理、權限受限
的 libpq passfile 或外部認證機制，必要時用 `PGPASSFILE` 指向 passfile；不要把內容放進 repo、命令、
artifact、benchmark output 或 MLverify log。MLverify 不讀這些檔案。命令可以指定：

```powershell
uv run mlverify provenance status --backend postgresql --pg-service <SERVICE>
```

省略 `--pg-service` 時，Psycopg 交由 libpq standard defaults 解決連線。一個 database 在 v1 只承載
一個 active MLverify provenance index，而且只服務一組（data root, configs root）：不同 data roots、同一個 data root
的不同 checkout（worktree）都各用自己的 database/service（0.13.0 起，VCP-044）。每個 generation 記下兩個
root；從別的 checkout 打開 → `root_mismatch:`（`index_root=`），`sync` 不會取代它，只有 `rebuild` 會取代並
WARN `replaced_root=`；0.13.0 以前建的 generation 沒記 root，`rebuild` 一次之前每個命令都 `root_mismatch:`。
`replaced_root=` 是被取代那一代的 configs root id，所以只有 data root 不同的接手會跟 `root=` 同一個 id（人類
訊息兩個路徑都印）；`rebuild --json` 與 `sync --json` 的 `result.replaced_roots` 在接手時是那一代的四個 root 鍵
（`configs_root_id`、`configs_root`、`data_root_id`、`data_root`；沒記 root 的舊 generation 是 `{}`），其他情況
是 null；`status --json` 也帶 active generation 的這四個鍵。正式 role 只需要自己
的 `mlverify_provenance` schema/tables 權限；benchmark/integration harness 另需建立 disposable database 的
權限。

## 命令與 flags

八個 `mlverify provenance` 命令都接受下列共用 flags：

- `--backend sqlite|postgresql`，預設 `sqlite`。
- `--pg-service <SERVICE>`，只可與 PostgreSQL 一起使用。
- `--data-root <PATH>`、`--configs-root <PATH>`。
- `--json`：result JSON 到 stdout，最後一行 `VERDICT` 到 stderr。

完整命令面如下；實際 help 是參數權威：

```powershell
uv run mlverify provenance rebuild --backend postgresql --pg-service <SERVICE>
uv run mlverify provenance sync --backend postgresql --pg-service <SERVICE>
uv run mlverify provenance ingest --artifact DIFF_ID --backend postgresql --pg-service <SERVICE> --strategy incremental
uv run mlverify provenance impact --dataset DATASET_OR_ENTITY --sample SAMPLE_ID --backend postgresql --pg-service <SERVICE>
uv run mlverify provenance stale --head DATASET_OR_ENTITY --backend postgresql --pg-service <SERVICE>
uv run mlverify provenance explain --entity type:id --backend postgresql --pg-service <SERVICE>
uv run mlverify provenance status --backend postgresql --pg-service <SERVICE>
uv run mlverify provenance verify-index --backend postgresql --pg-service <SERVICE>
```

`impact --sample` 可省略。只有 `ingest` 多兩個 flags：

- `--strategy incremental|full|auto`，預設 `incremental`。
- `--policy <ID>`，只允許 `--backend postgresql --strategy auto`。

SQLite 只支援預設 incremental request，不接受 full、auto 或 policy。PostgreSQL 的 selected strategy
可能是 `NO_OP`、`INCREMENTAL` 或 `FULL`：

- 明示 incremental/full 時，非零 semantic work 走指定演算法。
- auto 加 verified policy 時，用 frozen cost models 與信心帶決定：`預估 incremental + 帶寬_inc < 預估 full − 帶寬_full`
  才選 INCREMENTAL，否則 FULL。兩個 policy 的成本模型相同，只差帶寬；建議依 policy 版本：
  - **policy v2（建議，0.15.0 起）**：`--policy postgres-adaptive-v2-9f4e58346529`。帶寬依 `total_edges` 的數量級分層：
    1K 層 91 + 465 ms、10K 層 1,168 + 4,418 ms、100K 層 3,696 + 7,336 ms（spec
    `2026-10-09-vcp-postgres-adaptive-policy-v2-design.md` §13）。held-out v2（2026-10-18，新 seeds，與 v1 同場）通過
    正式 gate（p50 1.016、p95 0.958），超過 1.05 倍的場景 18/92（v1 37/92），1K 的 28 個場景全部選 INCREMENTAL；
    真實 RSNA r4→r5 選 INCREMENTAL（v1 選 FULL、慢 1.72 倍）。數字在 `docs/benchmarks/postgres-provenance-v2.md`。
  - v2 的限制（只影響速度，不影響結果）：分層只在 calibration 量過的範圍（約 1.3K–200K edges）可靠。比它大的圖用
    100K 層的帶，偏窄、可能偏向 INCREMENTAL；比它小的圖（例如幾百條 edges）用 1K 層的帶，偏寬約 10 倍、可能偏向
    FULL；兩個預估很接近時也會保守選 FULL（真實 RSNA r3→r4 差 0.4 s，選 FULL，慢 1.07 倍）。很小的圖直接用
    `--strategy incremental`。
  - **policy v1**（`postgres-adaptive-v1-9f4e58346529`，凍結，留給重現舊證據）：帶寬是固定的 2,286 + 5,057 ms，所以
    預估差距不到 7.3 s 的 transition 一律 FULL：約 1K entities 的小圖實測比 incremental 慢 2–4 倍，接近全量變更的
    transition 也會（真實 RSNA 8.8K entities、98.7% 變更 → FULL，慢 1.79 倍）。還在用 v1 時，這兩種情況請直接
    `--strategy incremental`（`docs/benchmarks/postgres-provenance-v1.md` §六方法正式結果、§Real RSNA six-method）。
  - 決策紀錄的 `policy_version` 欄位分辨 v1 與 v2，reason 字彙不變。
- auto 未加 policy 時，非零 semantic work 安全選 FULL，命令回 WARN。
- full rebuild 以新 generation 原子發布後刪除舊 generation，但 PostgreSQL 在 VACUUM 前不回收那些 dead
  tuples：重建後 relation/index 約為 incremental 維護的 2 倍，`status` 也變慢，直到 autovacuum 追上。
  mlverify 不在 rebuild 收尾自動 VACUUM（2026-10-09 裁決：它會改變 FULL 的量測成本）。想讓 `status` 立刻變快，
  rebuild 之後在同一個 service 上手動跑 `VACUUM (ANALYZE)`：它不鎖讀者，但幾乎不縮小檔案，所以 storage
  仍約 2 倍。不建議 `VACUUM FULL`：它鎖住整張表、擋住所有讀者。
- zero-event 不等於一定無工作；只有 verified dirty closure 也為零才是 semantic `NO_OP`。duplicate
  artifact 也以 no-op decision 留下 derived telemetry。

PostgreSQL `ingest` 的 human、JSON 與 `VERDICT` 會報 backend、requested/selected strategy、reason、
changed samples、dirty/total entities、dirty ratio、estimated costs、elapsed milliseconds、graph hash 與
policy version。它們不報 service、host、port、database、role、conninfo 或 driver exception text。

## 正常流程與 repair

1. 第一次連到乾淨 database 時執行 `rebuild`。它安裝固定 schema v1，從 canonical records 建新
   generation，核對 graph/status/head/canonical snapshot 後才原子切換 active pointer。
2. canonical run、reading、artifact 或 ledger 只有 append 時執行 `sync`。PostgreSQL v1 的 sync 是
   atomic full publication。
3. 新 `dataset_diff` artifact 用 `ingest --artifact ...`。writer transaction 先取得 advisory lock，
   commit 前重驗 diff、inputs、checkpoints 與 policy。
4. 查詢前後可用 `status`；重要決策前跑 `verify-index`，它與 canonical full replay 做 exact parity。

不要手改任何 backend。若 `status` WARN 或 `verify-index` FAIL：

- 先查 canonical evidence 是否遭刪改、ledger prefix 是否 drift、diff artifact 是否仍完整；不可用
  rebuild 掩蓋真正的 canonical corruption。
- canonical evidence 確認正確後，可對現有相容 schema 執行 `rebuild`，用全新 generation 修復衍生
  rows。
- schema marker/version 不相容時 MLverify 會 fail closed，不做 silent migration。保留必要調查資料後，
  由 operator 配一個乾淨 database，再執行 `rebuild`；MLverify 沒有 destructive drop/migrate command。
- 連線或 transaction 失敗不會留下 partial active generation、checkpoint、status 或 artifact rows。
- `root_mismatch:`：這個 database 屬於另一個 checkout（或還沒記 root）。給這個 checkout 自己的
  `--pg-service`；確定要接手時才 `rebuild`（WARN `replaced_root=`，原來的 checkout 之後要換 database）。

## Failure 與 redaction 語意

- optional Psycopg 缺席：只有 PostgreSQL 命令 FAIL，訊息指向 `uv sync --extra postgres`；SQLite
  import/commands 不受影響。
- 不支援的 backend/strategy、錯誤的 service name 或 policy 組合：固定 ValidationFailed，exit 1，
  final `VERDICT ... status=FAIL`。
- connection/schema/timeout/driver error：transaction rollback；輸出只保留固定 reason、backend 與經
  allowlist 的 SQLSTATE。raw exception 不會串進輸出。
- explicit policy missing、mutated 或不相容：在 maintenance 前 FAIL。auto 沒給 policy 才使用安全
  fallback，且命令為 WARN。
- missing/mutated canonical evidence、snapshot drift、checkpoint prefix drift：fail closed；不會部分發布。
- `--json` 不改 exit code 或狀態語意，stdout 只放結構化結果；所有敏感第三方文字在落地前 redact。

## Integration harness

普通 test suite 不會啟動 Docker。明確 opt-in 的 shared runner 從 repository 任意目錄執行：

```powershell
& tests/integration/postgres/run.ps1
```

它要求 Docker Compose v2 與 `uv`，使用 localhost-only PostgreSQL 17.11 container、ephemeral volume、
隨機 runtime credential、temporary protected service/pass files，執行 `pytest -m postgres`，並在
`finally` 清除 container、volume、files 和 process environment。它不顯示 Compose diagnostics。沒有
runtime 時固定 exit 1；直接跑未配置的 marked tests會明確 skip，skip 不是 PostgreSQL pass。

## Benchmark、calibration 與 held-out reproduction

這三個 experiment runners 有自己的 **separate opt-in preflight**，不是一般 MLverify command 或 libpq
defaults 的替代。執行 benchmark、calibration 或 held-out 前，operator 必須設定全部三個：
`MLVERIFY_TEST_PG_SERVICE`（disposable service name）、`PGSERVICEFILE` 與 `PGPASSFILE`；後兩者必須是
operator 建立、權限受限的 **absolute temporary file paths**。不要在命令列、repo、result JSON、log 或
本文件寫入其內容。這個 disposable service 必須允許 benchmark runner 建立 fresh databases，也就是有
`CREATE DATABASE` privilege；普通 MLverify/libpq CLI 仍可依自己的 service/default resolution 運作，不能假定
它已滿足此 experiment preflight。

六方法 scaled matrix 比較 canonical full、SQLite full/incremental、PostgreSQL full/incremental/adaptive：

```powershell
uv run python tests/performance/provenance/adaptive_benchmark.py `
  --entities 1000 10000 100000 `
  --ratios 0 0.001 0.01 0.05 0.10 0.25 0.50 0.90 1 `
  --seeds 20260913 20260914 `
  --output <NEW_RESULT_PATH>
```

1K/10K 每 scenario 固定 7 repetitions，100K 固定 3；不要用 `--repetitions` override 產生 normative
calibration/held-out evidence。每個 method/repetition 使用 fresh state；mutating EXPLAIN 在額外 state 的
explicit rollback transaction 內執行，不進 latency samples。

```powershell
uv run python tests/performance/provenance/calibrate_adaptive.py `
  --output docs/benchmarks/postgres-provenance-calibration-v1.json

uv run python tests/performance/provenance/evaluate_adaptive.py `
  --policy-from docs/benchmarks/postgres-provenance-calibration-v1.json `
  --output docs/benchmarks/postgres-provenance-heldout-v1.json
```

Calibration 只用 seeds `20260913/20260914` 的 fixed PostgreSQL methods，完整驗證 108 scenarios 後從
92 個 positive-change pairs fit nonnegative models；16 個 NO_OP scenarios仍屬 coverage/leakage evidence，
不進 fit。Held-out 只用 seeds `20261001/20261002`，在另一 process 驗 immutable policy，禁止 fit，並以
scenario ID/hash/workload hash 拒絕 leakage。兩個 output 都是 write-once；policy artifact 在 calibration
output 的 sibling `-artifacts` data root。

held-out v2 與 real v2 另外以 `--comparison-policy-from docs/benchmarks/postgres-provenance-calibration-v2.json`
指定凍結的 v1 作為同場比較，v2 的 policy 文件是
`docs/benchmarks/postgres-provenance-policy-v2.json`（計畫附錄 A）。

效能 gate 使用完整 matched held-out rows 的 raw maintenance samples：adaptive aggregate p50 不得比同
percentile 較佳 fixed method 慢超過 5%，p95 不得慢超過 10%；每個 scenario 的 canonical graph/hash、
status、heads 必須 100% parity。失敗結果仍保存並 exit 1，不可用 held-out refit。

本 repository 目前只有 offline contract/synthetic-fixture evidence。live PostgreSQL、完整 large-scale
matrix、calibration、held-out、policy identity 與 live RSNA six-method結果都尚未產生；證據表與待填欄位
見 `docs/benchmarks/postgres-provenance-v1.md`。
