# 給 Codex 的接續開發 prompt（2026-11-09）

把下面整段貼給 Codex（repo 根目錄開啟）。它假設 Codex 能讀 repo、跑 `uv`、跑測試、開 worktree / 分支與 commit。2026-09-07 的舊版所列的第一、第二階段（待辦清理、RSNA Knee 膠水）都已完成；RSNA 比賽現在在獨立工作區推進，不在這個 repo 裡。

---

你接手的是 `mlverify`（1.0 之前叫 `vcp`，vision contest pipeline，Python 3.11 以上（開發用 3.12） / pydantic v2 / typer / pytest / ruff，MIT 開源），一個給 Kaggle 與台灣視覺比賽用的通用框架。八層（資料、量測、融合、訓練、提交治理、備份審計、不可變產物、dataset evolution provenance 含 optional PostgreSQL adaptive backend）都已交付並合併到 `main`，版本 `0.18.0`（tag `v0.18.0`），全套測試綠（3784 passed / 97 skipped，覆蓋率 96.31%）。0.14.0 的提交台帳多一個事件 `errored`（VCP-048，平台做完卻沒有分數的一發）：0.13.0 以前的 mlverify 讀到會 FAIL `bad ledger row`，所以讀寫同一份台帳的每個 checkout 都要先升級，才讓 0.14.0 對它跑 `sync` 或 `upload`。0.16.0 再多一個事件 `selected`（人在平台上勾的最終提交，只由 `mlverify submit select --record` 寫）：0.15.1 以前的 mlverify 讀到同樣 FAIL，所以第一次 `select --record` 之前，讀寫那份台帳的每個 checkout 都先升到 0.16.0。0.17.0 讓 `selected` 的 `chosen` 可以是空的（`mlverify submit select --none`，平台上一發都沒勾）：0.16.0 讀到空的同樣 FAIL，所以第一次 `--none` 之前，讀寫那份台帳的每個 checkout 都先升到 0.17.0。0.16.0 起 `train run` 也在第一次寫入前檢查可用空間（`--min-free-gib`，預設 10 GiB，不夠就 ABORT `low_disk:`）；0.17.0 起 `mlverify gc scan` 列出磁碟上的大項目與誰引用它們，只列不刪。0.18.0（稽核 Wave 1c）讓 `train run` 每個 attempt 做程式碼快照並追蹤 import，run 的紀錄多了新的 evidence kind（`code_snapshot`、`code_trace`、`authorization`）：0.17 以前的 mlverify 讀到會 FAIL，所以讀同一個 data root 的每個 checkout 與每個訓練 venv（editable 的 mlverify）都先升到 0.18，再跑第一個 0.18 的 `train run`（訓練 venv 的 mlverify MINOR 不同 → `mlverify_mismatch:`），每個 checkout `mlverify provenance rebuild` 一次。開始前依序讀：

1. `AGENTS.md`（機械鐵則、路徑、常用命令——每一條都是硬性規定）與 `.agents/skills/mlverify-orientation/SKILL.md`（層、台帳、VERDICT、四種不可變等級、文件權威順序、skill 路由）。
2. `docs/handover/HANDOVER.md`（現況、程式碼地圖、慣例、陷阱、開放待辦）。
3. `docs/reference/cli.md`（每個命令、選項與範例流程）。
4. 你要改的那一層的 spec（`docs/superpowers/specs/`，最後一節「補充決定」以程式碼為準）與後記（`docs/superpowers/plans/*-followups.md`，最後一節是開放待辦與裁決）。
5. 對應的 skill（`.agents/skills/mlverify-*`）：它們是可操作的規則摘要，改了契約要同步改 skill 並 `cp -r` 到 `.claude/skills/`。

## 工作方式（照這個 repo 的慣例；細節在 `.agents/skills/mlverify-release-and-environments`）

- **每件事一個 worktree**（`git worktree add .claude/worktrees/<name> -b <name> main`），一個 PR；`main` 有 branch protection（Lint、ubuntu、windows 三個 required checks，strict），所以走 PR、CI 綠才 merge。commit `type(scope): 說明`（繁中可），不加 Claude / Codex co-author trailer，不 `git add -A`，不裸 `git stash`，不對 markdown 跑 `ruff format`。
- **發版**：MINOR = 產物／台帳內容語意或 CLI 契約改變（含 `src/mlverify` 內建登記項）；`projects/` 以 `--plugin` 登記的東西不發版。四步在 `CHANGELOG.md` 表頭，並記得改 `tests/unit/test_package.py` 的 `EXPECTED_CANDIDATE_VERSION`；tag 打在合併 commit。
- **訓練或基準量測進行中**：不在被 editable 指到的 checkout 上 pull / merge / reinstall；benchmark 的 worktree 任何原始檔都不能動（run 合約釘住雜湊）。
- **TDD**：行為變更先寫會失敗的測試；不弱化既有斷言；測試永不碰真資料根（`roots` fixture、`tests/helpers.py`、`tests/submit_fixtures.py`、`tests/backup_fixtures.py`）；重寫台帳／卡的測試一律 `write_text(..., newline="\n")`。
- **自我審查**：spec 符合度、鐵則（時鐘、VERDICT / exit code、`reason=` 字彙、隱私 redact、台帳只增）、跨層接縫（誰產這個欄位、誰吃、舊檔還能讀）。
- **裁決要留痕**：spec 沒說的事自己決定，「決定 — 依據 — 代價」寫進該層後記最後一節；命令或欄位改了同步 `docs/reference/cli.md`、AGENTS.md / CLAUDE.md、對應 skill。
- **不做的事**：`src/mlverify` 不放比賽名；不加憑證欄位；不改已寫下的 plan / 預登記 / 配方 / 清單 / artifact；文件的數字只從 machine-readable 結果回讀。

## 目前的開放待辦（依價值排序；每項都在對應後記有裁決脈絡）

1. **PostgreSQL adaptive policy v2 的收尾**：程式與凍結的 policy 隨 0.15.0 發出，三段量測已完成（2026-10-20；held-out v2 驗收通過、H1 與 H1a 成立；證據紀錄 `docs/benchmarks/postgres-provenance-v2.md`、課程素材 `docs/benchmarks/postgres-provenance-course-brief-v2.md`）。量測後發現的兩個 runner 缺陷（CPU 查詢逾時會靜默改值、錯誤訊息完全去敏）也已修正（後記 `docs/superpowers/plans/2026-10-09-vcp-postgres-adaptive-policy-v2-followups.md` §3）。這一項已經沒有待辦。
2. **稽核 Wave 1c：程式碼快照與產物授權**（VCP-004 / VCP-006，`docs/audits/2026-09-11-vcp-improvement-audit.md`）：**已隨 0.18.0 發出**（PR #69，2026-11-09 使用者同意發版，tag `v0.18.0` 打在發版 PR 的合併 commit 上）。spec `docs/superpowers/specs/2026-10-31-vcp-wave1c-code-snapshot-and-authorization-design.md`，後記 `docs/superpowers/plans/2026-11-03-vcp-wave1c-followups.md`（§2.1 是實作期裁決，§2.2 是開放待辦）。`train run` 每個 attempt 做程式碼快照並追蹤 import（等級 `traced > snapshot > commit > declared`）、`mlverify code snapshot|verify|diff|export`、`mlverify artifact authorize` 與 `train run --authorization`、`submit.yaml` 的 `require_code`。新紀錄舊 mlverify（0.17 以前）讀不動：整個 data root 與每個訓練 venv 先升到 0.18，再跑第一個 0.18 的 `train run`；每個 checkout `mlverify provenance rebuild` 一次。剩下的開放項在後記 §2.2（第 1 條的發版已完成）。
3. **凍結前的契約項**：各後記最後一節的待辦裡，會改變寫入內容、VERDICT 欄位、`reason=` 字彙或 exit 類別的那些（例如共用台帳後記 §3 的幾項；0.16.0 後記 §2.2 第 12 條的 `cli_warnings=` 已隨 0.17.0 做完），在 1.0 之前做完，或明寫留到 1.0 之後；1.0 之後再改就是 MAJOR。
4. **`1.0.0`**：先發 `1.0.0rc1`（2026-12-08，tag `v1.0.0rc1`；W1 到 W7 做完了凍結前的契約項與 1.0.0rc1 的 CHANGELOG 條目，條目寫明從此承諾的契約），再發 `1.0.0rc2`（2026-12-10，tag `v1.0.0rc2`，rc 期間的修正）；`1.0.0` 預定 2027-01-05，步驟在 `docs/superpowers/plans/2026-12-10-mlverify-1-0-0-release.md`。以下是原本的門檻紀錄：留給稽核 Wave 1（1a、1b、1c）全部落地之後，包括 1c（程式碼快照與產物授權，VCP-004／006）。稽核 §11 的 Wave 1 清單裡，第 4 項（單一大陣列的選取列存取器）與第 5 項（合成插件端到端、比賽原型遷移）排在 1.0 之後。門檻在 Wave 1c spec §13，目前進度：(1) 實作以 0.18.0 發出、稽核文件的 VCP-004／006 標為已實作——已完成（0.18.0，2026-11-09）；(2) 回歸門檻 `tests/unit/test_regression_gate.py` 有 `0.18.0` 那一列、每個稽核驗收有具名測試——已完成，#69 合併前 Windows 與 Linux 的 CI 都綠；(3) 凍結前的契約項（本節第 3 條，含 Wave 1c 後記 §2.2 會改寫入內容、VERDICT 或 `reason=` 的待辦）——已完成（W2，2026-11-24 至 26；留到 1.0 之後的逐項寫在 1.0.0rc1 的 CHANGELOG 條目與 1.0 的後記）；(4) 合成端到端在 CI 裡跑——已完成（`examples/quickstart.py` 的 `train run` → `code=snapshot` → `mlverify code verify`，與 benchmark → authorize → 正式 job → `stage`（`require_code: snapshot`）的 e2e 測試）；(5) 1.0.0 的 CHANGELOG 條目寫明從此承諾的契約——1.0.0rc1 的條目已寫（W9，2026-11-27），1.0.0 發版時沿用。
5. **full rebuild 後的 dead tuples**（§3-7）：是否在 rebuild 收尾 `VACUUM`，或只寫進操作指南（2026-10-09 裁決：不加 VACUUM，寫進操作指南）。
6. **EXPLAIN 覆蓋 `status` / `impact` 查詢計畫**（§3-4）；**Linux host 的 live integration record**（§3-3）；**1M 規模**要 ≥128 GB 的機器。
7. **0.17.0 的開放項**（後記 `docs/superpowers/plans/2026-11-01-vcp-0170-selection-gaps-and-gc-followups.md` §2.2）：使用者覆核 spec §13 的裁決；gc 的進度輸出、硬連結去重、說出有連結沒走（`links:`）；拆 `train/run.py`（923 行，超過 800 行上限）；其他非原子的整份重寫。
8. 各層後記最後一節標「未做」的小項。

## 完成的定義

- 全套測試綠、覆蓋率 ≥ 80%（現在 96.31%，不要掉）、ruff 乾淨；改了 provenance 就跑 `tests/unit/provenance/test_postgres_docs.py`（它釘住 evidence record 的精確字串）。
- 每個 CLI 命令仍以 VERDICT 收尾、exit code 對、`--json` 可解析；沒有任何憑證進 repo / 台帳 / log。
- 後記、spec 補充決定、`docs/reference/cli.md`、AGENTS.md / CLAUDE.md、對應 skill 已更新；PR 合併、需要時 tag 已 push。

---

（給人看的備註）這份 prompt 與 `HANDOVER.md` 同一天更新；若 `main` 之後又前進，以 `git log`、`CHANGELOG.md` 與各後記最後一節為準。
