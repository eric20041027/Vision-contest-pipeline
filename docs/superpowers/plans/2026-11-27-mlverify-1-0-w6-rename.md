# MLverify 1.0 W6：改名腳本 實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 一支可以重跑的腳本把整個 repo 從 `vcp` 改名成 `mlverify`，跑完之後全套測試照樣通過，repo 裡剩下的每一個 `vcp` 都有列名的理由。

**Architecture:** 腳本分兩半。引擎是通用的（搬路徑、替換位元組、遮住不能換的字、套用少數幾處手寫的改動、最後檢查剩下的 `vcp`），用小型假 repo 做單元測試。規則是這個 repo 專屬的資料（哪些目錄不碰、哪些字不換、哪幾句要手改），靠「在副本上試跑、全套測試全綠」驗證。凡是能在改名前就寫成「改名前後都成立」的東西，都在改名前用一般的 commit 改掉，讓腳本只剩機械替換。

**Tech Stack:** Python 3.11 以上的標準函式庫；`git ls-files` 列檔；`uv lock`、`ruff` 由腳本呼叫（可關）。

**Spec:** `docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md` §4.3、§4.4、§9 第 3、5 項；交接清單在 `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 的「W6 要接手的事」（W4 一節）與「W6 與 W9 要接手的事」（W5 一節）。

## Global Constraints

- 分支 `chore/rename-mlverify`，疊在 `fix/pre-1.0-contract`（b8e10f9）上。2026-12-07 之前不 push、不開 PR。
- 舊紀錄一個位元組都不改。`configs/`、`docs/benchmarks/`、`docs/postmortems/`、`docs/superpowers/`、`docs/audits/`、`docs/skill-evals/`、`projects/`、`docs/reference/commit-map-2026-10.tsv`、`CHANGELOG.md` 既有的條目不碰。
- `IDENTITY_PREFIX = "vcp-code/1\n"` 永遠不改。票號 `VCP-nnn` 不改。
- `src/vcp/core/legacy.py`、`tests/compat_v0170.py`、`tests/compat_v0180.py` 的內容不做替換（`legacy.py` 會跟著目錄搬家，另有兩句 docstring 用手寫的改動處理）。
- 腳本跑第二次不產生任何差異。
- 腳本跑完後，repo 裡剩下的 `vcp`（不分大小寫，內容與路徑都算）每一處都要落在腳本列名的規則裡，否則腳本以 exit 1 結束並列出位置。
- 替換是位元組層級的：不解碼、不動換行字元。
- 腳本只動 git 追蹤的檔案（改名後落在新路徑的同一批檔案），不碰使用者沒加進 git 的檔案，也不動 git index。
- commit 不加 co-author trailer；不用 `git add -A`。
- 每個行為變更先寫失敗的測試；commit 前 `uv run ruff check . && uv run ruff format --check .`。
- 「套用改名」那一個 commit 是腳本產生的。12/7 之後 W1 到 W5 與 W2 合併進 main，這個 commit 要丟掉、在最新的 main 上重跑腳本重新產生。

## 作者的裁決（等使用者覆核）

1. 契約字串一律換成新名字：`vcp_mismatch:` → `mlverify_mismatch:`；VERDICT 的 `child_vcp=` → `child_mlverify=`；`artifact status --json` 的鍵 `vcp_version` → `mlverify_version`；`disk_evidence=vcp` → `disk_evidence=mlverify`；提交台帳的 `source: mlverify`；logger 名 `mlverify`；`[vcp]` 前綴 → `[mlverify]`。
2. 例外的基底類別 `VcpError` → `MLverifyError`（直接丟它的地方，VERDICT 會印 `reason=MLverifyError: …`）。
3. PostgreSQL 的 `WRITER_LOCK_KEY` 從 ASCII `VCPPROV1` 換成 ASCII `MLVERIFY`（`0x4D4C564552494659`）。新舊 schema 不會在同一個 database 並存（`install` 會拒絕），所以新舊 writer 不需要互斥。
4. 腳本放 `scripts/rename_to_mlverify.py`，不是 spec 寫的 `tools/`：spec 寫完之後 W5 開了 `scripts/`，repo 的腳本放同一個目錄。
5. `configs/` 列進「不碰」：裡面是 rsna-knee 真實的紀錄（backup 清單、預登記、台帳）。spec 的清單漏了它。
6. 文件內文的產品名用小寫 `mlverify`（跟現在內文寫小寫 `vcp` 一樣，當成指令名）；內文裡大寫的 `VCP` 換成 `MLverify`。兩份 README 的大小寫由 W7 的草稿決定。
7. 訊息與文件裡的「vcp 0.13.0」這類舊版本的寫法也換成「mlverify 0.13.0」：同一個工具的舊版本，不另外保留舊名字。
8. marketplace 的名字 `vision-contest-pipeline` → `mlverify`，安裝指令變成 `/plugin install mlverify@mlverify`。GitHub repo 名 `Vision-contest-pipeline` 不在這次範圍（repo 改名是對外動作）。
9. 檔名跟著改：十個 skill 目錄 `mlverify-*`、`docs/guides/MLVERIFY_VISUAL_GUIDE.md`、`docs/guides/assets/mlverify-visual-guide/`。「不碰」區裡指向這些舊檔名的連結會斷，照 spec 當成歷史紀錄。
10. 測試用的環境變數也換：`MLVERIFY_TEST_*`、`MLVERIFY_REALDATA_*`。
11. 打錯選項時的 VERDICT 行（followups 第 88 行）：`VERDICT cmd=usage status=ABORT reason=usage: <Click 的訊息>`，exit 仍是 2；`--help` 與沒給參數時顯示的說明不印 VERDICT。`cmd=usage` 是固定值，因為指令還沒被解析出來。
12. 腳本不改 `uv.lock`，改完之後呼叫 `uv lock` 重新產生；`.agents/skills` 由 `.claude/skills` 整份複製。
13. 這台機器上的搬移不由腳本做：`C:/vcp-data` 要不要搬成 `C:/mlverify-data`（或設 `MLVERIFY_DATA_ROOT`）、各訓練 venv 重裝，都是使用者自己的資料與環境，寫進升級說明。

## Review Focus

1. 帶 CRLF 或非 UTF-8 位元組的檔案：替換後換行與其他位元組一個都不能變。測試在 Task 3（`test_substitution_keeps_crlf_and_non_utf8_bytes`）。
2. 第一次跑到一半中斷（檔案已搬、內容還沒換），再跑一次要收斂到同一個結果。測試在 Task 3（`test_a_run_interrupted_after_the_moves_converges`）。
3. 被遮住的字緊貼著要換的字（`VCP-041` 旁邊的 `vcp`、路徑裡含不碰區檔名的連結）：還原後原字不變、旁邊的照換。測試在 Task 3（`test_masked_tokens_survive_next_to_substituted_ones`）。
4. 搬完之後舊目錄留下被忽略的 `__pycache__`：空殼的 `src/vcp/` 會讓 `import vcp` 以 namespace package 的形式成功。腳本要清掉；清不掉就失敗。測試在 Task 3（`test_the_old_package_directory_is_gone_after_the_move`）。
5. 手寫改動的原文在 main 上被改掉（12/7 之後才重跑）：腳本要失敗並指出是哪一條，不能默默略過。測試在 Task 3（`test_a_patch_whose_text_is_gone_fails_and_names_itself`）。

---

### Task 1: 打錯選項時的 VERDICT 行與 entry point

**Files:**
- Modify: `src/vcp/cli.py`（新增 `main`）、`src/vcp/__main__.py`、`pyproject.toml`（`[project.scripts]` 指向 `vcp.cli:main`）
- Modify: `docs/reference/cli.md`（VERDICT 一節補一句）
- Test: `tests/unit/test_cli_usage.py`

**Interfaces:**
- Produces: `vcp.cli.main(argv: Sequence[str] | None = None) -> NoReturn`。它跑 `app`；Click 拒絕命令列時（`click.UsageError`，但不是「沒給參數所以顯示說明」）照舊把用法與錯誤印到 stderr，再印 `VERDICT cmd=usage status=ABORT reason=usage: <訊息>`，以 exit 2 結束。VERDICT 的去處跟 `run_command` 一樣：argv 裡有 `--json` 時到 stderr，否則到 stdout。其餘情況的輸出與 exit code 跟直接呼叫 `app()` 相同。

- [ ] **Step 1:** 寫失敗的測試（子程序跑 `python -m vcp`，因為要看真正的 exit code 與兩個輸出）：
  - `test_an_unknown_option_ends_with_a_usage_verdict_and_exit_2`：`eval status --datset x` → exit 2；stdout 最後一行以 `VERDICT cmd=usage status=ABORT reason=usage:` 開頭且含 `--datset`；stderr 含 `No such option`。
  - `test_a_missing_required_option_ends_with_a_usage_verdict`：`eval status` → exit 2、同樣的 VERDICT 開頭。
  - `test_an_unknown_command_ends_with_a_usage_verdict`：`nosuch` → exit 2、同樣的 VERDICT 開頭。
  - `test_with_json_the_usage_verdict_goes_to_stderr`：`eval status --json --datset x` → stdout 是空的，stderr 最後一行是 VERDICT。
  - `test_help_and_bare_groups_print_no_verdict`：`--help` exit 0、`eval` 與不帶參數的輸出都不含 `VERDICT`。
  - `test_an_ordinary_command_is_unchanged`：`version` → exit 0、最後一行是 `VERDICT cmd=version status=OK`。
- [ ] **Step 2:** 跑測試確認失敗（沒有 usage VERDICT）。
- [ ] **Step 3:** 實作 `main`；`__main__.py` 與 `[project.scripts]` 改呼叫它。
- [ ] **Step 4:** `uv run pytest tests/unit/test_cli_usage.py tests/unit/test_cli.py` 通過；`uv sync` 後 `uv run vcp version` 與 `uv run vcp eval status --datset x` 實際跑一次。
- [ ] **Step 5:** 補 `cli.md`，commit `feat(cli): end a refused command line with a usage VERDICT`。

### Task 2: 改名前的準備（用舊名字寫，改名前後都成立）

**Files:**
- Modify: `src/vcp/artifact/authorization.py`、`src/vcp/code/roots.py`、`src/vcp/core/paths.py`、`src/vcp/train/env.py`、`src/vcp/code/bundle.py`（docstring 不再把新舊兩個名字並排寫成字面值，改成指向 `legacy` 的對照表）
- Modify: `src/vcp/train/run.py`（子程序環境變數的名字改從讀取端的常數取）
- Modify: `tests/conftest.py`（autouse：把每個自己名字的「另一個名字」從環境拿掉）、`tests/integration/conftest.py`（只剩另一個名字的預設資料根目錄時，skip 的理由要說出來）
- Modify: `tests/backup_fixtures.py`（逐行決定：用現在的 model 組出來的紀錄跟著改名；代表舊紀錄的字面值改從 `tests/legacy_names.py` 取）
- Test: `tests/unit/core/test_legacy.py`（新增「寫入端常數站在套件自己的名字那一邊」）

**Interfaces:**
- Produces: `tests/unit/core/test_legacy.py::test_every_writer_constant_is_on_the_side_of_the_package_name`。套件名（`vcp.__name__`，替換後變成 `mlverify.__name__`）等於 `"mlverify"` 時，每個寫入端常數必須是對照表裡的新名字；否則必須是舊名字。改名前後都要通過；腳本漏改任何一個常數，改名後就失敗。

- [ ] **Step 1:** 寫上面那個測試與 `tests/conftest.py` fixture 的測試（設了另一個名字的環境變數時，測試裡 `read_env` 不會丟 `renamed:`）；確認新測試在現況下的結果（常數測試現在就該通過，fixture 的測試該失敗）。
- [ ] **Step 2:** 改 docstring、`train/run.py`、兩個 conftest、`backup_fixtures.py`。
- [ ] **Step 3:** `uv run pytest tests/unit/core tests/unit/train tests/unit/backup tests/unit/code tests/unit/artifact` 通過。
- [ ] **Step 4:** commit `refactor: make the name-dependent docstrings, child env and fixtures rename-proof`。

### Task 3: 腳本的引擎與單元測試

**Files:**
- Create: `scripts/rename_to_mlverify.py`
- Test: `tests/unit/test_rename_to_mlverify.py`（用 `importlib` 依路徑載入，照 `tests/unit/test_check_dist.py` 的做法）

**Interfaces:**
- Produces（`scripts/rename_to_mlverify.py`）:
  - `Patch(path: str, old: bytes, new: bytes)`；`Rules(substitutions, masks, untouched, frozen, head_only, patches, mirrors)`，全部是不可變的資料。`substitutions` 是 `(bytes 正規式, 取代)` 的序列，照順序套；`masks` 是不換的字的正規式；`untouched` 是整個不碰的路徑前綴；`frozen` 是「跟著搬、內容不換」的檔案（改名前的路徑）；`head_only` 是 `{路徑: 正規式}`，只替換該正規式第一次出現之前的部分；`mirrors` 是 `(來源目錄, 目的目錄)`，目的目錄整個由來源複製。
  - `substitute(data: bytes, rules: Rules) -> bytes`、`new_path(rel: str, rules: Rules) -> str`。
  - `rename(root: Path, rules: Rules, *, check: bool = False) -> Report`：`Report.changed`（會動或已動的路徑數）、`Report.leftovers`（`路徑:行號: 內容` 的清單）、`Report.errors`。
  - `main(argv) -> int`：`--root DIR`（預設是腳本所在的 repo）、`--check`（不寫入；有東西會變或有剩餘就 exit 1）、`--no-tools`（不呼叫 `uv lock` 與 ruff）。
  - `RULES`：這個 repo 的規則（Task 4 填）。

- [ ] **Step 1:** 寫失敗的測試。每個測試在 `tmp_path` 建一個小 git repo（`git init`、寫檔、`git add`、commit），用測試自己的小 `Rules`：
  - `test_paths_and_contents_are_renamed`：`src/vcp/a.py` 內容 `from vcp.x import VcpError  # VCP_DATA_ROOT` → `src/mlverify/a.py`，內容 `from mlverify.x import MLverifyError  # MLVERIFY_DATA_ROOT`。
  - `test_a_second_run_changes_nothing`：跑兩次，第二次 `Report.changed == 0`，整棵樹的位元組與第一次相同。
  - `test_check_mode_writes_nothing_and_reports_pending_work`：`check=True` 之後樹不變、`changed > 0`；套用之後再 check，`changed == 0`。
  - `test_substitution_keeps_crlf_and_non_utf8_bytes`：內容 `b"vcp\r\n\xff\xfevcp\r\n"` → `b"mlverify\r\n\xff\xfemlverify\r\n"`。
  - `test_binary_files_are_not_rewritten`：前 8192 位元組內有 NUL 的檔案內容不變。
  - `test_untouched_prefixes_are_neither_moved_nor_rewritten`：`docs/history/vcp-notes.md` 路徑與內容都不變，也不算剩餘。
  - `test_frozen_files_move_but_keep_their_bytes`：`src/vcp/legacy.py` 搬到 `src/mlverify/legacy.py`，位元組不變，不算剩餘。
  - `test_head_only_rewrites_up_to_the_marker`：`CHANGELOG.md` 在第一個 `## [` 之前的 `vcp` 換掉，之後的不換、不算剩餘。
  - `test_masked_tokens_survive_next_to_substituted_ones`：`VCP-041 vcp vcp-code/1 docs/history/vcp-notes.md` → `VCP-041 mlverify vcp-code/1 docs/history/vcp-notes.md`。
  - `test_a_patch_is_applied_once_and_allows_its_own_old_names`：patch 的 `new` 含 `vcp`，套用後那一處不算剩餘；再跑一次不變。
  - `test_a_patch_whose_text_is_gone_fails_and_names_itself`：`old` 與 `new` 都找不到 → `Report.errors` 有一條指出路徑與 `old` 的開頭，`main` 回 1。
  - `test_an_unlisted_leftover_fails_with_its_position`：用「只換小寫」的規則留下一個 `Vcp` → `Report.leftovers == ["a.txt:1: Vcp"]`，`main` 回 1。
  - `test_a_leftover_in_a_path_is_reported`：規則沒有涵蓋的路徑名含 `vcp` → 列為剩餘。
  - `test_the_old_package_directory_is_gone_after_the_move`：`src/vcp/__pycache__/a.pyc`（被 `.gitignore` 忽略）在搬完後連同 `src/vcp/` 一起消失；舊目錄裡有其他沒追蹤的檔案時 `Report.errors` 指出它，不刪。
  - `test_a_run_interrupted_after_the_moves_converges`：先手動把檔案搬到新路徑（內容沒換），再跑 → 結果與一次跑完相同。
  - `test_untracked_files_are_left_alone`：沒加進 git 的 `notes-vcp.txt` 路徑與內容不變，也不算剩餘。
  - `test_mirrors_are_copied_from_their_source`：`.agents/skills` 變成 `.claude/skills` 改名後的複本，舊的 `vcp-*` 目錄消失。
- [ ] **Step 2:** 跑測試確認失敗（模組不存在）。
- [ ] **Step 3:** 實作引擎。列檔用 `git ls-files -z`；每個追蹤的路徑 P 的實際位置是 P（還在）或 `new_path(P)`（已搬）。遮罩的做法：先把遮罩命中的片段換成不含 `vcp` 的佔位符，替換完再換回來。
- [ ] **Step 4:** 測試通過；`uv run ruff check scripts tests/unit/test_rename_to_mlverify.py`。
- [ ] **Step 5:** commit `chore: add the engine of the rename script`。

### Task 4: 這個 repo 的規則，試跑到全綠

**Files:**
- Modify: `scripts/rename_to_mlverify.py`（`RULES`）、`tests/unit/test_rename_to_mlverify.py`（`RULES` 的自我一致性）
- Modify: 改名前要先讓位的原始檔（替換後超過 100 字元的行、其他只能在改名前改的地方）

**規則的起點**（試跑時依結果增減，每一條都要有理由）：

| 種類 | 內容 |
|---|---|
| 替換（照順序） | `Vcp` → `MLverify`；`VCP_` → `MLVERIFY_`；單獨的大寫 `VCP` → `MLverify`；`vcp` → `mlverify`；單獨的 `vision-contest-pipeline`（marketplace 名）→ `mlverify` |
| 不碰的前綴 | `configs/`、`docs/benchmarks/`、`docs/postmortems/`、`docs/superpowers/`、`docs/audits/`、`docs/skill-evals/`、`projects/`、`docs/reference/commit-map-2026-10.tsv`、`uv.lock`、腳本自己與它的測試 |
| 跟著搬、內容不換 | `src/vcp/core/legacy.py`、`tests/compat_v0170.py`、`tests/compat_v0180.py` |
| 只換表頭 | `CHANGELOG.md`：第一個 `## [` 之前 |
| 遮住不換 | `VCP-\d+`；`vcp-code/1`；不碰區裡檔名含 `vcp` 的檔案主檔名；repo 以外的東西的名字（`VCP-PostgreSQL-17`、`vcp-pg17-evidence`，試跑時再補） |
| 手寫的改動 | `WRITER_LOCK_KEY`；`legacy.py` 的兩句 docstring；`cli.md` 那句 `renamed:` 的說明；`__init__` 與 `--help` 的一行介紹 |
| 複製 | `.claude/skills` → `.agents/skills` |

- [ ] **Step 1:** 另開一個工作樹當副本（`.claude/worktrees/w6-trial`，detached），`uv sync`。
- [ ] **Step 2:** 在副本上跑腳本到「剩餘檢查」通過；逐類看 diff（契約字串、路徑、SVG 文字、機器專屬的名字），把該遮的、該手改的補進 `RULES`。
- [ ] **Step 3:** 副本上 `uv lock`、`uv sync`、ruff（`I001` 自動修、`ruff format`）；剩下的 `E501` 回到主工作樹，在改名前把那幾行改短（一個 commit：`style: leave room for the longer name`），再重跑副本。重複到 `ruff check .` 與 `ruff format --check .` 都乾淨。
- [ ] **Step 4:** 副本上跑 `uv run pytest`（3.12）。每個失敗歸因：規則漏了（改 `RULES`）、原始碼不耐改名（在主工作樹用舊名字修成改名前後都成立，照 W4 的規則）、或環境。重複到 0 failed。
- [ ] **Step 5:** `RULES` 的自我一致性測試：每條 `frozen`、`head_only`、patch 的路徑都是追蹤中的檔案（改名前或改名後的路徑）；`untouched` 的前綴都存在；遮罩與替換的正規式都編得過。測試在改名前後都要通過。
- [ ] **Step 6:** 主工作樹（還沒改名）全套測試通過，commit `chore: add the rules of the rename for this repository`。

### Task 5: 套用與驗證

- [ ] **Step 1:** 在主工作樹跑腳本，`uv sync`。再跑一次 `--check`：exit 0、沒有任何差異。
- [ ] **Step 2:** `uv run ruff check . && uv run ruff format --check .`；`diff CLAUDE.md AGENTS.md`；`diff -r .claude/skills .agents/skills`。
- [ ] **Step 3:** `uv run mlverify version`；`uv run python examples/quickstart.py`；`uv build` 後 `uv run python scripts/check_dist.py`（發行名檢查第一次會通過）；`claude plugin validate`（有的話）。
- [ ] **Step 4:** commit（`git add -u` 加上腳本列出的新路徑）：`chore: rename vcp to mlverify (generated by scripts/rename_to_mlverify.py)`。
- [ ] **Step 5:** 四個版本的全套測試（3.11、3.12、3.13、3.14），由主控在背景跑。
- [ ] **Step 6:** spec §9 第 3、5 項逐項對：0.17.0 與 0.18.0 的紀錄 fixture 讀得動；腳本第二次沒有差異；剩下的 `vcp` 都有列名的理由（把腳本印的分類統計記進後記）。

### Task 6: 審查與後記

- [ ] **Step 1:** 一位獨立審查者（最強的模型）拿書面簡報審整個分支：規則有沒有漏、契約字串、舊紀錄是否真的沒被動到、升級路徑。有 Critical / Important 就修，同一位審查者複審。
- [ ] **Step 2:** 後記 `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 新增「W6 改名腳本」一節：四版本結果、執行期的裁決、12/7 之後重跑的步驟、給 W7 與 W9 的事（升級說明：資料根目錄、環境變數、訓練 venv、PostgreSQL database、plugin 重新安裝）、開放待辦。注意後記在「不碰」區，寫在套用之後，內文照實寫新舊名字。
- [ ] **Step 3:** commit `docs: record the W6 rulings, results and the re-run steps`。
