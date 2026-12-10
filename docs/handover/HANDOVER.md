# mlverify 交接文件（2026-11-09 更新）

給接手開發的人或代理（Codex）。讀完這份就能不靠對話紀錄繼續做。搭配根目錄的 `AGENTS.md` / `CLAUDE.md`（機械鐵則與常用命令）、`README.md`（每層的命令表）。

## 1. 這是什麼

`mlverify`（1.0 之前叫 `vcp`，vision contest pipeline；歷史文件與舊紀錄保留舊名字）：給 Kaggle / 台灣視覺比賽用的通用框架，八層全部交付（六個子專案 + 不可變產物 + provenance）：

| 子專案 | 層 | 套件 | CLI 群 |
|---|---|---|---|
| 0 / 1 | 骨架 + 資料層 | `src/mlverify/core`、`src/mlverify/data` | `mlverify data import\|validate\|split\|lineage\|export\|audit\|materialize` |
| 2 | 量測層 | `src/mlverify/measure` | `mlverify eval ingest\|measure\|anchor\|preregister\|judge\|sigma\|status\|report` |
| 4 | 融合層 | `src/mlverify/fuse` | `mlverify fuse recipe\|build\|ablate` |
| 3 | 訓練層 | `src/mlverify/train` | `mlverify train run\|upload\|status` |
| 5 | 提交治理 | `src/mlverify/submit` | `mlverify submit` ×14（init/stage/verify/upload/record/score/sync/final/select/lock/unlock/status/report/ledger adopt） |
| 6 | 備份審計 | `src/mlverify/backup` | `mlverify backup manifest\|push\|verify\|pull\|status` |
| 7 | Dataset evolution provenance | `src/mlverify/provenance` | `mlverify data diff`、`mlverify provenance rebuild\|sync\|ingest\|impact\|stale\|explain\|status\|verify-index` |
| 稽核 Wave 1a/1b | 不可變產物、access receipt、source audit | `src/mlverify/artifact`、`src/mlverify/data/access`、`src/mlverify/data/source_audit.py` | `mlverify artifact create\|show\|verify\|lineage\|status\|relink\|clean`；收據與稽核由 export / train / validate 自動留下 |
| 0.17.0 | 磁碟盤點（只列不刪） | `src/mlverify/gc` | `mlverify gc scan` |
| 1.0.0rc2 | rc 期間的修正：Windows 找外部程式時不找目前資料夾、給人看的分數行四位有效數字 | `src/mlverify/core/proc.py`（`resolve_program`）、`src/mlverify/cli_eval.py` | 見 `CHANGELOG.md` 的 1.0.0rc2 條目 |
| 1.0.0rc1 | 改名 MLverify、1.0 凍結前的契約項、`next`、Python 3.11、PyPI 發行 | `src/mlverify/gates`、`src/mlverify/core/legacy.py`、`scripts/check_dist.py`、`scripts/rename_to_mlverify.py`、`.github/workflows/publish.yml` | `mlverify next`；命令列被拒絕時的 `VERDICT cmd=usage`；見 `CHANGELOG.md` 的 1.0.0rc1 條目 |
| 0.18.0 | 稽核 Wave 1c：程式碼快照、import 追蹤、產物授權 | `src/mlverify/code`、`src/mlverify/train/coderun.py`、`src/mlverify/train/authorize.py`、`src/mlverify/artifact/authorization.py` | `mlverify code snapshot\|verify\|diff\|export`、`mlverify artifact authorize`；`train run --code-root --authorization` |

起點是賽後報告 `docs/postmortems/2026-08-aidea-marine-debris-detection.md`（§9 藍圖）：public→private 掉分的根因是「只在一個儀器上驗證」「元件準入不一致」「σ_p 太晚估」；框架把這些變成機制（≥2 個互斥驗證集 + 1 個 sealed holdout、護欄先於讀數、預登記 t 門檻、元件準入需 ≥2 個基底、台帳與上傳原子、UTC 時戳）。

## 2. 現況

- 分支：`main` = `origin/main`（GitHub `eric20041027/mlverify`；2026-12-08 由 `Vision-contest-pipeline` 改名，舊網址會轉址，本機的目錄與既有 worktree 的名字沒有改）。Codex 的 `codex/dataset-evolution-provenance`（0.7.0）與 `codex/postgresql-adaptive-provenance`（0.8.0）已各以一個 PR 合併，tag 打在合併 commit。Codex 的 PR #21（SQLite 索引保存 graph gaps）2026-09-23 合併，隨 0.9.1 發出：0.9.0 以前建的 SQLite 索引讀取時 FAIL `mismatch: graph_gaps metadata; rebuild required`，每個 data root `rebuild` 一次（RSNA 的索引也是）。
- 版本：`1.0.0rc2`（tag `v1.0.0rc2`，2026-12-10，1.0.0 的第二個候選版：Windows 找外部程式時不找目前資料夾、`eval judge` 與 `eval report` 給人看的分數行四位有效數字、PyPI 的新套件描述；PR #89、#92 與發版 PR；發版前的資安掃描與這台機器的設定記在 `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 的 W9 一節，到 `1.0.0` 的步驟在 `docs/superpowers/plans/2026-12-10-mlverify-1-0-0-release.md`）；`1.0.0rc1`（tag `v1.0.0rc1`，2026-12-08，1.0.0 的候選版：專案改名 MLverify、1.0 凍結前的契約項與格式項、`mlverify next`、Python 3.11 到 3.14、PyPI 發行；PR #73–#87（#86 是發版 commit，#87 是發版前資安掃描的修正）；tag 打在 #87 的合併 commit `c39825b`，2026-12-09（UTC）上傳到 PyPI，同一天建了 GitHub Release（pre-release）；上傳的經過與之後到 `1.0.0` 的步驟在 `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 的 W9 一節）；`0.18.0`（tag `v0.18.0`，2026-11-09，MINOR：稽核 Wave 1c（VCP-004 / VCP-006）——程式碼快照（`code_snapshot`）、import 追蹤（`code_trace`）、產物授權（`authorization`）三種新產物；`mlverify code snapshot|verify|diff|export`、`mlverify artifact authorize`、`train run --code-root --authorization`、`eval ingest --code`、`submit stage --code`、`submit.yaml` 的 `require_code`；程式碼等級 `traced > snapshot > commit > declared`（讀取時算）；備份的四個新 role、provenance 的 `code_grade`（只在高於 `declared` 時寫）；PROBE 提前到第一次寫入前；`mlverify.core.build` 不受 `GIT_DIR` 影響；新紀錄舊 mlverify（0.17 以前）讀不動：讀同一個 data root 的每個 checkout 與每個訓練 venv 先升到 0.18，再跑第一個 0.18 的 `train run`，每個 checkout `mlverify provenance rebuild` 一次；PR #69，spec `docs/superpowers/specs/2026-10-31-vcp-wave1c-code-snapshot-and-authorization-design.md`，後記 `docs/superpowers/plans/2026-11-03-vcp-wave1c-followups.md`）；`0.17.0`（tag `v0.17.0`，2026-11-02，MINOR：0.16.0 留下的四件——`mlverify submit select --none`（台帳寫 `chosen: []`，狀態 `selection=unticked`）、`--record <id>@<ref>`（同一個 id 重傳過時指其中一發）與讀取時解析 `foreign:<ref>`、失敗的 `sync` 與上傳前同步的 `sync_failed:` 也帶 `cli_warnings=`；新命令 `mlverify gc scan`（磁碟盤點，只列不刪，寫 `gc_scan` 產物，只讀正本、不讀 provenance 索引）；另有兩項 PATCH：其他只增 jsonl 的整列 append（#63，Windows 上每日 log 改成 LF）與 `train status` 的 `.tmp` 掃描不進連結、讀不了的目錄只略過（#64）；0.16.0 讀到空的 `chosen` 會 FAIL，第一次 `--none` 之前讀寫同一份台帳的都先升級；PR #63–#65）；`0.16.0`（tag `v0.16.0`，2026-11-01，MINOR：RSNA 收尾的三件——提交台帳新事件 `selected` 與 `mlverify submit select`（人在平台上勾的最終提交，`status` 的 `selection=` 核對數量、截止與 `final`）、`sync` 與 `upload` 的 `cli_warnings=`、`train run` 的可用空間檢查（`--min-free-gib`，`low_disk:` / `disk_full:`）與 `train status` 的 `tmp=`；另有 yaml 的原子替換、`train.log.jsonl` 不留半列、provenance 狀態計算的效能修正 #56；0.15.1 以前的 mlverify 讀到 `selected` 列會 FAIL，讀寫同一份台帳的都先升級；PR #58、#61）；`0.15.1`（tag `v0.15.1`，2026-10-24，PATCH：Kaggle CLI 的版本警告行不再讓讀提交列表失敗——只略過答案前面的 `Warning:` 與空白行，經 redact 寫進 log；PR #52）；`0.15.0`（tag `v0.15.0`，2026-10-10，MINOR：PostgreSQL adaptive policy v2——`postgres-adaptive-v2-9f4e58346529`，以依 `total_edges` 數量級分層的信心帶取代 v1 固定 7.3 秒的帶；預先登記的候選帶比較；held-out v2 與 real v2 讓凍結的 v1 同場比較，量測前檢查 policy 配對與環境；量測待計畫附錄 A；PR #39）；`0.14.0`（tag `v0.14.0`，2026-10-09，MINOR：VCP-048——平台做完卻沒有分數的提交（Kaggle code submission 隱藏重跑出錯）寫成台帳新事件 `errored`；`sync` 的 `errored=`（寫入時 WARN）、`status` 的 `errored=`（不 WARN）、`final` 的 `why=errored`；0.13.0 以前的 mlverify 讀到 `errored` 列會 FAIL，讀寫同一份台帳的都先升級；PR #37）；`0.13.0`（tag `v0.13.0`，2026-10-05，MINOR：第三輪回報的 VCP-044～047——provenance 索引每個 checkout 一份並記下 root（`root_mismatch:`）、備份清單的完整性（`manifest_incomplete`）、本機 `remote_copy` 跟著 tier 3 推到目的地（`local_copies=`）、Kaggle CLI 失敗時回讀（`upload_failed:` / `upload_unconfirmed:`）與列表逾時；文件同步；PR #35）；`0.12.0`（tag `v0.12.0`，2026-09-29，MINOR：VCP-038 第 2–4 段與 VCP-014——共用台帳正本（`ledger: shared`、`mlverify submit ledger adopt`）、寫入命令的檔案鎖、上傳前同步、PENDING 綁定、同 id 重傳要 `--force`；PR #33）；`0.11.0`（tag `v0.11.0`，2026-09-28，MINOR：RSNA 第二輪回報的 VCP-040 + 042——run 讀的證據檔與標籤集（`mlverify data labels`、`train run --evidence / --labels`、`Session.attach_evidence / attach_labels`、`eval ingest --evidence / --labels`）——與 VCP-041——dirty 工作樹（`--require-clean`、`modified=` WARN、`train/git.<n>.patch`、`git_changed=`）；PR #30、#31）；`0.10.0`（tag `v0.10.0`，2026-09-25，MINOR：RSNA 第二輪回報的五件——kernel 權重必須是被判決的那組、Kaggle 上傳回讀確認、同一發不再被 uploaded 與 foreign 各算一次、多折同名 checkpoint 的備份與上傳、子程序的 `MLVERIFY_ATTEMPT`；PR #24–#28）；`0.9.1`（tag `v0.9.1`，2026-09-24，PATCH：skill 打包成 Claude Code plugin `mlverify`、帶上 PR #21）；`0.9.0`（tag `v0.9.0`，2026-09-23，MINOR：`mlverify provenance graph` 把索引畫成 Mermaid 圖，加 skill `mlverify-provenance-graph`）；`0.8.1`（tag `v0.8.1`，2026-09-21，PATCH：串流 replay、`python -m mlverify`、receipt nonce 加寬、開源門面；五份 provenance 證據齊全後、RSNA 訓練開跑前發）；`0.8.0`（tag `v0.8.0`）= PostgreSQL Adaptive Provenance：未給 `--backend` 仍是 SQLite，PostgreSQL 是 optional、noncanonical、可重建的 derived index；`0.7.0`（tag `v0.7.0`）= Dataset Evolution 與 Incremental Impact Provenance；`0.6.0`（tag `v0.6.0`）= 稽核 Wave 1b-2 source audit；`0.5.0` = Wave 1b-1；`0.4.0` = Wave 1a；規則與發版步驟在 `CHANGELOG.md` 表頭。下一步：rc 期間只修回報的問題（修正發下一個 rc），`1.0.0` 預定 2027-01-05，程式與最後一個 rc 相同（`docs/superpowers/plans/2026-12-10-mlverify-1-0-0-release.md` 的 D 部分）；provenance 的開放項在 PostgreSQL 後記最後一節（EXPLAIN、Linux live、1M；full rebuild 後的 VACUUM 已裁決：不加，寫進操作指南）。
- 測試：`uv run pytest --cov=mlverify` 在 1.0.0rc2 = 4468 passed / 127 skipped，覆蓋率 96.39%（WSL 的 Ubuntu 26.04、Python 3.14.4，與 CI 的 ubuntu 同一版；1.0.0rc1 是 4459 / 120 / 96.41%，CI 的 ubuntu、Python 3.14；0.18.0 是 3784 / 97 / 96.31%，0.17.0 是 2958 / 90 / 95.92%，0.16.0 是 2549 / 85 / 95.69%，0.15.1 是 2320 / 85 / 95.50%，0.15.0 是 2199 / 76 / 95.48%，0.14.0 是 2085 / 76 / 95.45%，0.13.0 是 2044 / 76 / 95.43%，0.12.0 是 1924 / 76 / 95.35%，0.11.0 是 1830 / 76 / 95.27%，0.10.0 是 1748 / 76 / 95.07%，0.9.1 是 1685 / 76 / 95.03%，0.9.0 是 1677 / 76 / 95.01%，0.8.1 是 1612 / 76 / 94.85%；PostgreSQL 整合案例未配置 service 時 skip；CI 的 ubuntu `postgres` job 有 Docker Compose 的 17.11）。核心環境不裝 torch，project checkpoint 測試在獨立訓練 venv 另跑；ruff 另明列新增 project Python 檔。
- 真資料（本機 `C:/vcp-data`）：RSNA Knee 200-study 子集已匯入為 dataset `rsna-knee`，另有 3-study `rsna-knee-test`；`uv run pytest tests/integration -o addopts="" -q -m realdata` 收 15 個唯讀測試，其中 `test_artifact_status`、`test_access_receipts`、`test_audited_access` 是之後加的，還沒有在真資料上跑過的紀錄（跑過就把數字補在這裡）；有紀錄的最後一次是 2026-09-07 的另外 12 個：9 passed / 3 skipped（marine-debris 未匯入）。
- 環境：Windows 11、`uv` 管 Python 3.12、typer 0.27。本次實查 `uv tool list` 為空，Kaggle 改用 `uvx --from kaggle==2.2.4 kaggle`（profile 已設定，可讀自己的 notebooks）；rclone 1.75.1 官方 portable binary 與 PATH 用法見 RSNA RUNBOOK §9，實測 `rclone_conf=absent`。RSNA 比賽在獨立工作區 `C:/Users/smallfire123123/Desktop/RSNA_Knee_Abnormality_Detection`（自己的 `mlverify-data`、`configs`、`projects/rsna-knee`、核心 venv 與訓練 venv），兩個 venv 自 2026-09-21 起 editable 指向釘在 tag `v0.8.1` 的 detached worktree `Vision-contest-pipeline-v081-rsna`（規則見 `mlverify-release-and-environments` skill）；repo 內的 `projects/rsna-knee/.venv` 仍指 main，是開發用。torch 2.11.0+cu128。套件支援 Python 3.11 以上（`requires-python = ">=3.11"`，不設上限）；開發與 lock 的預設仍是 3.12（`.python-version`），CI 測 3.11 到 3.14。
- Skills：`.claude/skills/` 十個（`mlverify-orientation` 入口 + 九個；`mlverify-provenance-graph` 是 0.9.0 加的），鏡射到 `.agents/skills/`（`test_skills_plugin` 擋兩邊不一致）；`.claude/` 也是 Claude Code plugin `mlverify`，別的專案以 `/mlverify:<skill>` 呼叫，安裝方式在 `docs/guides/AGENT_SKILLS.md`；路由與時機在 README「Working with an agent」一節與 CLAUDE.md / AGENTS.md 的「文件」。

## 3. 程式碼地圖

```
src/mlverify/core      time（唯一時鐘）errors（VERDICT 狀態）log（VERDICT 行 / jsonl log）paths（DatasetPaths、path_id）
                  hashing config（YAML ↔ pydantic、is_true）proc（子程序 runner + redact、timed_runner）atomic（write_once、append_whole_line）
                  lock（跨程序檔案鎖）build（build string）
src/mlverify/data      schema tasks（任務登記表）dataset split（plan、assert_plan_matches）lineage
                  importers/ exporters/ audit/ materialize/ dicomio access/（DatasetAccess 與收據）source_audit
                  labels（label_set）evidence evidence_ref（run 讀過的證據）
src/mlverify/measure   schema runs（run.yaml、FUSE_FRAMEWORK）predictions converters/ metrics/ masks ingest
                  measure（護欄 → 讀數）anchors ledger（三個台帳檔名）prereg judge sigma stats report plugins
                  provenance（receipt > export > declared）
src/mlverify/fuse      schema recipes（配方進 git）fusers/（wbf/mean/rank_mean）members build（fuse.json）ablate
src/mlverify/train     schema records（train.yaml + train.log.jsonl）env gitstate（dirty 工作樹）checkpoints upload
                  attach（--evidence / --labels）disk（可用空間與磁碟滿的判斷）run session reader status
                  coderun（0.18.0：root 規劃、掃描、寫快照、結束比對、WARN 行；run.py 只加呼叫與欄位）
                  authorize（0.18.0：run 依據的 claims 與 train 字彙；產物層不 import 它）
src/mlverify/submit    schema profile（submit.yaml）ledger（submissions.jsonl）location（台帳位置與交易）adopt
                  timewin guards pairing matching kernel gate
                  writers/（scores_csv/coco_results/csv_boxes）platforms/（manual/kaggle）stage actions sync final
                  select（最終選取的記錄、條目解析與核對）report
src/mlverify/backup    schema ledger manifest completeness（清單完整性）evidence（證據圖、可替換的記錄端）dest（本機 / rclone）
                  push verify pull status
src/mlverify/gc        references（從正本收集引用：backup 的走法換上不雜湊的記錄端）layout（類別與單位）
                  scan（走根、合併項目、找複本）record（gc_scan 產物）
src/mlverify/code      （0.18.0）rules（規則 v1）scan（記憶體內掃一個 root）roots（root 規劃、editable）generated（生成程式碼登記表）
                  snapshot（code_snapshot 產物：身分、鎖、重用、check_snapshot）trace（子程序的 import 追蹤與分類）
                  grade（程式碼等級，讀取時算）process（snapshot_inputs、check_imports：產物 job 的同程序追蹤）
                  diff bundle（export 與 verify --dir）schema（CodeSection、EnvIdentity、CodeGrade）
src/mlverify/artifact  schema（pydantic 模型、check_file_name）ledger（supersession.jsonl 讀寫）store（load/reuse/verify）
                  writer（ArtifactWriter：claim/write/commit）lineage（chain/successors/head/forks）clean（scan/clean）
                  authorization（0.18.0：authorize、consume、claims 字彙）
src/mlverify/provenance schema/policy/diff（dataset_diff artifact）graph/views（full oracle）roots（索引服務的 root）
                  backend（SQLite adapter / optional PostgreSQL）postgres + postgres_schema（v1 normalized derived index）
                  strategy（immutable adaptive policy）index（SQLite cache）render + render_mermaid（provenance graph）
src/mlverify/cli*.py   每層一個 typer app（含 cli_artifact.py 的 `mlverify artifact` 群：create/show/verify/lineage/status/
                  relink/clean/authorize；cli_code.py 的 `mlverify code` 群）；cli_common.run_command 統一 VERDICT / exit code / --json / context
projects/rsna-knee  prepare/train/predict/bundle CLI、rsna_knee 共用轉換與模型、RUNBOOK；比賽程式只在這裡
tests/            unit/<layer>、integration（真資料）、performance/、helpers.py、submit_fixtures.py、backup_fixtures.py
configs/          datasets/<name>/（dataset.yaml、splits/、prereg/、fuse/、submit.yaml、backup/…）進 git
```

Dataset provenance 的操作、修復、status 語意與基準命令見
`docs/guides/DATASET_EVOLUTION_PROVENANCE.md`；設計與執行計畫為
`docs/superpowers/specs/2026-09-13-vcp-dataset-evolution-provenance-design.md` 與
`docs/superpowers/plans/2026-09-13-vcp-plan11-dataset-evolution-provenance.md`。真實驗證只在 temporary
metadata copy 寫 diff/index，live RSNA roots 僅讀取。
完整實作範圍、review 修正、驗證數字與下一位 agent 的接手清單見
`docs/handover/DATASET_EVOLUTION_PROVENANCE_HANDOFF.md`。

PostgreSQL provenance 的 optional install、libpq service 安全設定、all flags、repair、opt-in harness 與
benchmark/calibration/held-out命令見 `docs/guides/POSTGRESQL_PROVENANCE.md`；pending evidence record 見
`docs/benchmarks/postgres-provenance-v1.md`，完整實作/交接界線見
`docs/handover/POSTGRESQL_ADAPTIVE_PROVENANCE_HANDOFF.md`。本機自 2026-09-14 起有原生 PostgreSQL 17.11
（使用者排程工作 `VCP-PostgreSQL-17.11`、只聽 `127.0.0.1:55432`、service `vcp-pg17-evidence`；佈建紀錄在
`C:/vcp-data/services/postgresql-17.11-vcp/`，憑證檔只能以路徑指給 `PGSERVICEFILE` / `PGPASSFILE`，不讀
不抄）；live integration v3 PASS 51/51、正式 calibration v2（policy `postgres-adaptive-v1-9f4e58346529`）與正式
six-method v1（2026-09-18，1K–100K，648 列全 ok、parity 648/648、無交會點；adaptive 在 1K 因絕對 RMSE 信心帶
全部落入 FULL，見 Plan 12 後記 §5）與正式 held-out v1（2026-09-20，seeds 20261001/20261002，324 列全 ok、
overlap 0，aggregate gate PASS p50 1.018 / p95 1.017，every-scenario diagnostic 在 1K FAIL）與 real RSNA six-method
（2026-09-20，3 個真實 transition、18 列全 ok、parity 18/18；adaptive 在 98.7% 變更的 8.8K 圖上選錯 FULL）都已保存，
acceptance 表已無空格（calibration v1 與 1M memory gate v2–v4 被 RAM 護欄中止的紀錄保留）。

十二個變異軸都是登記表（任務、匯入器、匯出器、解碼器、切分策略、稽核、轉換器、指標、σ_p 方法、融合器、輸出格式、平台）：加一種形態 = 加一個登記項，不改 schema、不改 CLI；比賽自己的指標 / 格式用 `--plugin projects.<contest>.metrics`。

## 4. 鐵則與慣例（違反即審查 FAIL）

1. 取時只用 `mlverify.core.time.utc_now()/stamp()/parse_stamp()`（ruff TID251 擋其他時鐘）。
2. 每個 CLI 命令以 `VERDICT cmd=<group>.<name> status=OK|WARN|FAIL|ABORT k=v…` 收尾；exit 0/0/1/2；`--json` 時 JSON 到 stdout、VERDICT 到 stderr；永不互動提問；不用 Click 層的參數驗證（`min=` 之類）——範圍檢查在函式層，才有 VERDICT。
3. 錯誤對應：`ValidationFailed` / `IntegrityError` / `PlatformError` = FAIL；`MLverifyError` / `PlanMismatchError` / `RegistryError` = ABORT；訊息以 `reason=` 字彙開頭（`not_found:`、`exists:`、`mismatch:`、…）；`MLverifyError.fields` 只放機器可讀鍵。
4. 隱私：mlverify 永不讀 / 寫 / 驗 / 記憑證；沒有 token 選項或憑證欄位；子程序繼承環境但不記錄環境；第三方 CLI 的每個位元組落地前經 `mlverify.core.proc.redact`。
5. 台帳只增（`exclude_none`），卡「換寫留痕」，plan / 預登記 / 配方 / 清單寫了不改（要改就換 id）。
6. venv 隔離：核心一個 venv（`uv sync`）；訓練框架各自 venv 以 editable 裝 mlverify。
7. `src/mlverify` 不出現比賽名；檔案 utf-8 / LF；ruff line-length 100；覆蓋率 ≥ 80%；測試永不碰真資料根（`roots` fixture）。
8. commit 一律 `type(scope): 說明`（繁中說明可），一個 commit 一件事；不用 `git add -A`。

## 5. 文件地圖

- 設計 spec：`docs/superpowers/specs/`（每層一份；每份最後的「補充決定」一節是實作期的定案，**以程式碼為準**）。
- 實作計畫：`docs/superpowers/plans/<date>-mlverify-planN-*.md`（執行當時的程式碼；已被後來修正的地方在計畫末的「執行期修正」一節或後記）。
- 後記：`docs/superpowers/plans/<date>-mlverify-planN-followups.md`——裁決、審查發現、待辦與處置；**開放的待辦都在各後記的最後一節**。
- 比賽膠水：`projects/rsna-knee/RUNBOOK.md`（實際步驟與讀數）、`DESIGN.md`（設計與裁決），以及歷史下載腳本。
- 新手視覺導覽：`docs/guides/MLVERIFY_VISUAL_GUIDE.md`（六層架構、完整生命週期、證據地圖、VERDICT、人機分工與第一次跑通）。
- 命令參考：`docs/reference/cli.md`（原 README 主體，2026-09-15 開源整理時移出，內容未改）。入門範例 `examples/quickstart.py` 由 CI 每次跑，確保 README 的流程不會腐化。
- 專案 skill：`.claude/skills/` 與 `.agents/skills/`。`mlverify-running-contests` 是完整比賽、使用者介紹與人機交接的入口；新賽事、資料層與通用登記項再分別使用 mlverify-contest-onboarding、mlverify-data-pipeline、mlverify-extend-registry。

## 6. 開放的待辦（依優先序）

已完成的不再列（Hygiene C、遺失 `fuse.json` 的接續修復、`run_command(context=)` 全面採用；處置在 Plan 4、6、7 的後記）。歷史「未做」清單已逐層核對，處置在各後記最新節；不要依舊節再做一遍。

1. **效能回合**（都刻意延後）：Plan 2c §5-2（materialize 的 `is_dir`/`stat` 兩百萬次）、Plan 3 §5-4（seg 指標配置、護欄重算、judge 載兩次）、Plan 7 §5-6。
2. **設計層級**：Plan 3 §5-12 的跨程序鎖（兩個程序同時 append 同一 `reading_id`）、Plan 5 checkpoint TOCTOU 仍延後；`Manifest.data_root` 刻意保留作人讀來源標記。
3. **repo 內的開發副本已實跑本機基準（2026-09-07；比賽本身在另一個工作區）**：200 study 固定切分、PNG256、兩個種子訓練、預登記 / macro AUC / judge、平均融合消融、test profile、離線 bundle 已完成；讀數與命令見 `projects/rsna-knee/RUNBOOK.md`。seed 43 與融合均未準入，第一個 seed 42 是 baseline。**這份副本沒有外部里程碑**：指定私有 Kaggle dataset 上傳待核准，notebook 執行 / 提交 / scored / sealed final 在這裡都未發生，備份目的地也未提供；比賽工作區後來的實際上傳、回讀與異機備份見稽核文件第 16、17 節（紀錄在那個工作區，不在本 repo）。不要把手冊中待執行命令當成已完成，也不要先解封 holdout。
4. **Windows 命令解析**：裸 `python` 可啟動到 venv 以外，即使 `--venv` 探針正確；專案已用絕對 interpreter 完成訓練，通用解析修復另列 Plan 5 §10，與效能回合分開。
5. **repo 內開發副本的本機證據已備份（同一份副本，2026-09-07）**：`knee-local-v1` 結論 `all`、51 項驗證成功；兩份權重、notebook bundle、Git source bundle 均已存 `C:/vcp-backup/rsna-knee`。這是同機副本；異機撤離仍待目的地，先將權重 upload 到該遠端後再產新清單，勿把指著 C 槽的 remote_copy 當異機證據。0.13.0 起，清單裡只在這台機器上的 `remote_copy` 會跟著 `backup push --tier 3` 送到異機目的地、在那裡驗（VCP-046）；推、驗之前仍不算異機證據。
6. **PostgreSQL Adaptive Provenance 外部驗收（v1 的五份證據 2026-09-20 齊全；policy v2 的三段量測 2026-10-20 完成；剩 Linux CI）**：live integration 已過（v3）。依序：(1) production graph loader 的 canonical replay 改串流——已完成（`open_dataset_diff`：先整檔驗證、再逐筆重放，API 與 exact parity 不變；Codex 2026-09-14 量到 1M 場景在 `baseline_graph_build` 把約 41 萬筆 diff 事件全部常駐，peak 5.7 GiB）；(2) 探路矩陣已跑完（`docs/benchmarks/postgres-provenance-exploratory-v1.md`：1K–100K 五方法各 1 次，8.5 小時，parity 全過，incremental 在每個非零 ratio 都快於 full）；(3) 1M 已於 2026-09-15 裁決移出正式矩陣（Plan 12 後記 §1；每 split 108 場景 / 612 次重複），calibration 已完成（2026-09-16，14.5 小時，policy `postgres-adaptive-v1-9f4e58346529`，12/12 切片沒有交會點；發布時撞到生產者／消費者 schema 漂移，處置見 evidence record 的發布註記與 Plan 12 後記 §4）；(4) six-method 含 adaptive 已完成（2026-09-18，`docs/benchmarks/postgres-provenance-six-method-v1.json`：648 列全 ok、parity 648/648、crossover 12/12 `not_observed`；adaptive 在 10K/100K 永遠 INCREMENTAL、在 1K 因絕對 RMSE 信心帶永遠 FULL——policy 凍結不改，Plan 12 後記 §5；PostgreSQL full rebuild 100K 75–140 s、重建後 dead tuples 使 storage 約 2 倍），real RSNA track 已完成（2026-09-20，`docs/benchmarks/postgres-provenance-real-rsna-v1.json`：r3→r4→r5→r6 三個 transition、18 列全 ok、parity 18/18、真實變更比例 100% / 98.7% / 0%；adaptive FULL / FULL / NO_OP，第二個 transition 選錯慢 1.79 倍——信心帶問題在真實資料上重現，Plan 12 後記 §7）；(5) 另一 process 的 frozen held-out 已完成（2026-09-20，`docs/benchmarks/postgres-provenance-heldout-v1.json`：324 列全 ok、overlap 0、aggregate gate PASS 1.018 / 1.017、every-scenario diagnostic 36/92 > 1.05 全在 1K 的信心帶問題；執行中被使用者誤啟動的訓練程序中止一次，一個場景因汙染跡象重量，看管程式改成只認命令列帶 bench 標記的 python——見 evidence record §Held-out 正式結果與 Plan 12 後記 §6）。長跑用 `C:/vcp-data/bench/supervise.py`（不進 repo）看管：機器空閒才跑、遊戲或低記憶體即停並丟棄進行中場景；主機閒置時可用記憶體可能只剩 5 GB（驅動 nonpaged pool 洩漏，重開機可解）。保存 machine-readable outputs、PostgreSQL numeric server version、policy ID / 精確 policy SHA、parity 與 honest p50/p95 gate 結果；不得用 skips、offline doubles 或 held-out refit 替代。Linux CI（Docker Compose host）證據仍缺。**PostgreSQL adaptive policy v2**：程式與凍結的 policy 已隨 0.15.0 發出（PR #39；spec `docs/superpowers/specs/2026-10-09-vcp-postgres-adaptive-policy-v2-design.md`、計畫同日期、後記 `docs/superpowers/plans/2026-10-09-vcp-postgres-adaptive-policy-v2-followups.md`），排在稽核 Wave 1c 之前。三段量測已完成（2026-10-17～20，後記裁決 8–12）：held-out v2 驗收通過（pooled p50 1.016、p95 0.958；超過 1.05 倍的場景 v2 18/92、v1 37/92，H1 與 H1a 成立，1K 全部改選 INCREMENTAL）；real RSNA v2 的 r4→r5 改選 INCREMENTAL（v1 仍 FULL、慢 1.72 倍），r3→r4 兩版都 FULL；six-method v2 648 列全 ok。證據紀錄 `docs/benchmarks/postgres-provenance-v2.md`，課程素材 `docs/benchmarks/postgres-provenance-course-brief-v2.md`；操作指南與 skill `mlverify-provenance` 已改成建議 v2。量測後發現的兩個 runner 缺陷（`_cpu_details` 查 WMI 逾時會靜默改值、錯誤訊息完全去敏）已修正（後記 §3）。
7. **第二輪回報（2026-09-25）剩下的**：
   - VCP-040 + 042 與 VCP-041 已隨 0.11.0 發出（PR #30、#31）。開放項在兩份後記的最後一節：`docs/superpowers/plans/2026-09-26-vcp-run-evidence-followups.md`、`2026-09-27-vcp-dirty-tree-followups.md`。
   - VCP-038 第 2–4 段與 VCP-014 已隨 0.12.0 發出（PR #33）：`ledger: shared` 的共用台帳正本（只由 `mlverify submit ledger adopt` 建立）、寫入命令的檔案鎖、上傳前同步、PENDING 綁定、重傳護欄、`sync` 依 ref 冪等與依平台時間的最新分數。開放項在後記 `docs/superpowers/plans/2026-09-28-vcp-shared-ledger-followups.md` §3。
   - 仍開放：平台列表 `ref` 的格式驗證；跨機器的台帳（各機一份、`merge=union`）不在範圍。
   - 處置表在稽核文件第 16 節。
8. **第三輪回報（VCP-044～047）**：已隨 0.13.0 發出（PR #35；spec `docs/superpowers/specs/2026-10-04-vcp-round3-fixes-design.md`，處置表在稽核文件第 17 節）。刻意不在範圍、留給之後：`train status` 的 `backed=` 仍把本機上傳算成已備份；`backup pull` 還原後的完整性 WARN；索引路徑的覆寫（環境變數或選項，要加是 MINOR）。
9. **VCP-048（平台出錯、沒有分數的提交）**：已隨 0.14.0 發出（PR #37；spec `docs/superpowers/specs/2026-10-09-vcp-errored-submissions-design.md`，處置表在稽核文件第 18 節）。台帳多一個事件 `errored`，0.13.0 以前的 mlverify 讀到會 FAIL `bad ledger row`：讓 0.14.0 對一份台帳跑 `sync` 或 `upload` 之前，讀寫它的每個 checkout 都先升級（`configs` 台帳是共用它的每個 checkout，`shared` 正本是同一個 data root 的每個 worktree）；不用遷移，升級後第一次 `sync` 替已經出錯的那幾發補寫 `errored` 列、WARN 一次。開放項在後記 `docs/superpowers/plans/2026-10-09-vcp-048-errored-submissions-followups.md` §2.2：比賽工作區的升級、`board_rule=last` 的榜面現任可能是出錯的那一發、端到端測試、錯誤訊息、同一毫秒的結果列。
10. **RSNA 收尾的三件（最終選取、CLI 警告、磁碟空間）**：已隨 0.16.0 發出（PR #58、#61；spec `docs/superpowers/specs/2026-10-30-vcp-0160-selection-and-disk-design.md`）。台帳多一個事件 `selected`，只由人下的 `mlverify submit select --record` 寫；0.15.1 以前的 mlverify 讀到會 FAIL `bad ledger row`，所以第一次 `select --record` 之前，讀寫那份台帳的每個 checkout 都先升到 0.16.0（範圍同第 9 條），在那之前 0.15 與 0.16 可以共用台帳；`submit.yaml` 寫了非預設的 `selection_warn_hours` 之後，讀它的 mlverify 也都要 0.16.0。後記 `docs/superpowers/plans/2026-10-30-vcp-0160-selection-and-disk-followups.md` §2.2 的開放項：比賽工作區的升級不做（RSNA 已結束、台帳已鎖，下一場比賽從 Day 1 就用新版）；`select --none`、`<id>@<ref>`、`gc`、其他只增 jsonl 的半列、失敗的 `sync` 的 `cli_warnings=` 都隨 0.17.0 發出（第 11 條）；自動讀回平台的勾選仍等 kaggle CLI（2.2.5 沒有旗標）。
11. **0.16.0 留下的四件與磁碟盤點**：已隨 0.17.0 發出（PR #63–#65；spec `docs/superpowers/specs/2026-11-01-vcp-0170-selection-gaps-and-gc-design.md`）。`select --none` 寫 `chosen: []`，0.16.0 讀到會 FAIL `bad ledger row`：第一次 `--none` 之前，讀寫那份台帳的每個 checkout 都先升到 0.17.0（範圍同第 9 條），在那之前 0.16 與 0.17 可以共用台帳；`<id>@<ref>` 條目 0.16.0 照常載入、多半只會多報。`mlverify gc scan` 只列不刪、不上鎖、只讀正本：`unreferenced` 只表示 mlverify 的紀錄沒提到。開放項在後記 `docs/superpowers/plans/2026-11-01-vcp-0170-selection-gaps-and-gc-followups.md` §2.2：使用者覆核 spec §13 的裁決、自動讀回平台的勾選、gc 的進度輸出與硬連結、拆 `train/run.py`（923 行）、其他非原子的整份重寫、整列 append 不加鎖、gc 不說有連結沒走。

12. **稽核 Wave 1c（程式碼快照與產物授權，VCP-004 / VCP-006）**：已隨 0.18.0 發出（PR #69；2026-11-09 使用者同意發版，見第 2 節）。開放項在後記 `docs/superpowers/plans/2026-11-03-vcp-wave1c-followups.md` §2.2：精確到「被 import 的檔」的重用（spec §12）、標準庫寫的 Kaggle 內驗證腳本、其他框架的生成程式碼登記項、wandb 之類輸出目錄的提示、editable 的 mlverify checkout 的雜湊成本與 Windows `MAX_PATH` 預檢（`LongPathsEnabled=1` 也一樣）；以及會改寫入內容、VERDICT 或 `reason=` 的審查遺留（凍結前的契約項，CODEX_PROMPT 第 3 條）。1.0.0 的門檻是 spec §13：0.18.0 發版之後，剩凍結前的契約項與 1.0.0 的 CHANGELOG 條目。

## 7. 開發流程（這個 repo 一直這樣做）

1. **brainstorm → spec**：大改動先寫 `docs/superpowers/specs/<date>-<topic>-design.md`（架構、資料模型、CLI 表、錯誤字彙、測試策略、驗收、不在範圍），使用者核可後才寫計畫。
2. **plan**：`docs/superpowers/plans/<date>-<topic>.md`，每個任務含完整程式碼與測試、逐步（寫失敗測試 → 跑 → 實作 → 跑 → commit）；**計畫 markdown 不跑 `ruff format`**。
3. **執行**：一個任務一個實作者（TDD），每個任務一次審查（spec 符合度 + 品質），全部完成後一次全分支審查（跨任務接縫、隱私、錯誤處理、測試品質），最多一輪修正 + 一次範圍限定再審；每個裁決記進後記（「裁決：決定 — 依據 — 代價」）。
4. **收尾**：後記（結果、裁決、審查發現、待辦）、spec 補充決定、README / AGENTS.md、全套測試、合併到 main、push。
5. **小修（hygiene）**：不寫 spec / plan，寫一份 brief（決定 + 測試 + commit 分組），一個實作者 + 一個審查者，後記記處置。
6. **發版**：合併後若這批變更動了產物 / 台帳內容或 CLI 契約就 bump MINOR，否則 PATCH；步驟在 `CHANGELOG.md` 表頭（改 `__version__` → 加 CHANGELOG 條目 → 測試 → commit → tag → push 分支與 tag）。一個 release 可以包好幾批工作；不必每次合併都發版，但發版前的產物都會帶著 `+g<commit>` 而不是裸版本號，所以不會被誤認成 release。

## 8. 已知陷阱

- Windows：測試重寫台帳 / 卡一律 `write_text(..., newline="\n")`（否則 CRLF 讓 sha 對不上）；`Path.is_absolute()` 對另一平台的絕對路徑回 False（跨機器路徑用 `PureWindowsPath` / `PurePosixPath` 兩邊都問）。
- `uv run pytest --cov=mlverify -q` 不印 passed 數（`addopts` 已含 `-q`）；要數字就不要再加 `-q`。
- 真 rclone / kaggle 不在測試裡：備份層的 `mlverify.backup.dest.RCLONE` 常數可 monkeypatch 到假腳本；提交層的 `kaggle_command` 可指到假腳本。
- 計畫裡的測試輸入要先問「這個輸入真的會造成那個條件嗎」——歷史上三次實作者停下來（NEEDS_CONTEXT）都是計畫的測試錯、程式對。
- 台帳是快照：備份清單寫下後台帳還會長，`push` 推清單那一刻的前 N 位元組、`verify` 用前綴 sha、`pull` 視長大為已有。
- 0.16.0 起 `train run` 在任何要寫的磁碟區（run 目錄、`--cwd`、checkpoint glob 的前綴）可用空間低於 `--min-free-gib`（預設 10）時，第一次寫入前就 ABORT `low_disk:`；小磁碟或測試機用 `--min-free-gib 0` 只記錄。data root 所在的磁碟寫滿時 mlverify 會停掉訓練（ABORT `disk_full:`），清出空間後 `--resume`；`--upload` 步驟寫不下時用 `mlverify train upload` 補。
- `mlverify gc scan` 只列、不刪：`unreferenced` 只表示 mlverify 的紀錄沒提到，筆記、notebook、共用 data root 的別的專案可能還要它；`record` 是 mlverify 的紀錄（被放棄的 run、別的 checkout 的 dataset），要不要整批放棄是人的決定。訓練中掃（`running > 0`）時，新寫的 checkpoint 還沒登記，會被讀成 `unreferenced`。
- `--forget-remote` 要整份清單在目的地驗過才刪憑證；帶 `present=false` 條目的清單永遠不能 forget。
- GitHub 上的歷史在 2026-10 改寫過一次（hash 全部換了，見 CHANGELOG 的版本規則）。本機的 `refs/archive/pre-rewrite-2026-10/` 保留了舊歷史，釘在舊 commit 上的 worktree 照常能用；舊 hash 對新 hash 查 `docs/reference/commit-map-2026-10.tsv`。

- 0.18.0 的測試目錄 `tests/unit/code/` **不放 `__init__.py`，檔名一律 `test_code_*.py`**：`tests/unit` 沒有 `__init__.py`，pytest 的 prepend 模式會把它放上 `sys.path`，`code/__init__.py` 會蓋掉標準庫的 `code`（`pdb` 用它），跟 0.17 的 `gc` 同一個陷阱；沒有 `__init__.py` 的目錄只是 namespace 片段，標準庫照樣優先。
- `tests/conftest.py` 有 autouse `_code_tracking_off`（`MLVERIFY_CODE_TRACE=0`、`mlverify.code.roots.editables_of` → `[]`、清掉 `mlverify.code.process` 的 `_TRACKED`）：既有的 `train run` 測試因此只多一個 plain `cwd` root，沒有新 WARN，也不去雜湊真的 mlverify checkout。要追蹤、或要 editable root 的測試呼叫 `helpers.trace_on(monkeypatch)`（editable root 換成 `src/mlverify`）。共用的 fixture（`proj`、`bench`）在 `tests/code_fixtures.py`，由 `tests/conftest.py` 的 `pytest_plugins` 載入；0.17 的 golden 在 `tests/compat_v0170.py`。
- 快照的 Windows `MAX_PATH` 預檢（259 字元，含寫入用的暫存檔名）**照樣適用於 `LongPathsEnabled=1`**；用長的暫存 data root 跑 `train run` 且 venv 裡 editable 了整個 mlverify checkout，那個 root 會是 `unwritable`、run 降到 `declared`。`examples/quickstart.py` 為此在它自己建的空 venv 裡訓練。
- `train run` 在 Windows 上整個 mlverify checkout 當一個 root 雜湊（約 120 MB 的追蹤 JSON，每個 attempt 兩次），快照 id 隨文件改動而變；訓練 venv 的 editable 指向釘在 tag 的 detached worktree 就沒有這個問題（見 `mlverify-release-and-environments`）。
- 寫 `run.yaml` / `train.yaml` 的 `evidence` 的程式碼，選 ref 一律用 kind + role，不要只看名稱（`authorization`、`code.*`、`code_trace.*` 是保留名，但舊紀錄裡可能有同名的別種 ref）。

## 9. 交接時的數字

見 `git log -1`、`uv run pytest --cov=mlverify`（不加 `-q`）與各後記最後一節；本文件不重複數字，以免過時。
