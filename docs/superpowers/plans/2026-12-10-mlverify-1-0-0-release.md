# MLverify 1.0.0 收尾：實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 做完 1.0 剩下的三件事：這台機器改用 mlverify（W9 第 9 步）、W10 的投稿與貼文、經 `1.0.0rc2` 發 `1.0.0`。

**Architecture:** 依時間分五段：A 這台機器（現在）→ B 外掛清單與草稿（現在，表單由使用者送出）→ C `1.0.0rc2`（2026-12-16 前，帶 rc 期間的修正）→ D `1.0.0`（2027-01-05，程式與最後一個 rc 相同）→ E 1.0.0 之後（刪 rc1 用的圖、發版貼文、追蹤星數）。要改程式的只有 C1、C4、D2、E1，其餘是命令與對外動作。三件事寫成一份計畫，因為它們共用一條時程：B 的檢查表要用 A3 的 plugin 安裝結果，E 的貼文要等 D。

**Tech Stack:** uv、pytest、ruff、gh、hatch 與 hatch-fancy-pypi-readme、GitHub Actions 的 trusted publishing。

**Spec:** `docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md`（第 6 節時程、第 7 節對外動作、第 9 節驗收）。發版規則在 `CHANGELOG.md` 表頭與 `.claude/skills/mlverify-release-and-environments/SKILL.md`；裁決與待辦在 `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md`（W9「12/7 之後的發版步驟」第 9、11 步與「開放待辦」、W10、「rc 期間的修正」）。W10 的草稿在 `~/Desktop/mlverify-launch/`，不進 repo。

## 要使用者決定的

執行到那一步時照建議做，除非使用者另外說。對外動作仍然每一件當下問。

| # | 事情 | 建議 | 理由 |
|---|---|---|---|
| 1 | 這台機器的資料根目錄 | 設使用者層級的環境變數 `MLVERIFY_DATA_ROOT=C:/vcp-data`，不搬目錄 | `C:/mlverify-data` 不存在、`C:/vcp-data` 存在時，mlverify 的每個命令都 FAIL `renamed:`（`core/paths.py` 的 `resolve_data_root`）。搬目錄會讓還在用舊版的 checkout 找不到預設根目錄，RSNA 工作區 `ENVIRONMENT.md` 寫的 `C:/vcp-data/tools/rclone-…` 也會斷。 |
| 2 | RSNA 工作區的三個 venv（`.venv` 是 vcp 0.14.0、`projects/rsna-knee/.venv`、`.venv-sixslot`） | 不動 | 比賽結束了，venv 釘在當時的版本，留著才能重現當時的紀錄。下一場比賽另建 venv、裝 `mlverify`。 |
| 3 | Windows 找外部程式時會先找目前資料夾（2026-12-08 資安掃描留下的，寫明 1.0.0 前決定） | 在 rc2 修（C1） | 能在跑 mlverify 的資料夾放 `git.exe` 或 `rclone.exe` 的人，就能讓 mlverify 執行它。修法只改找程式的地方，是 PATCH。 |
| 4 | 公開 Python API 清單在 1.0.0 前增減（W9 開放待辦，例如 `register_generated`） | 不增不減 | 1.0 之後加名稱是 MINOR，拿掉是 MAJOR，所以現在不加是安全的方向。 |
| 5 | Dependabot 的 `github-actions` 版本更新（資安掃描的裁決 22：action 釘在 commit 之後要有人更新） | 開，每月一次（C2） | 只開 workflow 裡 action 釘點的 PR，不碰 Python 相依。 |
| 6 | 日期 | rc2 在 2026-12-16 前；1.0.0 在 2027-01-05（星期二） | spec 寫 1/10 前；1/10 是星期日。W10 的裁決 3 建議 1/5 或 1/6。 |

## Global Constraints

- 對外動作每一件都要使用者當下說好，或由使用者自己做：push、開 PR、合併、推 tag、PyPI 的部署核准、GitHub Release、repo 設定、使用者層級的環境變數、外掛清單投稿、Kaggle／HN／Reddit 貼文。PyPI 核准、外掛清單的表單與所有貼文只有使用者能做。
- HN 不收生成的文字，貼文與留言都是（`newsguidelines.html`）；awesome-claude-code 只收人用網頁 issue 表單投的。給這兩處的只有大綱、欄位與查過的事實。
- 版本規則（`CHANGELOG.md` 表頭）：「rc 期間的修正發下一個 rc，正式版與最後一個 rc 的程式相同，只改版本號與條目」。
- 發版四步：同一個 commit 改 `src/mlverify/__init__.py` 的 `__version__`、`.claude/.claude-plugin/plugin.json` 的 `version`、`tests/unit/test_package.py` 的 `EXPECTED_CANDIDATE_VERSION`；`CHANGELOG.md` 最上方加 `## [x.y.z] - YYYY-MM-DD`；`uv sync --reinstall-package mlverify` 後跑全套與 ruff；commit `chore(release): vx.y.z` → PR → CI 綠 → 合併 → 在合併 commit 上 `git tag -a vx.y.z <合併 commit> -m "mlverify x.y.z"` → `git push origin vx.y.z` → PyPI 核准 → `gh release create vx.y.z --verify-tag --title "mlverify x.y.z" --notes-file <該版段落>`。
- 推任何 `v*` tag 之前：`gh api repos/eric20041027/mlverify/environments/pypi` 要回得出來（沒有它，GitHub 會自建一個沒有保護的 environment，上傳不等人核准）。
- 合併：CI 在 PR 的 head 上全綠才合併，`gh pr merge N --merge --match-head-commit <完整 sha>`；只讀一次狀態，不輪詢。`main` 有 branch protection（strict、要求對話解決）。
- git：一件事一個 commit（`type(scope): 說明`），不用 `git add -A`，不 rebase 或 force-push 已推的分支（要跟上 main 就 merge），commit 與 PR 不加 co-author trailer。commit 前 `uv run ruff check .` 與 `uv run ruff format --check .`；不對 markdown 跑 ruff format；檔案用 LF。
- 不碰：`projects/`；真實資料根目錄（`C:/vcp-data`、`C:/mlverify-data`）底下的檔案，只能跑唯讀命令；`fix/open-minors`、`feat/html-report`、`fix/report-minors` 三條分支；`C:/ctxcue-lab/vcp` 的程序。
- 給外人看的文字（README、CHANGELOG、Release、草稿）用專業語氣：沒有標語、修辭收尾句、宣傳字眼；每個數字與事實要能在 repo 裡查到。
- `CLAUDE.md` 與 `AGENTS.md` 逐位元相同；skill 改一邊要複製到 `.agents/skills`。
- 這台機器的工具輸入會解碼反斜線跳脫：腳本裡要寫反斜線、CR、LF 時用 `chr(92)`、`chr(13)`、`chr(10)` 組。

## Review Focus

1. **舊版讀到新紀錄。** `C:/vcp-data` 改給 mlverify 1.0 用之後，舊版 vcp（RSNA 的 v0.14.0、v0.8.1 worktree）讀到 1.0 寫的紀錄會 FAIL `newer_format`。期待：A2 只跑唯讀命令，並證明根目錄底下沒有檔案被改；第一次寫入之前，在後記寫明舊版不再寫這個根目錄。（A2 第 3 步）
2. **POSIX 不受 C1 影響。** POSIX 的 `shutil.which` 本來就不找目前資料夾。期待：C1 在 POSIX 上找到 PATH 裡的程式，結果與改之前相同；Linux 的 CI 照舊綠。（C1 的 `test_resolve_program_finds_a_program_on_path_on_posix`）
3. **使用者設定的 `kaggle_command`。** `submit.yaml` 可以寫 `kaggle_command: ["C:/tools/kaggle.exe"]` 這種帶路徑的值。期待：帶路徑的照原樣用，只有不帶路徑的名字才去 PATH 找。（C1 的 `test_resolve_program_keeps_a_path_as_given`）
4. **合併到推 tag 之間 README 的下載網址是 404。** rc2 的 README 指向 `v1.0.0rc2` 的 quickstart，tag 推上去之前那個網址不存在。期待：合併後立刻推 tag；C4 的 curl 驗證排在 tag 之後。（C4 第 9 步）
5. **1.0.0 的條目要寫明承諾的契約**（spec 第 9 節第 7 條），只寫「與 rc2 相同」不算。期待：`## [1.0.0]` 那一段有「### 1.0 承諾的契約」小節。（D2 的 `test_the_1_0_0_entry_states_the_promised_contract`）

---

## A. 這台機器（W9 第 9 步）

2026-12-10 查到的現況：`C:/vcp-data` 存在、`C:/mlverify-data` 不存在；`MLVERIFY_DATA_ROOT` 與 `VCP_DATA_ROOT` 都沒設；Claude Code 裝的是 `vcp@vision-contest-pipeline`；主 checkout（`~/Desktop/Vision-contest-pipeline`）在 `main` 的 `3312f85`，落後 `origin/main` 233 個 commit（還沒改名），沒有追蹤檔的改動、1 個未追蹤檔。

### Task A1：主 checkout 跟上 main

**Files:** 無（改的是主 checkout 的工作樹與 `.venv`）。使用者同意後才做：這會把主 checkout 從 vcp 換成 mlverify。

- [ ] **Step 1：確認可以快轉**

Run: `git -C ~/Desktop/Vision-contest-pipeline status --short --untracked-files=no` 與 `git -C <同上> merge-base --is-ancestor HEAD origin/main`
Expected: 第一個沒有輸出；第二個 exit 0。不是的話停下來問。

- [ ] **Step 2：快轉並重建 venv**

Run: `git -C <主 checkout> pull --ff-only origin main`，再在主 checkout 裡 `uv sync --frozen`
Expected: HEAD 等於 `origin/main`；`.claude/skills/` 底下是十個 `mlverify-*`。

- [ ] **Step 3：驗證**

Run: 在主 checkout 裡 `uv run mlverify version`
Expected: 印出 `1.0.0rc1+g<origin/main 的 sha>`，沒有 `.dirty`。

### Task A2：資料根目錄（決定 1）

- [ ] **Step 1：使用者設環境變數**（使用者在自己的 PowerShell 跑；這個 app 裡設的只有它自己看得到）

```powershell
[Environment]::SetEnvironmentVariable('MLVERIFY_DATA_ROOT', 'C:/vcp-data', 'User')
```

之後重開 Claude 桌面版與終端機，新的程序才讀得到。

- [ ] **Step 2：在草稿區放一個時間戳檔**

Run: `touch <草稿區>/a2-stamp`

- [ ] **Step 3：只跑唯讀命令**

Run: 主 checkout 裡 `uv run mlverify artifact status`，與 `find C:/vcp-data -newer <草稿區>/a2-stamp -print -quit`
Expected: VERDICT 是 `status=OK` 或 `WARN`，沒有 `renamed:`；`find` 沒有輸出（沒有檔案被改）。

- [ ] **Step 4：記錄**

在後記 W9 第 9 步後面記：設了什麼、哪一天、驗證結果；寫明 RSNA 的舊版 worktree 從此不再寫 `C:/vcp-data`（它們用自己工作區裡的 `vcp-data`）。這筆紀錄跟著 C4 的分支進 repo。

### Task A3：Claude Code plugin

- [ ] **Step 1：使用者在終端機換 plugin**（設定是使用者的）

```powershell
claude plugin uninstall vcp@vision-contest-pipeline
```
```powershell
claude plugin marketplace remove vision-contest-pipeline
```
```powershell
claude plugin marketplace add eric20041027/mlverify
```
```powershell
claude plugin install mlverify@mlverify
```

- [ ] **Step 2：驗證**

Run: `grep -o -E '"(vcp|mlverify)@[^"]*"' ~/.claude/plugins/installed_plugins.json | sort -u`
Expected: 只有 `"mlverify@mlverify"`。開一個新 session，skill 清單裡有 `mlverify:mlverify-orientation`，沒有 `vcp:`。

- [ ] **Step 3：記錄**：W10 檢查表的「照 README 的兩行裝 plugin」在這台機器上成立（不是乾淨的電腦，照實寫）。

### Task A4：RSNA 的 venv（決定 2）

不動。在後記 W9 第 9 步記一行：哪三個 venv、各自的版本、為什麼不升。

---

## B. W10：外掛清單與草稿

### Task B1：更新六份草稿（不進 repo）

**Files:** `~/Desktop/mlverify-launch/00-index.md` 到 `05-answers.md`

草稿寫於 2026-11-28，之後 repo 改名、rc1 上了 PyPI、README 照專業語氣重寫、About 與 social preview 換了。

- [ ] **Step 1：列出過期的字**

Run: `grep -n -E 'decides which score counts|Your agent trains|[{]REPO|[{]OWNER|4333|Vision-contest-pipeline|leakage-proof|第 154 行' ~/Desktop/mlverify-launch/*.md`
Expected（改之前）：00 有 6 處、01 有 2、02 有 2、03 有 1、04 有 3、05 沒有。

- [ ] **Step 2：改寫**
  - repo 一律寫 `https://github.com/eric20041027/mlverify`（`{OWNER}/{REPO_NAME}` 寫 `eric20041027/mlverify`）。
  - 介紹句換成套件描述：「Auditable model evaluation for image-recognition competitions: leakage audits, write-once splits, a sealed holdout, pre-registered model comparisons and a submission ledger.」草稿裡的標語與修辭句一律拿掉。
  - 測試徽章那幾條刪掉（README 已經沒有徽章）；指 README 行號的地方改成指小節名稱。
  - `00-index.md` 的「貼之前要成立的事」：PyPI、repo 公開、About、social preview、Issues 打勾，寫上日期；「repo 要先改的」四件標成已做或不再適用。
  - `01` 的 Anthropic 表單：tag 先填 `v1.0.0rc1`，加一行「1.0.0 之後改成 `v1.0.0`」。
  - `03-show-hn.md` 只留大綱與數字，不寫內文。

- [ ] **Step 3：重跑 Step 1 的 grep**

Expected: 沒有輸出。

- [ ] **Step 4：獨立查核**

派一個查核者（subagent），只給它改過的段落與 `README.md`、`docs/reference/cli.md`、`CHANGELOG.md`、`docs/postmortems/` 的路徑，請它找與 repo 不符的事實、誇大與標語。照它的回報改，改了什麼寫在 `00-index.md` 最後。

### Task B2：投稿（使用者送出）

照 `01-plugin-lists.md` 的順序。每投一個，使用者告訴我日期與連結，我記進 `01` 的「投完記一筆」與後記 W10。

- [ ] Anthropic 官方目錄：claude.ai/directory/manage → Submit new → Plugin bundle；Repository `eric20041027/mlverify`、Plugin path `.claude`、tag `v1.0.0rc1`；按 Validate。Validate 若要求 plugin 資料夾裡也有 LICENSE，做 B3。
- [ ] claudemarketplaces.com：GitHub 登入後到 `/submit` 送 repo。
- [ ] awesome-claude-code：網頁上的 issue 表單，Category 選 `Skills`，Description 由使用者自己寫（`01` 第 3 節列了欄位與可用的事實）。

### Task B3（只在 Validate 要求時做）：plugin 資料夾的 LICENSE

**Files:** Create `.claude/LICENSE`（`LICENSE` 的逐位元複本）

- [ ] **Step 1：加測試** `tests/unit/test_package.py::test_the_plugin_folder_carries_the_license`：斷言 `(ROOT / ".claude" / "LICENSE").read_bytes() == (ROOT / "LICENSE").read_bytes()`。
- [ ] **Step 2：跑它，確認 FAIL**（檔案不存在）。
- [ ] **Step 3：複製檔案，跑它，確認 PASS。**
- [ ] **Step 4：commit** `docs(plugin): ship the license inside the plugin folder`，跟著 C4 的分支走。

### Task B4：Kaggle General 討論區（rc 期間，使用者貼）

使用者把 `02-kaggle-post.md` 用自己的話改過再貼，只貼一篇。貼完我記日期與連結。

---

## C. `1.0.0rc2`

### Task C1：Windows 找外部程式時不找目前資料夾（決定 3）

**Files:**
- Modify: `src/mlverify/core/proc.py`（新函式 `resolve_program`；`_kill_tree` 的 taskkill，第 72 行）
- Modify: `src/mlverify/core/build.py:44`、`src/mlverify/code/roots.py:271`、`src/mlverify/code/scan.py:182`、`src/mlverify/train/gitstate.py:104`（git）；`src/mlverify/train/env.py:104`（nvidia-smi）；`src/mlverify/backup/dest.py:23,122,177,196`（rclone）；`src/mlverify/submit/platforms/kaggle.py:83`（kaggle）
- Test: `tests/unit/core/test_proc.py`

不改：`src/mlverify/train/run.py:347`。那裡檢查的是使用者自己的訓練命令，找目前資料夾是刻意的。

**Interfaces:**
- Produces: `resolve_program(name: str) -> str | None`（`mlverify.core.proc`）。`name` 含路徑分隔字元時，是檔案就原樣回傳、不是就回 `None`；不含時只在 `PATH` 裡的絕對路徑目錄找，Windows 上照 `PATHEXT` 補副檔名，永遠不找目前資料夾、不找相對路徑或空的 `PATH` 項目；找不到回 `None`。不是公開 API（不進 `python-api.md`）。
- 呼叫端一律執行 `resolve_program` 回傳的絕對路徑，不再把不帶路徑的名字交給 `subprocess`（Windows 的 `CreateProcess` 也會找目前資料夾）。找不到時沿用各處現有的失敗與 `reason=` 字（`rclone_not_found:`、`kaggle_not_found:` 等），status 不變。

- [ ] **Step 1：寫失敗的測試**

```python
@pytest.mark.skipif(sys.platform != "win32", reason="the current-folder lookup is Windows behaviour")
def test_resolve_program_skips_the_current_folder_on_windows(tmp_path, monkeypatch):
    here, on_path = tmp_path / "here", tmp_path / "bin"
    here.mkdir(); on_path.mkdir()
    (here / "git.exe").write_bytes(b"")
    (on_path / "git.exe").write_bytes(b"")
    monkeypatch.chdir(here)
    monkeypatch.setenv("PATH", str(on_path))
    assert resolve_program("git") == str(on_path / "git.exe")

@pytest.mark.skipif(sys.platform != "win32", reason="the current-folder lookup is Windows behaviour")
def test_resolve_program_finds_nothing_that_is_only_in_the_current_folder(tmp_path, monkeypatch):
    (tmp_path / "rclone.exe").write_bytes(b"")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("PATH", "")
    assert resolve_program("rclone") is None

@pytest.mark.skipif(sys.platform == "win32", reason="POSIX lookup")
def test_resolve_program_finds_a_program_on_path_on_posix(tmp_path, monkeypatch):
    exe = tmp_path / "git"
    exe.write_bytes(b"#!/bin/sh\n")  # 實作時：這一行的換行用 chr(10) 組，見 Global Constraints
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    assert resolve_program("git") == str(exe)

def test_resolve_program_keeps_a_path_as_given(tmp_path):
    exe = tmp_path / "kaggle.exe"
    exe.write_bytes(b"")
    assert resolve_program(str(exe)) == str(exe)
    assert resolve_program(str(tmp_path / "missing.exe")) is None

def test_kill_tree_runs_taskkill_from_the_system_folder(monkeypatch):
    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("SystemRoot", "C:/Windows")
    monkeypatch.setattr(subprocess, "run", lambda args, **kw: calls.append(args))
    _kill_tree(FakeProc(pid=4321))   # FakeProc：只有 pid 的替身，寫在測試檔裡
    assert Path(calls[0][0]) == Path("C:/Windows/System32/taskkill.exe")

def test_external_programs_are_found_through_resolve_program():
    """No call site outside core/proc.py and train/run.py looks a program up with shutil.which."""
    hits = {
        p.relative_to(SRC).as_posix()
        for p in SRC.rglob("*.py")
        if "shutil.which(" in p.read_text(encoding="utf-8")
    }
    assert hits <= {"core/proc.py", "train/run.py"}
```

`SRC = Path(mlverify.__file__).parent`；`FakeProc` 是只帶 `pid` 的 dataclass，都寫在測試檔頂端。

- [ ] **Step 2：跑測試，確認失敗**

Run: `uv run pytest tests/unit/core/test_proc.py -q -o addopts=""`
Expected: FAIL，`resolve_program` 不存在（ImportError）。

- [ ] **Step 3：實作 `resolve_program`，改 `_kill_tree` 與七個呼叫端**

taskkill 用 `<SystemRoot>/System32/taskkill.exe`（`SystemRoot` 沒設時用 `C:/Windows`）。rclone 在 `dest.py` 的 `RCLONE` 留著名字，執行前解析成路徑；kaggle 照 Interfaces 處理 `kaggle_command[0]`。

- [ ] **Step 4：跑相關測試，確認通過**

Run: `uv run pytest tests/unit/core tests/unit/backup tests/unit/submit tests/unit/train tests/unit/code -q -o addopts=""`
Expected: 全過（Windows 上 POSIX 那一個 skip）。

- [ ] **Step 5：全套與 lint**

Run: `uv run pytest --cov=mlverify -q` 與 `uv run ruff check . && uv run ruff format --check .`
Expected: 0 failed；ruff 兩個都 exit 0。Linux 由 CI 驗；要先看可以照記憶裡的 WSL 做法跑。

- [ ] **Step 6：commit**

```bash
git add src/mlverify/core/proc.py src/mlverify/core/build.py src/mlverify/code/roots.py src/mlverify/code/scan.py src/mlverify/train/gitstate.py src/mlverify/train/env.py src/mlverify/backup/dest.py src/mlverify/submit/platforms/kaggle.py tests/unit/core/test_proc.py
git commit -m "fix(proc): never look an external program up in the current folder"
```

- [ ] **Step 7：獨立審查**：派一個審查者（subagent）讀 diff，重點是 Windows 的 `PATHEXT`、帶路徑的 `kaggle_command`、POSIX 不變。分支 `fix/windows-program-lookup`，本計畫檔當第一個 commit 一起帶上；push 與 PR 等使用者說好。

### Task C2：Dependabot 的 action 更新（決定 5）

**Files:** Create `.github/dependabot.yml`

- [ ] **Step 1：寫檔**：`version: 2`；一個 `updates` 項目，`package-ecosystem: github-actions`、`directory: /`、`schedule.interval: monthly`。
- [ ] **Step 2：驗證**：`uv run python -c "import yaml,sys; d=yaml.safe_load(open('.github/dependabot.yml')); assert d['updates'][0]['package-ecosystem']=='github-actions'"` exit 0。
- [ ] **Step 3：commit** `ci: let Dependabot propose action pin updates monthly`，放在 C4 的分支上（裁決：repo 設定與發版 commit 同一個 PR，省一輪 37 分鐘的 CI；它仍然是自己一個 commit）。

### Task C3：rc2 之前的資安掃描

C1 合併之後、C4 之前，對 `main` 掃一次，工具與範圍同 2026-12-08（後記 W9「發版前的資安掃描」的表）：pip-audit 2.10.1（`uv export` 出的 lock 與重新解出的相依，PyPI 與 OSV）、bandit 1.9.4（`src`、`scripts`、`examples`）、semgrep 1.187.0（WSL，`--metrics=off`）、zizmor 1.33.1（`--offline`）、gitleaks 8.30.1（所有 ref 的歷史）、cisco-ai-defense 的 skill-scanner 2.3.2（不連網的規則分析）。工具用 `uvx` 跑在暫時環境，不裝進專案；gitleaks 的執行檔下載前問使用者，下載後對 GitHub 發行頁的 sha256。

- [ ] **Step 1：跑六個工具**，輸出放草稿區。
- [ ] **Step 2：逐筆判讀**：跟 12/8 相同、已有理由的照舊；新的每筆寫修或不修與理由。
- [ ] **Step 3：要修的各開一條 `fix/…` 分支**（先寫失敗的測試），合併後才做 C4。
- [ ] **Step 4：記錄**：後記 W9 加一小節「1.0.0rc2 前的資安掃描」，格式同 12/8 那節。

### Task C4：發 `1.0.0rc2`

**Files:**
- Modify: `src/mlverify/__init__.py:3`、`.claude/.claude-plugin/plugin.json:3`、`tests/unit/test_package.py:11`
- Modify: `CHANGELOG.md`（最上方加條目）
- Modify: `README.md` 與 `README.zh-TW.md` 第 61 行（quickstart 網址的 tag）、第 275 行（`pip install "mlverify==…"`）、第 303 行（目前版本那一句）
- Modify: `docs/handover/HANDOVER.md:20,28,29`、`docs/handover/CODEX_PROMPT.md:30`（版本那幾行）
- Modify: `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md`（A、B 的紀錄；「rc 期間的修正」加 C1）

- [ ] **Step 1：先改測試**：`EXPECTED_CANDIDATE_VERSION = "1.0.0rc2"`。
- [ ] **Step 2：跑它，確認失敗**：`uv run pytest tests/unit/test_package.py -q -o addopts=""` → FAIL（版本與 CHANGELOG 最新條目不一致）。
- [ ] **Step 3：改版本與條目**：`__version__` 與 `plugin.json` 改成 `1.0.0rc2`；CHANGELOG 加 `## [1.0.0rc2] - <發版日>`：
  - 開頭一段：rc 期間的修正，1.0.0 會與最後一個 rc 的程式相同。
  - `### Fixed`：`eval judge` 與 `eval report` 給人看的分數行改成四位有效數字，VERDICT 與 `--json` 照舊完整（只用文字解析這兩行的人會看到不同的字）；Windows 上 mlverify 不再到目前資料夾找 `git`、`rclone`、`kaggle`、`nvidia-smi`、`taskkill`（C1），找不到時的 `reason=` 字與 status 不變；C3 修的項目。
  - `### Changed`：PyPI 的套件描述換成新的一句；README 改寫，不再放圖。
  - `### Repository`：Dependabot 每月提 action 釘點更新（C2）；改名腳本的 README 遮罩容許 CRLF（只在 repo 裡，不在發行檔）。
- [ ] **Step 4：README、HANDOVER、CODEX_PROMPT 的版本字樣改成 `1.0.0rc2`**；README 的 `pip install` 與 quickstart 網址同步。
- [ ] **Step 5：重建 metadata 並跑全套**：`uv sync --reinstall-package mlverify`、`uv run pytest --cov=mlverify -q`、ruff 兩個 → 全過。
- [ ] **Step 6：commit** `chore(release): v1.0.0rc2`（`git add` 逐檔列出）。
- [ ] **Step 7：push、開 PR**（使用者說好）；CI 綠了、使用者叫我看時合併。
- [ ] **Step 8：推 tag**（使用者說好）：先查 `pypi` environment，再在合併 commit 上打 `v1.0.0rc2`、push。使用者在 Actions 頁核准 `pypi` 部署。
- [ ] **Step 9：上傳之後驗證**：乾淨的 3.11 與 3.14 venv 裡 `pip install "mlverify==1.0.0rc2"`，`mlverify version` 印 `1.0.0rc2`；`curl -LO https://raw.githubusercontent.com/eric20041027/mlverify/v1.0.0rc2/examples/quickstart.py` 後跑完是 PASS；PyPI 頁面沒有破圖。
- [ ] **Step 10：GitHub Release**（使用者說好）：`gh release create v1.0.0rc2 --verify-tag --prerelease --title "mlverify 1.0.0rc2" --notes-file <條目>`。
- [ ] **Step 11：記錄**：tag、上傳、驗證、Release 的時間記進後記，開一個 docs PR（同 #88 的做法）。

### Task C5：rc 期間（到 2027-01-04）

只修回報的問題。每一件：記進後記「rc 期間的修正」、先寫失敗的測試、修、PR；修了程式就照 C4 發下一個 rc。Kaggle 貼文（B4）在這段時間。

---

## D. `1.0.0`（2027-01-05）

### Task D1：發版前檢查

- [ ] **Step 1：程式與最後一個 rc 相同**

Run: `git diff --stat v1.0.0rcN origin/main -- src pyproject.toml`（N 是最後一個 rc）
Expected: 沒有輸出。有輸出就停：那是沒發過 rc 的程式，要先發下一個 rc。

- [ ] **Step 2：重跑 pip-audit 與 gitleaks**（相依的漏洞公告與新 commit 在這段時間可能變了）。新發現的照 C3 處理；要改程式就回到 C5。

### Task D2：發版 commit

**Files:** 同 C4 的清單，版本改成 `1.0.0`；另改 `tests/unit/test_package.py`（新測試）。

- [ ] **Step 1：寫失敗的測試**

```python
def test_the_1_0_0_entry_states_the_promised_contract():
    text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    entry = text.split("## [1.0.0] - ", 1)[1].split("## [", 1)[0]
    assert "### 1.0 承諾的契約" in entry
```

並把 `EXPECTED_CANDIDATE_VERSION` 改成 `"1.0.0"`。

- [ ] **Step 2：跑它，確認失敗**（沒有 `## [1.0.0]` 條目，`IndexError`）。
- [ ] **Step 3：寫條目與改版本**：`## [1.0.0] - 2027-01-05`，內容是：一段說明（第一個正式版，程式與 `1.0.0rcN` 相同）、`### 1.0 承諾的契約`（從 rc1 條目的同名小節複製，rc 期間有改的地方照改）、rc2 到 rcN 的變更摘要、指向 rc1 條目的完整清單。`__version__` 與 `plugin.json` 改成 `1.0.0`。
- [ ] **Step 4：README 與交接文件**：版本字樣改成 `1.0.0`；「Project status」第一句改成「MLverify 1.0.0 is the first stable release.」（中文版同義）；「Migrating from vcp」最後一句照舊指 1.0.0rc1 的條目（完整清單在那裡）。
- [ ] **Step 5：全套與 lint**（同 C4 第 5 步）。
- [ ] **Step 6：commit** `chore(release): v1.0.0`。
- [ ] **Step 7：push、PR、合併、tag、PyPI 核准、驗證**：同 C4 第 7 到 9 步，版本是 `1.0.0`；乾淨的 venv 照 spec 第 9 節第 1 條用 3.11、3.12、3.13、3.14 四個版本，另加 `pip install mlverify`（不指定版本）裝到 `1.0.0`。
- [ ] **Step 8：GitHub Release，不加 `--prerelease`**：Latest 從 `v0.18.0` 換成 `v1.0.0`。
- [ ] **Step 9：Anthropic 目錄**：使用者把列表的 tag 換成 `v1.0.0`（或確認它的自動驗證抓到新版）。

### Task D3：發版當天的貼文（使用者）

- [ ] Show HN：使用者照 `03-show-hn.md` 的大綱自己寫內文與回覆。
- [ ] 隔幾個小時：r/ClaudeAI（`04-reddit.md`，用自己的話改過）。
- [ ] 隔天：r/MachineLearning（`[P]`）或 r/Python（Showcase）擇一。
- [ ] 每貼一則，我記日期與連結進後記 W10。

---

## E. 1.0.0 之後

### Task E1：刪 rc1 的 PyPI 頁面用的六張圖

1.0.0 上了 PyPI 之後才做：PyPI 的專案首頁從此顯示 1.0.0 的說明，裡面沒有圖。代價：1.0.0rc1 那一頁的圖從此破掉，寫進後記。

**Files:**
- Delete: `docs/assets/readme/hero.svg`、`section-01-see-it.svg`、`section-02-agent.svg`、`section-03-why.svg`、`section-04-how.svg`、`section-05-use.svg`
- Delete: `tests/unit/test_readme_assets.py`

- [ ] **Step 1：確認沒有別處引用**：`git grep -n -E 'docs/assets/readme|hero[.]svg|section-0[1-5]' -- . ':!docs/superpowers' ':!CHANGELOG.md'` 只列出 `tests/unit/test_readme_assets.py`。
- [ ] **Step 2：刪檔，跑** `uv run pytest tests/unit/test_rename_to_mlverify.py tests/unit/test_check_dist.py -q -o addopts=""` → 全過；全套與 ruff → 全過。
- [ ] **Step 3：commit** `docs: drop the images the 1.0.0rc1 PyPI page loaded`，後記記一筆，PR。

### Task E2：追蹤星數與流量（到 2027-01-31）

GitHub 只留 14 天的流量。每次使用者問起或每兩週一次，用 `gh api repos/eric20041027/mlverify` 的 `stargazers_count` 與 `gh api repos/eric20041027/mlverify/traffic/views`（唯讀）讀數字，記進 `00-index.md` 的追蹤表。2027-01-31 對照 spec 的驗收：50 顆星。

---

## 不在這份計畫裡

- `projects/rsna-knee/requirements-training.txt` 的 86 個 Dependabot 警示：那是那場比賽 venv 的凍結紀錄，不改（`projects/` 不碰）。
- 後記「凍結前的格式項」與 W2 的開放待辦：都標成 1.x 的 MINOR 或 PATCH，rc 期間只修回報的問題，留到 1.0.0 之後。
- CodeQL 預設設定：2026-12-08 沒有決定，仍由使用者決定。
