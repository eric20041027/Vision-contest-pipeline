# MLverify 1.0 W9：`1.0.0rc1` 與 `1.0.0` 的發版 實作計畫

**Goal:** 在本地準備好 `1.0.0rc1` 的發版 commit（版本號、CHANGELOG 條目、1.x 的版本規則、文件），並寫下 12/7 之後依序要做、哪些要使用者點頭的發版步驟。

**Spec:** `docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md` §4.5、§4.6、§4.9、§6、§7、§9；各工作流交給 W9 的清單在 `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md`（W2「給 W9 的變更清單」、W5「W6 與 W9 要接手的事」、W6「給 W9 的事」、W7「給 W9 的事」）。

## 範圍

- **現在做（本地）**：`__version__` 與 `plugin.json` 升到 `1.0.0rc1`；`CHANGELOG.md` 的版本規則改成 1.x 的規則，並加 `1.0.0rc1` 條目（承諾的契約、從 vcp 升上來的步驟、W1 到 W7 的改動、留到 1.0 之後的項目）；`CLAUDE.md` / `AGENTS.md`、release skill、交接文件與 README 裡講版本規則或現行版本的地方。
- **12/7 之後（要使用者逐項同意的對外動作）**：push 與 PR、branch protection 的必要檢查、PyPI 與 GitHub `pypi` environment 的一次性設定、打 tag 與上傳、GitHub Release、social preview 與 About、repo 改名。步驟寫在後記的 W9 一節。
- **`1.0.0`**：rc 期間結束後另一個發版 commit；這次不做。

## 裁決（等使用者覆核）

1. **CHANGELOG 條目的日期留空**：標題寫 `## [1.0.0rc1] - 未發版`。發版的 commit（12/7 之後，W6 重新產生、W7 重疊之後）才填真的日期；`tests/unit/test_package.py` 只比對版本號。
2. **1.x 的版本規則**照 spec §4.9 與使用者 2026-11-24 的決定：MAJOR = 改掉既有欄位、VERDICT 欄位、`reason=` 字的意思，或改 exit code 類別、移除東西；MINOR = 新增欄位、事件、命令、選項、`reason=` 字、登記項，以及帶新 `reason=` 字的擋捷徑拒絕；PATCH = 不改寫入位元組、不改契約的修正。舊版讀到新版寫的紀錄仍然可能 FAIL。
3. **rc 期間的修正發 `rc2`**，不直接跳 `1.0.0`；`1.0.0` 與最後一個 rc 的程式相同，只改版本號與條目。
4. **建置相依不釘版本**（W5 的待辦）：rc1 與 1.0.0 由同一個 workflow、在幾週內建置；記為開放待辦。
5. **README 的測試數 badge** 在發版 commit 改成 CI 上的數字；本地先改成這條分支在 Windows 3.12 的數字。

## 驗證

- `tests/unit/test_package.py`（版本、條目、安裝 metadata 一致）、`test_skills_plugin.py`（plugin 版本）、`test_release_workflows.py`、`test_check_dist.py`。
- `uv build` + `scripts/check_dist.py --smoke`、`twine check --strict`、`claude plugin validate`（`1.0.0rc1` 已在 W5 驗過能通過）。
- 改名腳本的 `--check`（新條目在 CHANGELOG 第一個 `## [` 之後，是歷史）。
- 全套測試四個版本。
- 一位獨立查核者對照程式碼查 CHANGELOG 條目。
