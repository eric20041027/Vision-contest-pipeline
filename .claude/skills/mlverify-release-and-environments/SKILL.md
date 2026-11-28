---
name: mlverify-release-and-environments
description: Use when bumping or tagging a mlverify version, deciding PATCH vs MINOR, setting up or repointing a contest's virtualenvs and tagged worktree, working on the framework while a training or benchmark run is live, opening a branch, PR or CI run in this repository, or writing commit messages here.
---

# 發版、環境與 git 慣例

## 版本規則（CHANGELOG 表頭是權威）
- 版本依 SemVer 排序、依 PEP 440 書寫（候選版寫 `1.0.0rc1`）。1.0 起契約是對外的承諾（`CHANGELOG.md` 表頭）：**MAJOR**：改掉既有欄位、VERDICT 欄位、`reason=` 字的意思，改 exit code 類別、產物的佈局與 manifest、紀錄與台帳的形狀，或移除命令、選項、欄位；公開 Python API（`docs/reference/python-api.md`）的名稱、參數、欄位被移除或改名、新增必填的參數或欄位、選用變必填、改預設值、Protocol 多一個成員或 Protocol 方法多一個框架會傳的參數也是。**MINOR**：新增欄位、事件、命令、選項、`reason=` 字、登記項、公開的 Python 名稱、使用者呼叫的函式多一個有預設值的參數、選用欄位，或新增擋捷徑的拒絕（一律帶新的 `reason=` 字）。**PATCH**：其餘（bug、訊息、效能、測試、文件、內部重構）。候選版先發，rc 期間的修正發下一個 rc。1.0 之前（`0.x`）MINOR 就是契約改變。`tests/unit/test_public_api.py` 失敗表示公開 API 變了：先判 MAJOR 或 MINOR 寫進 CHANGELOG，再 `uv run python tests/unit/test_public_api.py --write` 重寫清單。
- 「登記項改變」只指 `src/mlverify` 內建登記表；`projects/<contest>/` 以 `--plugin` 登記的指標、轉換器、融合器等不動框架，**不需要發版**，也不算 MINOR。
- `src/mlverify/__init__.py` 的 `__version__` 是唯一來源；產物寫 build string `X.Y.Z[rcN][+g<commit>[.dirty]]`。發版前的產物帶 `+g<sha>` 是合法的，不必為了「好看」發版；為比賽開跑前發一個 PATCH 讓產物寫乾淨版號是可以的。

## 發版四步（一個 commit 一個 tag）
1. 改 `__version__`；**同步改 `tests/unit/test_package.py` 的 `EXPECTED_CANDIDATE_VERSION` 與 Claude Code plugin 的 `.claude/.claude-plugin/plugin.json` `version`**（別的專案靠它收到新版 skill）。
2. `CHANGELOG.md` 最上方加 `## [x.y.z] - YYYY-MM-DD`，寫 MAJOR/MINOR/PATCH 的理由與 Added / Changed / Fixed。
3. `uv sync --frozen --reinstall-package mlverify`（editable metadata 不會自動更新）→ `uv run pytest --cov=mlverify`（`test_package` 擋三者不一致）→ `uv run ruff check . && uv run ruff format --check .`。
4. commit `chore(release): vx.y.z` → PR → CI 綠 → merge → 在**合併 commit** 上 `git tag -a vx.y.z -m "mlverify x.y.z"` → `git push origin vx.y.z` → `gh release create vx.y.z --verify-tag --title "mlverify x.y.z" --notes-file <CHANGELOG 該版段落>`（repo 首頁的 Releases 欄才會跟上）。main 有 branch protection（三個 required checks、strict），所以走 PR。推 `v*` tag 會觸發 `Publish`，建置並檢查 wheel 與 sdist。發行名與 tag 的檢查通過後，`Publish` 在 GitHub 的 `pypi` environment 等人核准，核准後才上傳到 PyPI。

**PyPI 的一次性設定（改名後推第一個 `v*` tag 前，使用者自己做）**

在 PyPI 建 pending publisher，project 填 `mlverify`，owner、repo 填屆時的 GitHub 擁有者與 repo 名，workflow 填 `publish.yml`，environment 填 `pypi`。在 GitHub 先建 `pypi` environment、設必要的核准者，並把部署限制在符合 `v*` 的 tag。若等到 job 第一次引用它，GitHub 會直接建立一個沒有保護規則的 environment。

## 環境拓樸（一場比賽一個釘版 worktree）
- **main checkout**（`Vision-contest-pipeline/`）只做開發；它的 `.venv` 不拿來跑比賽。
- **比賽 worktree**：`git worktree add --detach ../Vision-contest-pipeline-v<XYZ>-<contest> v<X.Y.Z>`，裡面 `uv sync --frozen [--extra dicom]` 產生自己的 `.venv/Scripts/mlverify.exe`（1.0 之前的 tag 是 `vcp.exe`）。現有例：`…-v081-rsna`（tag v0.8.1）、`…-v060-rsna`、`…-wave1a-rsna`。
- **比賽工作區的 venv**（核心 + 訓練，各自 Python 3.12.14）以 editable 指向那個 worktree：`uv pip install --python <venv>/Scripts/python.exe --no-deps -e "<worktree>[dicom]"`；`--no-deps` 只換 mlverify 一個套件，torch 等不動。訓練與量測一律從該 worktree 或工作區的 `mlverify.exe` 啟動。
- 升版：新 worktree at 新 tag → `uv sync` → 重跑上面兩行 `uv pip install` → 改工作區 `ENVIRONMENT.md` / `AGENTS.md` 的 `$framework` 路徑並 commit。舊 worktree 留著，直到沒有 run 依賴它。
- 量測 venv 凍結後禁 install；訓練 venv 只在建環境時裝套件，之後 `uv pip freeze` 進 `requirements-*.txt`。
- **訓練 venv 的 mlverify 要跟核心同一個 MINOR**（0.18.0 起）：`train run --venv` 的探針看到 venv 裡的 mlverify `MAJOR.MINOR` 跟 wrapper 不同，或裝的還是改名前的 0.x 版（不論版本號），→ FAIL `mlverify_mismatch:`（`child_mlverify=`），一個檔都不寫（舊的 `Session` 讀不動新的 `train.yaml`，會到第一次登記 checkpoint 才當掉）。**升級順序**：讀同一個 data root 的每個 checkout 與每個訓練 venv（editable 的 mlverify）先升到 0.18，再跑第一個 0.18 的 `train run`；0.17 以前的 mlverify 讀到新紀錄（`evidence` 的新 kind、`stage.json` 的 `code`、寫了 `require_code` 的 `submit.yaml`、備份清單的新 role）會 FAIL。升完在每個 checkout 跑一次 `mlverify provenance rebuild`（run entity 多了 `code_grade`，`sync` 會拒絕）。
- **editable 的 mlverify 是程式碼 root**：`train run` 把整個 checkout（追蹤的檔，含 `docs/benchmarks` 底下約 120 MB 的 JSON）當一個 root 雜湊，每個 attempt 開跑與結束比對各一次，快照 id 隨文件改動而變。釘在 tag 的 detached worktree 不會動，所以 id 穩定、同內容只存一份；在會改動的 main checkout 上 editable 就會一直產生新快照。Windows 上 data root 路徑太長，這個 root 會因為 `MAX_PATH` 預檢（`LongPathsEnabled=1` 也一樣）變成 `unwritable`、run 降到 `declared`（`code_snapshot=partial`）：用短的 data root。
- **provenance 索引跟著 checkout 走**（0.13.0 起）：每個 worktree 有自己的 SQLite 索引 `<data_root>/indexes/provenance-<configs root id>.sqlite3`，在那個 worktree 跑過一次 `mlverify provenance rebuild` 才有；搬移或改名 worktree 之後也要 rebuild 一次。用 PostgreSQL 時一個 worktree 一個 service／database：兩個 worktree 共用一個 database 會 `root_mismatch:`，`rebuild` 則取代別人的 generation 並 WARN `replaced_root=`。

## 訓練或量測進行中的禁區
- 不在被 editable 指到的 checkout 上 `git pull / checkout / merge`，不 `uv sync --reinstall-package`（`mlverify.exe` 被鎖會失敗，且磁碟上的程式碼會在執行中被換掉）。開發一律在另一個 worktree。
- benchmark runner 釘住原始檔雜湊：該 worktree 任何檔改動都會讓續跑被拒。
- 0.18.0 起訓練中動被 editable 指到的 checkout 也會留下痕跡：快照列過的檔被改 → `train run` WARN `code_changed=<n>`，該 attempt 的程式碼等級掉到 `commit` 以下。
- 別的專案的訓練會吃掉記憶體：看管程式（`C:/vcp-data/bench/supervise.py`）會先停 benchmark；反過來跑訓練前先確認沒有 benchmark 在跑。

## git 與 PR 慣例
- 每個任務一個 worktree（`.claude/worktrees/<name>`，branch 從 `main`）；合併後 `git worktree remove` + `git branch -d`；移除前先停掉 cwd 在該 worktree 的背景程序。
- commit `<type>: <description>`（feat / fix / refactor / docs / test / chore / perf / ci），內文寫理由；**不加 Claude co-author trailer**（2026-09-15 起的專案決定）。
- 永不 `git add -A`（明列檔案）、永不裸 `git stash`、不對 markdown 跑 `ruff format`、Windows 產生的檔要 LF（`git diff --check`）。
- PR 描述：摘要 + 測試計畫；docs-only PR 只有 3 個 check（沒有 `postgres` job）。CI 的 flaky 錯誤先看是不是同一秒撞號類的既知問題，再 rerun。
- 測試永不碰真實資料根（用 `roots` fixture 與 `tests/helpers.py`）；覆蓋率門檻 80%。

## 常見錯誤
- 只改 `__version__` 不改 `EXPECTED_CANDIDATE_VERSION` 或 CHANGELOG → `test_package` 紅；不改 `plugin.json` 的 `version` → `test_skills_plugin` 紅。
- 在訓練跑的時候把 main 合併進被 editable 指到的 checkout（2026-09-21 發生過一次，紀錄在 HANDOVER）。
- 用 `Vision-contest-pipeline/projects/rsna-knee/.venv`（repo 內的專案 venv）當比賽工作區的 venv：它指 main。
