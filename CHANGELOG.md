# Changelog

mlverify 的每個 release 一條，最新在最上面。格式依 [Keep a Changelog](https://keepachangelog.com/zh-TW/1.1.0/)，版本依 [SemVer](https://semver.org/lang/zh-TW/) 排序、依 PEP 440 書寫（SemVer 的 `1.0.0-rc.1` 寫成 `1.0.0rc1`）。1.0 起，「版本規則」寫的契約是對外的承諾。

## 版本規則

- **1.0 承諾的契約**：既有欄位的意思、既有的 VERDICT 欄位、既有的 `reason=` 字、exit code 的類別（0 = OK 或 WARN、1 = FAIL、2 = ABORT）、產物的佈局與 manifest、紀錄與台帳的形狀，以及 `docs/reference/python-api.md` 列出的公開 Python API（訓練腳本的 `Session` 與存取器、`ArtifactWriter`、`--plugin` 用的六個 `register_*` 與 Protocol：名稱、參數、欄位）。訊息措辭（`reason=` 字後面的說明）與人看的輸出不在承諾內；清單以外的 Python 模組與名稱都算內部。
  - 同一個 `reason=` 字永遠對應同一個 status。沒有字的失敗，status 不在承諾內；之後的 MINOR 可以給它一個字。
  - 舊版讀到它解析成固定欄位的紀錄（台帳列、卡、yaml、manifest、產物裡的 JSON 文件、`history.jsonl` 的事件）含有它不認得的欄位、事件，或更高的 `schema_version` 時，需要那份紀錄的命令 FAIL，`reason=` 的字是 `newer_format`；只列狀態的 `eval status` 與 `next` 把這樣的 run 卡（`next` 還有 `submit.yaml`）算成讀不動並以 WARN 結束。例外見 `docs/reference/cli.md` 開頭；讀不動的其他情況照舊。
  - VERDICT 的文法見 `docs/reference/cli.md`。`--json` 的 `cmd`、`status`、`fields` 在承諾內，`result` 不在。
  - 內建的登記項名稱可以在 MINOR 新增；與它同名的外掛會在載入時失敗，要改名。
- **MAJOR（`X.0.0`）**：改掉承諾裡的任何一項，或移除命令、選項、欄位。對 Python API，是移除或改名清單上的名稱、參數、欄位，新增必填的參數或欄位，選用的變成必填，改預設值，或 Protocol 多一個成員、Protocol 方法多一個框架會傳的參數（全文在 `docs/reference/python-api.md`）。
- **MINOR（`1.N.0`）**：新增欄位、事件、命令、選項、`reason=` 字、登記表項目、公開的 Python 名稱、使用者呼叫的函式多一個有預設值的參數、選用欄位，或新增擋捷徑的拒絕（1.x 接受的輸入之後可能拒絕，但一律用新的 `reason=` 字，不借用、不改既有字的意思）。讀舊產物的人靠這個數字判斷「有沒有新東西」；舊版讀到新版寫的紀錄仍然可能 FAIL。
- **PATCH（`1.N.P`）**：不改寫入位元組、不改契約的修正——bug、訊息措辭、效能、測試、文件、內部重構。
- **候選版（`X.Y.ZrcN`）**：正式版之前先發；rc 期間的修正發下一個 rc，正式版與最後一個 rc 的程式相同，只改版本號與條目。
- **1.0 之前（`0.N.P`）**：MINOR 就是契約改變（寫進產物或台帳的內容或語意、命令與選項、VERDICT 欄位、exit code、`reason=` 字彙、登記表項目），PATCH 是其餘修正；1.0.0 留到 2026-09-11 稽核的 Wave 1（1a、1b、1c）全部落地之後，1c 隨 0.18.0 發出。
- **產物記的 `mlverify_version` 是 build string**。`<version>` 是 `X.Y.Z` 或 `X.Y.ZrcN`（`N` 從 1 起、不帶前導零；不收 `a`、`b`、`dev`、`post`）。版本依 `1.0.0rc1 < 1.0.0rc2 < 1.0.0` 排序，由 `mlverify.core.build.release_key` 比較。已發版的 wheel 或 git 未追蹤的副本只寫 `<version>`，從 checkout 執行寫 `<version>+g<40 位小寫 hex commit>`。若該 checkout 的 repo 有未提交變更，再加 `.dirty`（刻意過度回報，因為 commit 已不能完整描述跑過的程式碼）。`mlverify version` 印同一字串，`mlverify.core.build.parse_build_string` 解析它。
- **2026-10 的歷史改寫**：GitHub 上的歷史在 0.12.0 之後改寫過一次，拿掉了 307 個 `Co-Authored-By` trailer；481 個 commit 的檔案樹、作者與時間都沒變，但 hash 全部改了。改寫前寫下的 build string（`<version>+g<舊 hash>`），以及本檔與其他文件引用的舊 hash，用 `docs/reference/commit-map-2026-10.tsv`（舊 hash、新 hash、日期、標題）對到新 hash；表只含 main 的歷史，從沒進 main 的分支 commit 不在裡面。`mlverify version` 與產物格式都不變。
- **發版步驟**（一個 commit 一個 tag）：
  1. 改 `src/mlverify/__init__.py` 的 `__version__`——它是唯一來源，`pyproject.toml` 以 `[tool.hatch.version]` 動態讀它，`uv.lock` 不記版本字面值。同一個 commit 把 Claude Code plugin 的 `.claude/.claude-plugin/plugin.json` 的 `version` 改成同一個號碼（`tests/unit/test_skills_plugin.py` 會擋住不一致），別的專案才會收到新版 skill。
  2. 在本檔最上方加一條 `## [x.y.z] - YYYY-MM-DD`，列 Added / Changed / Fixed / Removed 與影響的層。
  3. `uv sync --reinstall-package mlverify`（editable 安裝的 metadata 不會因 `__init__.py` 改動自動重建），再 `uv run pytest --cov=mlverify`（`tests/unit/test_package.py` 會擋住 `__version__`、安裝 metadata 與本檔最新條目三者不一致）與 `uv run ruff check . && uv run ruff format --check .`。
  4. commit（`chore(release): vx.y.z`）、開 PR、CI 綠了合併（`main` 有 branch protection 而且是 strict，不能直接推）、在**合併 commit** 上 `git tag -a vx.y.z <合併 commit> -m "mlverify x.y.z"`、`git push origin vx.y.z`，再以本檔該版的段落建 GitHub Release：`gh release create vx.y.z --verify-tag --title "mlverify x.y.z" --notes-file <該版段落>`（repo 首頁的 Releases 欄才會跟上；0.15.1 以前的 tag 在 2026-10-24 一次補齊）。推 `v*` tag 會觸發 `Publish`，建置並檢查 wheel 與 sdist。發行名與 tag 的檢查通過後，`Publish` 在 GitHub 的 `pypi` environment 等人核准，核准後才上傳到 PyPI。
- **PyPI 的一次性設定（改名後推第一個 `v*` tag 前，使用者自己做）**

  在 PyPI 建 pending publisher，project 填 `mlverify`，owner、repo 填屆時的 GitHub 擁有者與 repo 名，workflow 填 `publish.yml`，environment 填 `pypi`。在 GitHub 先建 `pypi` environment、設必要的核准者，並把部署限制在符合 `v*` 的 tag。若等到 job 第一次引用它，GitHub 會直接建立一個沒有保護規則的 environment。
- 產物不可改寫（專案鐵則）：舊版本寫下的版本欄位（1.0 之前是 `vcp_version`）永遠留著，本檔是它們的解析路徑。

## [1.0.0rc2] - 2026-12-11

1.0.0 的第二個候選版，只有 1.0.0rc1 之後的修正。承諾的契約與 1.0.0rc1 的條目相同（見下一條的「1.0 承諾的契約」）；
從 1.0.0rc1 升上來不必做任何事，紀錄的格式沒有變。1.0.0 預定 2027-01-05，程式與最後一個 rc 相同，只改版本號與條目。

### Fixed

- **Windows 不再到目前資料夾找外部程式**（`core/proc.py`）。Python 3.12 起的 `shutil.which` 與 Windows 的
  `CreateProcess` 都先找目前資料夾，所以能在跑 mlverify 的資料夾放 `git.exe` 或 `rclone.exe` 的人，就能讓 mlverify
  執行它。現在 `git`、`rclone`、`kaggle`、`nvidia-smi` 只從 `PATH` 裡的絕對路徑找，`taskkill` 用
  `%SystemRoot%\System32\taskkill.exe` 的完整路徑。帶路徑的值（例如 `submit.yaml` 的 `kaggle_command`）照原樣用。
  找不到時的 `reason=` 字與 status 不變。
  - `PATH` 裡的相對路徑與空的項目指回目前資料夾，在每個平台都略過。POSIX 的 `shutil.which` 本來就不找目前資料夾，
    在 POSIX 上不同的只有這一點。
  - Windows 上不帶路徑的名字只找 `<名字>.exe`，與 `CreateProcess` 相同，不會找到 `.cmd` 或 `.bat` 包裝檔（cmd.exe 會
    重新解析它的每個參數）。只有 `kaggle.cmd` 這類包裝檔的人，要在 `kaggle_command` 寫它的完整路徑；1.0.0rc1 在這種
    情況下同樣啟動不了它。
- **`eval judge` 與 `eval report` 給人看的分數行改成四位有效數字**（`cli_eval.py`）：`baseline=0.6833` 取代
  `baseline=0.6833333333333333`，`t` 照舊是兩位小數。VERDICT 行、`--json`、readings 與 judgements 照舊是完整的值；
  `eval measure`、`eval anchor`、`eval sigma` 的讀數行與 `eval report` 上半的讀數行也不變。用文字解析這兩種行的人會
  看到不同的字。

### Changed

- PyPI 的套件描述換成 `pyproject.toml` 的新句子：「Auditable model evaluation for image-recognition competitions:
  leakage audits, write-once splits, a sealed holdout, pre-registered model comparisons and a submission ledger.」
- 兩份 README 改寫成平鋪直敘的說明，不再放圖。`docs/assets/readme/` 留下六張圖，因為 1.0.0rc1 在 PyPI 上的說明從
  `main` 載入它們；1.0.0 上了 PyPI 之後刪掉（`tests/unit/test_readme_assets.py` 在那之前守著它們）。

### Repository（只在 repo 裡，不在發行檔）

- `.github/dependabot.yml`：Dependabot 每月提一次 workflow 裡 action 釘點的更新 PR，新版發出滿 7 天才提；Python
  相依照舊由 `uv.lock` 管。
- `scripts/rename_to_mlverify.py`：README 的遮罩也對得上 CRLF 的 checkout（Windows runner 以 CRLF 取出檔案）。
- `nextspec.toml`：終端機 dashboard nextspec 的設定，列出它出現之前就做完的計畫。
- 發版前的資安掃描（2026-12-10）：與 1.0.0rc1 之前那次相同的六個工具與範圍，沒有要修的。逐筆判讀在
  `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 的 W9 一節。

## [1.0.0rc1] - 2026-12-08

1.0.0 的候選版。專案改名為 MLverify：指令、import、PyPI 發行名、環境變數、Claude Code plugin 與十個 skill
一律是 `mlverify`。另外收掉 1.0 凍結前的契約項，加上 `mlverify next`、Python 3.11 支援與 PyPI 發行。設計見
`docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md`，每個工作流的裁決與開放待辦見
`docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md`。從這一版到 1.0.0 之間只修 rc 期間回報的問題；
修正發 `1.0.0rc2`，1.0.0 與最後一個 rc 的程式相同。

### 1.0 承諾的契約

從 1.0.0 起（本候選版就是要讓人試這份承諾）：

- **不變**：既有欄位的意思、既有的 VERDICT 欄位、既有的 `reason=` 字、exit code 的類別（0 = OK 或 WARN、
  1 = FAIL、2 = ABORT）、產物的佈局與 manifest、紀錄與台帳的形狀。要改其中任何一項就是 MAJOR。
- **MINOR 可以新增**：欄位、事件、命令、選項、`reason=` 字、登記表項目。MINOR 也可以新增擋捷徑的拒絕：
  1.x 接受的輸入，之後的 1.x 可能拒絕，但一律用新的 `reason=` 字，不借用、不改既有字的意思。
- **公開的 Python API**：`docs/reference/python-api.md` 列出的名稱、參數、欄位與 Protocol 成員——訓練腳本用的
  `Session`、`MaterializedReader`、`Record`，產物用的 `ArtifactWriter`、`reuse` 與 `DatasetPaths`，`--plugin` 到得了
  的六個登記表（轉換器、指標、σ_p 方法、融合器、writer、impact policy）的 `register_*`、Protocol 與收發的型別，
  `mlverify.core.errors` 的例外與 `mlverify.core.time`。移除或改名、新增必填的參數或欄位、選用的變成必填、改預設值、
  Protocol 多一個成員或 Protocol 方法多一個框架會傳的參數是 MAJOR；新增名稱、使用者呼叫的函式多一個有預設值的
  參數、選用欄位是 MINOR。任務、匯入器、匯出器、解碼器、稽核檢查、平台的登記表在 1.x 只給內建項目用（用到它們的
  命令不收 `--plugin`），不在承諾內；清單以外的模組與名稱也都算內部，包括 `projects/` 裡用到的
  `mlverify.cli_common`、`load_plan`、`export_subset`。
- 舊版讀到新版寫的紀錄，仍然可能 FAIL（跟 0.x 一樣）。
- 訊息措辭（`reason=` 字後面的說明）、人看的輸出、型別標註的寫法與 docstring 不在承諾內。
- 同一個 `reason=` 字永遠對應同一個 status。沒有字的失敗，status 不在承諾內；之後的 MINOR 可以給它一個字。
- 舊版讀到它解析成固定欄位的紀錄（台帳列、卡、yaml、manifest、產物裡的 JSON 文件、`history.jsonl` 的事件）含有它不認得的欄位、事件，或更高的 `schema_version` 時，需要那份紀錄的命令 FAIL，`reason=` 的字是 `newer_format`；只列狀態的 `eval status` 與 `next` 把這樣的 run 卡（`next` 還有 `submit.yaml`）算成讀不動並以 WARN 結束。例外見 `docs/reference/cli.md` 開頭；讀不動的其他情況照舊。
- VERDICT 的文法見 `docs/reference/cli.md`。`--json` 的 `cmd`、`status`、`fields` 在承諾內，`result` 不在。
- 內建的登記項名稱可以在 MINOR 新增；與它同名的外掛會在載入時失敗，要改名。

### 從 0.18 升上來

改名不搬動任何紀錄：0.18 以前寫下的紀錄照原樣讀（見「讀舊紀錄」）。要自己做的：

1. **指令與套件**：`vcp` → `mlverify`、`import vcp` → `import mlverify`、`python -m mlverify`；訓練腳本裡的
   `from vcp.train import …` 要改。
2. **資料根目錄**：預設從 `C:/vcp-data`、`~/vcp-data` 變成 `C:/mlverify-data`、`~/mlverify-data`。只剩舊目錄時
   命令 FAIL `renamed:`；三條路：搬目錄、設 `MLVERIFY_DATA_ROOT`、給 `--data-root`。目錄裡的舊紀錄不用改。
3. **環境變數**：`VCP_DATA_ROOT`、`VCP_CONFIGS_ROOT`、`VCP_RUN_ID`、`VCP_ATTEMPT`、`VCP_CODE_TRACE` 改成
   `MLVERIFY_*`；只設了舊名字時，會讀到它的命令 FAIL `renamed:`（有 `--data-root` / `--configs-root` 時不讀）。
   `train run` 只把 `MLVERIFY_*` 交給訓練命令（`MLVERIFY_RUN_ID`、`MLVERIFY_DATA_ROOT`、`MLVERIFY_CONFIGS_ROOT`、
   `MLVERIFY_ATTEMPT`、`MLVERIFY_SEED`），訓練腳本自己讀 `VCP_SEED` 或其他 `VCP_*` 的要改讀新名字：沒有命令
   能替你檢查，讀舊名字只會拿到空值。
4. **訓練 venv**：裡面的 editable 重裝成 `mlverify`。名字還是 `vcp` 的 0.x 版本，不論版本號一律 FAIL
   `mlverify_mismatch:`（以前是只比 MINOR 的 `vcp_mismatch:`）；名字是 `vcp`、版本 1.0 以上的是 PyPI 上別人的
   套件，忽略。
5. **PostgreSQL 索引**：schema 從 `vcp_provenance` 變成 `mlverify_provenance`。舊 database 得到 `mismatch:`；換一個
   乾淨的 database 再 `provenance rebuild`（索引是衍生資料，不遷移）。SQLite 索引不受影響。
6. **Claude Code plugin**：移除 `vcp@vision-contest-pipeline`（`claude plugin uninstall`、
   `claude plugin marketplace remove vision-contest-pipeline`），再加回新的 marketplace
   （`claude plugin marketplace add eric20041027/mlverify`，或本機 checkout 的路徑），然後
   `claude plugin install mlverify@mlverify`；skill 從 `/vcp:vcp-…` 變成 `/mlverify:mlverify-…`。從本機 checkout 裝的 plugin 是一份複本，`git pull` 之後要
   `claude plugin update mlverify@mlverify` 並重開。
7. **打過舊比賽的程式碼**（例如 `projects/rsna-knee/`）仍然 import `vcp`，要再跑就用那場比賽釘住的 tag。
8. **0.18 的判決**：照 0.18 的提示換檔、重量、重判得到的 PASS 讀起來仍是 PASS，但下一次 `eval judge` 會記
   INVALID `prediction_replaced`，那個 run 從此算失敗的候選。要保住就把判決當時的檔放回去、不要重判。
   有同位元組讀數的融合候選也一樣（見 Changed 的「新增的拒絕」）。
9. **授權的 root 名稱**：消耗 0.18 的授權時，`dist-vcp` 與 `dist-mlverify` 視為同一個 root；但
   `artifact authorize --free` / `--set` 不做這個互換，對 0.18 的 basis 要寫舊名字（`…dist-vcp`）。
10. **這個 repo 的開發環境**：測試用的環境變數改成 `MLVERIFY_TEST_PG_*`、`MLVERIFY_REALDATA_ROOT`、
   `MLVERIFY_REALDATA_CONFIGS`；只設舊名字時，PostgreSQL 與真實資料的測試會 skip。
11. **比對 VERDICT 的腳本**：`data` 群組的 `cmd=` 變成 `data.<命令>`（`data audit` 每個檢查是
    `data.audit.<檢查名>`），識別欄位從 `name=` 變成 `dataset=`；封槍之後的拒絕從 `locked:` 變成 `ledger_locked:`
    （`locked:` 只剩等不到檔案鎖的 ABORT；`ledger_locked:` 裡含有 `locked:`，比對要比整個字，不要用子字串）；`backup manifest` 走訪漏檔從 `manifest_incomplete:` 變成
    `walk_incomplete:`；失敗的 `submit stage` 把快照 id 放在 `snapshot=`，`code=` 只放等級；訓練命令失敗後
    `train run` 對磁碟的兩個診斷從 `disk_full:`、`low_disk:` 變成 `child_disk_full:`、`child_low_disk:`（不帶前綴的
    兩個字只剩 ABORT；新字裡含有舊字，要分辨就比整個字）。比對舊名字的腳本要改。
12. **Python 腳本**：`DatasetPaths.submissions_log` 改成 `DatasetPaths.configs_submissions_log`。
13. **判決列的四個新欄位**：`eval judge` 寫的列多 `prereg_sha256`、`t_min`、`min_bases`、`plan_id`。0.18 以前的
    mlverify 讀到新的判決列會 FAIL，所以讀寫同一個 data root 的每個 checkout 先一起升級，再跑第一個 1.0 的
    `eval judge`。
14. **新的拒絕**：新建 id 或 evidence 名稱時，結尾是 `.`、或第一個 `.` 之前是 Windows 保留裝置名的名字被拒絕；
    已經存在的 run、產物、dataset 與 evidence 名稱照常讀、照常用。指標參數的 key 或 value 含 `,`、`=`、`|` 或
    換行時被拒絕；錯誤帶的 `status` 不是 FAIL 或 ABORT 時，命令以 ABORT 收尾。細節見 Changed 的「輸入的邊界」。
15. **GitHub repo 的名字**：`eric20041027/Vision-contest-pipeline` 改成 `eric20041027/mlverify`（2026-12-08）。GitHub 會把
    舊網址轉到新的，既有的 clone 照常 fetch 與 push；要換成新網址就
    `git remote set-url origin https://github.com/eric20041027/mlverify.git`。本機的目錄名不用跟著改。

### Added

- **`mlverify next --dataset D [--test T] [--plan P] [--plugin M]`**：唯讀，讀一場比賽的紀錄，回報七道關卡
  （稽核、baseline、主張、判決與准入、stage 與上傳、決選、備份）各自的狀態，印出下一個合法的命令（`next:`）與
  其餘待辦（`also:`，最多 5 行）。不改紀錄、不上鎖、不呼叫平台或 rclone、不開 provenance 索引，只寫命令紀錄。
  VERDICT 帶 `dataset=`、`plan=`、`test=`、`gate=`（1 到 7 或 `done`）、`step=`、`pending=`、`held=`；找不到資料集
  是 FAIL；找到多個測試資料集時要 `--test`。量過的預測檔在主張之後被換掉時，待辦是把檔放回去，不是重量或重判；
  沒有安全命令的主張列在 `held:`（`held=N`、狀態 WARN、JSON 的 `held`）。第 4 關是 `ok` 表示有候選是
  `submit stage` 現在會准入的。讀不動的 run 卡與提交設定記在 `unreadable_runs=`、`unreadable_profiles=`
  （WARN）；新的 `reason=` 字 `ambiguous_test:`、`ambiguous_plan:`、`unknown_metric:`（FAIL）。
- **PyPI 發行**：發行名 `mlverify`；`pip install mlverify`、`uv tool install mlverify`。版本可以是 `X.Y.ZrcN`
  （`N` 從 1 起、不帶前導零），build string 收 `X.Y.ZrcN[+g<commit>[.dirty]]`，順序由
  `mlverify.core.build.release_key` 比較（`1.0.0rc1 < 1.0.0rc2 < 1.0.0`）。`scripts/check_dist.py` 檢查 wheel 與
  sdist 的內容與 PyPI 上的 README，並在乾淨環境裝起來跑 `--help` 與 `version`；CI 多 `package` job；
  `.github/workflows/publish.yml` 在推 `v*` tag 時建置、在 GitHub 的 `pypi` environment 等人核准、以 trusted
  publishing 上傳（repo 不放 token）。PyPI 上的 README 圖片與連結換成絕對網址。
- **Python 3.11**：`requires-python = ">=3.11"`，不設上限；CI 測 ubuntu 的 3.11 到 3.14 與 windows 的 3.11、3.12、
  3.14。
- **命令列被拒絕時的 VERDICT**：選項或命令打錯、少了必要的選項、值的型別不對時，用法與錯誤照舊印到 stderr、
  exit 照舊是 2，之後多一行 `VERDICT cmd=usage status=ABORT reason="usage: <錯誤訊息>"`（`--` 之前的參數有
  `--json` 時到 stderr）。`--help` 與沒給子命令時的說明不印。console script 的 entry point 從 `cli:app` 變成
  `cli:main`。
- 新的 `reason=` 字與值：`renamed:`（只設了舊的環境變數，或只剩舊的預設資料根目錄）、`subsets:`（開存取器時 `subsets` 是空的）、`already_judged:`（同一批讀數換 `--seed`
  或 `--resamples` 重判）、`failed_candidate:`（`submit stage --kind baseline` 的 run 是沒有任何 PASS 的候選）、
  `unjudged_candidate:`（是量過主張的子集、卻從沒判過的候選）；判決的 INVALID 原因 `prediction_replaced`、
  `measured_as_another_run`；`submit final` 的 `why=failed_candidate`、`why=unjudged_candidate`。
- 新的 VERDICT 欄位：`eval ingest --replace`、`fuse build --replace`、`fuse ablate --replace` 換掉量過、而且有
  主張點名的預測檔（位元組不同）時，狀態 WARN、帶 `prediction_replaced=<主張 id，逗號分隔>` 與每個
  `<run>/<subset>` 一行說明；`--json` 的 result 多 `replaced_claims`。`fuse ablate` 在 build 之後才失敗時，失敗的
  VERDICT 也帶這個欄位。`already_measured:`（同一份預測在別的 run id 底下量過的那一種）的 VERDICT 多
  `run=<候選>`。
- 警告行的鍵 `code_snapshot_reason=<label>:<reason>`（不是 VERDICT 欄位）。
- **讀到比自己新的紀錄**：mlverify 解析成固定欄位的紀錄（台帳列、卡、yaml、manifest、產物裡的 JSON 文件，以及
  `history.jsonl` 的事件）有這一版不認得的欄位、不認得的事件，或 `schema_version` 比這一版支援的大時，需要那份
  紀錄的命令 FAIL `newer_format:`，訊息說是哪一份、哪個欄位，以及「較新的 mlverify 寫的（升級這一版），或被手改
  過」；`eval status` 與 `next` 把這樣的 run 卡（`next` 還有 `submit.yaml`）算成讀不動、以 WARN 結束。
  `history.jsonl` 裡不是 `replace` 的事件以前略過，現在 FAIL `newer_format:`，沒有 `event` 的列 FAIL
  `bad ledger row`；`label_set.json` 讀不動以前是沒有字的 ABORT，現在是 FAIL `newer_format:` 或 `invalid:`。
  `dataset.yaml`、存取收據、來源稽核與 dataset diff 的 `schema_version` 以前不檢查，現在不是 1 就拒絕；程式碼
  追蹤的模型也一樣，但讀它的地方把讀不動的追蹤當成不算數（等級是 `snapshot`，不 FAIL）。例外的清單在
  `docs/reference/cli.md` 開頭。其他讀不動的紀錄照舊是原本的訊息（`bad ledger row`、`mismatch:` 等）。寫入的位元組
  不變；0.17 與 0.18 寫的紀錄照常讀。
- **一個 `reason=` 字只對一個 status**：以前有四個字各對兩種 status。封槍之後 `submit` 拒絕寫入，改成 FAIL `ledger_locked:`（原本是 FAIL `locked:`）；`locked:` 現在只剩一個意思，等不到台帳鎖或同一個程序重入同一把鎖的 ABORT。`backup manifest` 建完自檢發現走訪漏了 run 登記的檔，改成 ABORT `walk_incomplete:`（原本是 ABORT `manifest_incomplete:`）；`manifest_incomplete:` 現在只剩「清單列的檔比 run 登記的少」的 FAIL（`backup verify`、tier 3 `backup push`）。`train run` 在訓練命令失敗後對磁碟的兩個診斷，改成 FAIL `child_disk_full:`（console 有磁碟滿的字樣，`disk_evidence=console`）與 FAIL `child_low_disk:`（可用空間低於 `--min-free-gib`）（原本是 FAIL `disk_full:` 與 FAIL `low_disk:`）；`low_disk:` 現在只剩第一次寫入前可用空間不足的 ABORT，`disk_full:` 只剩 mlverify 自己的紀錄寫不下的 ABORT。字不帶 `child_` 是 mlverify 自己停下，帶 `child_` 是訓練命令失敗後的診斷。`train.log.jsonl` 的 `note` 事件照舊寫 `key=disk_full` 或 `key=low_disk`，紀錄的位元組不變。`tests/unit/test_reason_words.py` 掃原始碼裡兩種字：錯誤類別建構呼叫的字（丟出的），與命令放在結果裡的字（回傳的：指定給 `reason` 鍵或以 `reason=` 傳入的字串、`backup verify` 的 `REASONS`）。丟出的字出現在兩種 status 下就失敗；回傳的字要列在測試的表裡、寫明 status，表裡沒有、表裡多了掃不到的，或同一個字回傳與丟出的 status 不同，都失敗。
- `scripts/rename_to_mlverify.py`：把 repo 從舊名字改成新名字的腳本（可重跑、第二次沒有差異；`--check` 唯讀）。
- `docs/reference/python-api.md`：公開 Python API 的清單（每個名稱的參數、欄位與 Protocol 成員）與它的版本規則；
  `tests/unit/test_public_api.py` 比對程式碼與清單，公開 API 一變就失敗。

### Changed

改名（寫入端一律是新名字；讀取端新舊都認，見「讀舊紀錄」）：

- 紀錄的版本欄位 `mlverify_version`；融合 run 的 `source.framework: mlverify.fuse`；程式碼匯出目錄
  `.mlverify-code/`；命令紀錄 `logs/mlverify-<日期>.jsonl` 與每列的 `logger: mlverify`；Mermaid 圖第一行的字樣；
  提交台帳 `source: mlverify`；root 標籤 `dist-mlverify` 與證據名 `code.dist-mlverify`。

改名（沒有舊名字的讀取）：

- `reason=` 的字 `vcp_mismatch:` → `mlverify_mismatch:`；VERDICT 欄位 `child_vcp=` → `child_mlverify=`；
  `disk_evidence=vcp` → `disk_evidence=mlverify`；直接丟基底例外時的 `reason=VcpError: …` →
  `reason=MLverifyError: …`；`artifact show` 的 VERDICT 欄位 `vcp_version=` → `mlverify_version=`，
  `artifact create` / `show` / `lineage --json` 的 manifest 版本鍵一律是 `mlverify_version`（存的是
  `vcp_version` 也一樣）；開封存子集台帳的 `caller` 寫成 `mlverify eval measure` 等新名字；console 與 stderr 的
  前綴 `[vcp]` → `[mlverify]`；PostgreSQL 的 schema、版本標記與 writer lock key。
- 不變：程式碼快照身分的前綴 `vcp-code/1`，所以同一份程式碼的快照 id 不變；票號 `VCP-nnn`。

公開的 Python API：

- `DatasetPaths.submissions_log` 改名為 `configs_submissions_log`。它一直指向 configs root 底下的
  `configs/datasets/<test>/submissions.jsonl`，也就是 `submit.yaml` 寫 `ledger: configs` 時在用的台帳；
  `ledger: shared` 時在用的台帳在 `<data_root>/submit/<test>/submissions.jsonl`，這個檔 mlverify 不再讀，
  舊名字在那個模式下指到錯的檔。路徑與命令讀寫哪個檔都沒變；腳本用 `.submissions_log` 的要改成
  `.configs_submissions_log`。備份清單裡的角色字串 `submissions_log` 不變。

exit code：

- 開封存子集沒給理由（`SealedSubsetError`）從 ABORT（exit 2）改成 FAIL（exit 1）；理由文字仍以
  `SealedSubsetError:` 開頭。
- 不是 UTF-8 的 YAML 從 ABORT 改成 FAIL `invalid YAML`。
- `code verify --dir` 讀不動的檔從原始例外改成 ABORT `code_unavailable:`（`cause=unreadable`）。
- 沒有授權時快照寫不成，從 ABORT 改成降級：`code_snapshot=partial`（還有別的 root 有快照）或 `none`。
- `backup status`：`rclone_conf=present` 不再讓狀態變成 WARN，多一行 `info:`。

既有失敗的例外類別或前綴：

- source audit 的 `audit.json` 與索引列讀不動：從 `ValidationFailed`、無前綴，改成 `IntegrityError` 加
  `mismatch: bad source audit …` / `mismatch: bad index row …`（帶 `audit=`）。
- 31 個「找不到」的訊息加上 `not_found:`（`samples file`、`dataset card`、`run`、`recipe`、`fusion record`、
  `training record`、`prediction file`、`materialize cache`、匯入與匯出用到的檔與目錄、`weights file`、
  `config file` 等；全表在後記的 W2 一節）。刻意沒加的：`plan not found`（ABORT 類）與 `command not found:`。
- 共用台帳路徑是目錄：`locate` 的 `not_adopted:` 與 `adopt` 的 `exists:` 都改成 `invalid:`。
- 台帳最後一列沒有換行：寫入命令 FAIL `bad ledger row`（唯讀命令仍略過那一列）。
- `code verify --id` 的 `manifest.json` 與 index 的 `identity_sha256` 不符：FAIL `mismatch:`。
- `code verify --dir` 的目錄同時有 `.vcp-code/` 與 `.mlverify-code/`：FAIL `invalid:`（不猜信哪一個）。
- 嚴格的快照路徑（`code snapshot`、`train run --authorization`）上，寫入端拒絕（`exists:` /
  `not_found:`）或鎖檔的 OSError 改成 ABORT `code_unavailable:`（`cause=unwritable`）；以前 `exists:` 是 FAIL。

VERDICT 的值：

- `code=`：快照或 trace 讀不動時，git 乾淨、或未提交的差異有存成 patch，等級是 `commit`（以前是 `declared`）。
- `submit stage` / `submit final`：baseline 讀過封存子集時多一行 `observed_sealed:` 警告（狀態 WARN）。
- `submit final` 一個都排不出來時，`no_sealed_readings:` 的訊息列出因為 `failed_candidate` /
  `unjudged_candidate` 不排名的 baseline；只剩這類 baseline 時不再附上開封存子集的提示。
- `backup manifest`：一個不合法的 submission id 只略過它自己，列在 `skipped=`。
- `untracked_code=`：有任何 git root 沒掃成時省略（以前印 0）。
- `train status --verify` 的 `drift` 也列出被取代、不再完好的 `code_snapshot` ref（`evidence:<名稱>`）。
- `stale_judgement:` 的訊息結尾換了說法（字不變）。

新增的拒絕（用既有的字）：

- `eval preregister` 的 `already_measured:` 也涵蓋同一份預測已在別的 run id 底下量過；判決的
  `measured_as_another_run` 同理。候選是有融合紀錄的融合 run 時，別的 run 的讀數只在它回答過一份主張時才算
  （那個 run 是登記過的主張的候選，主張的指標、參數與子集涵蓋那筆讀數）：`fuse ablate` 的變體只當過基準，所以
  移除失敗成員後的配方照常能主張，同一個配方換個 id 在同一格上再主張則不行。`fuse ablate --preregister` 也會給
  這個拒絕。0.18 判成 PASS 的候選如果有這樣的讀數，重判會變成 INVALID。
- 主張寫下之後，主張子集上量過的預測檔不能換成別的內容：判決是 INVALID `prediction_replaced`。
- `eval preregister` 與 `fuse ablate --preregister`：`--min-bases` 比主張點名的子集數多 → FAIL、不寫檔。
- 讀主張的命令（`eval ingest --replace`、`fuse build --replace`、`submit stage --kind baseline`、有 baseline 走到
  檢查的 `submit final`、有同位元組讀數的融合候選的 `eval preregister` / `eval judge`）讀這個 configs root 裡所有
  登記過的主張：yaml 不見 → `not_found:`，被改過 → `mismatch:`，解析不了 → `invalid YAML`，讀數或預登記台帳有壞
  掉的一列 → `bad ledger row`。
- `eval ingest --receipt` 的收據用途是 `measure` 或 `submit` → `mismatch:`。
- `eval ingest --evidence` / `--labels` / `--code` 的名稱撞到 `train.yaml` 的 evidence → `evidence_conflict:`。
- `train run --authorization` 時 `--evidence` 的檔在授權比對與複製之間變了 → `drift:`（`evidence_name=`）。
- `submit record --platform-ref` 是空字串、前後有空白或含控制字元 → `invalid:`；平台列表的 `ref` 不過同一個檢查
  → `platform_response:`（`key=ref`）。
- `submit ledger adopt --from` 的台帳裡有不是這個 dataset stage 過的 `staged` id → `invalid:`（`id=`）。
- `gc scan` 的 data root、configs root 或 `--root` 有符號連結迴圈 → `not_found:`；被引用的路徑有迴圈時，指到它
  的單元退回、列進 `skipped=`（WARN）。
- `eval judge` 嚴格讀 `judgements.jsonl` 與 run 的 `history.jsonl`（讀不動的一列、不是物件的一列、格式不對的
  `replace` 列、非 UTF-8 位元組都是 `bad ledger row`）；INVALID 四種原因依
  `contaminated`、`measured_before_prereg`、`measured_as_another_run`、`prediction_replaced` 的順序，只記第一種。
- Windows 上 `provenance graph --out` 的長路徑前綴少打一個反斜線（`\?\C:\…`）時，在每個 Python 版本都是 FAIL
  `out_not_absolute:`。CPython 3.14.8 改了路徑的解析（3.13 的維護分支也有），這樣的 `--out` 在那之後會通過檢查，
  到寫檔時才以 ABORT 結束。現在解析後的路徑在磁碟機之後又出現一段帶冒號的名字就拒絕；寫對的路徑不受影響。

寫下或推導出的資料：

- 判決列多四個欄位：`prereg_sha256`（判決時這個 configs root 的主張在 `prereg.log.jsonl` 第一列的 sha256）、
  `t_min`、`min_bases`、`plan_id`（沒有讀數可配對時是 null）。`eval judge` 的 `already_judged:`、`eval status`、
  `eval report`、`submit stage` / `final` 與 `next` 只算這個 configs root 的主張底下做的判決列：sha 對不上、或 id
  不是這裡登記過的主張的列不算（另一個 checkout 用同 id 但較寬的主張判出的 PASS 不再准入），`eval status` 以
  `foreign_judgements=` 計數；沒有 sha 的列（0.18 以前寫的）照舊算。
- 同一個名稱有多列 evidence 時，目前那一列由最新的 `attached_at` 決定（以前依清單順序）；`add_ref` 跟目前那一列
  比對。0.17 / 0.18 寫的紀錄行為不變，例外是清單順序與 `attached_at` 順序不一致的舊紀錄。
- `env.<n>.json` 的 `distributions` 依正規化名稱排序；探測環境不再從工作目錄 import `torch`。
- `path_key` 去掉 Windows 的 `\\?\` 前綴：解析後路徑帶這個前綴的 root，鎖檔名與 provenance 索引檔名會變一次。
- `data labels` 的空白 `meta.<key>` 不再撞成 `duplicate_id:`。
- 兩個內容逐位元相同的程式碼 root 不再誤報 `code_outside:`。
- import 追蹤：放在 stdlib 目錄裡、檔名本身是符號連結的檔算 `stdlib`（以前照連到的地方算，成了 `outside`）。
  Debian / Ubuntu 的系統 Python 把 `sitecustomize.py` 連到 `/etc`，所以從 0.18.0 起，在那個 Python 與從它建的 venv
  上每個 trace 都是 `incomplete`、到不了 `code=traced`，帶 `code_snapshot.*` 輸入的 `ArtifactWriter` 在 commit 時
  `code_outside:`。stdlib 裡連結的目錄與 site-packages 裡的連結照舊算連到的地方；連到有快照的 root 裡的檔仍算那個
  root 的。
- 同一筆上傳的兩列結果 `ts` 相同（同一毫秒寫下）時，台帳裡後寫的那一列算數（以前是先寫的），讀結果的命令不再
  停在平台已經改掉的那一列。
- 無法解析資料根目錄時（例如 `renamed:`），stderr 不再先印一整段 traceback；VERDICT 照樣印出原因。

命令列輸出：

- `data` 群組的 VERDICT 與其他群組一樣用 `<群組>.<命令>`：`data.import`、`data.validate`、`data.diff`、`data.split`、
  `data.lineage`、`data.export`、`data.labels`、`data.audit`、`data.materialize`；`data audit` 每個檢查的行是
  `data.audit.<檢查名>`（以前是 `audit.<檢查名>`）。
- `data` 群組的 VERDICT 以 `dataset=` 說資料集（以前是 `name=`），失敗時也帶；選項 `--name` 不變，另收 `--dataset`
  當同義字。
- `submit stage --code` 的失敗與 `code_required:`（kernel 沒給 `--code`）把快照 id 放在 `snapshot=`（以前是
  `code=`；不用 `code_snapshot=`，`train run` 的 `code_snapshot=` 是 `ok` / `partial` / `none`，不混用）；`code=` 只放程式碼等級。
- `docs/reference/cli.md` 新增「VERDICT 的文法」一節，寫下 VERDICT 行與 `--json` 的承諾。

匯入：

- `--plugin` 的模組 Python 找不到時，再到下命令的資料夾找一次（加在 `sys.path` 最後，不會蓋過已安裝的模組；
  第二次也找不到就拿掉，訊息多一句 `also looked in the current folder, <資料夾>`）。以前安裝出來的 `mlverify`
  指令匯入不到目前資料夾的模組，要改用 `python -m mlverify` 或設 `PYTHONPATH`。頂層套件的名字已經是別處的一般套件時，
  資料夾裡的那一份讀不到，訊息再多一句 `'<名字>' already comes from <位置>`。
- DICOM 匯入的 `--opt glob=` 以 `**` 結尾時，在每個 Python 版本都是底下所有檔案。以前 3.11、3.12 比對不到而
  FAIL `no files match`，3.13 起才匯入。`**` 夾在名字裡（`**.dcm`、`***`）一律 FAIL；以前 3.11、3.12 直接
  丟例外，3.13 起當成 `*`。

輸入的邊界：

- 丟出的錯誤自己帶的 `status` 不是 `FAIL` 或 `ABORT`（例如寫成 `OK`，或一個沒定義的字）時，命令以 `ABORT`、exit 2
  收尾，不再用那個字當 VERDICT 的 status、以 exit 0 結束。內建的錯誤類別本來就只用 `FAIL` 與 `ABORT`，
  只有自己定義 `MLverifyError` 子類別的 `--plugin` 會碰到。
- 新建的名字再多拒絕兩種：結尾是 `.` 的，以及第一個 `.` 之前的部分是 Windows 的保留裝置名的——`CON`、`PRN`、
  `AUX`、`NUL`、`COM1` 到 `COM9`、`LPT1` 到 `LPT9`，不分大小寫，帶副檔名也算（`nul.txt`、`con.tar.gz`）。
  `console`、`com10`、`v1.0` 這類只是長得像的照舊可用。新建指的是：`data import` 的新 dataset、`data split`
  的 plan、`train run` 與 `eval ingest` 的新 run、`eval preregister` 的主張、`fuse recipe` 的配方、
  `submit stage` 的提交、`backup manifest` 的清單、`ArtifactWriter` 新開的產物 id（`artifact create`、
  `artifact authorize`、`data labels`、`data diff` 都經過它）與還沒有產物的 kind，以及 run 還沒有的 evidence
  名稱（`--evidence NAME=PATH`、`Session.attach_evidence`）。訊息還是以 `invalid name` 開頭，status 還是 FAIL。
  已經存在的名字照常讀、照常用（`--resume`、`--replace`、重新 import 都行）；mlverify 從既有名字組出來的 id
  （`fuse build` 預設的融合 run `fuse-<配方>`、`fuse ablate` 的變體與准入主張、evidence 副本、存取收據、程式碼追蹤）
  也不檢查；`fuse build --run` 自己指定的新 run id 目前也不檢查。原因：Windows 會把結尾的點
  丟掉（`a.` 與 `a` 變成同一個目錄）；保留裝置名在 Windows 11 上大多建得起來（試過只有單獨的 `nul` 不行），
  但舊版 Windows 與照舊規則走的工具（檔案總管、壓縮檔、同步軟體）可能把它當成裝置。
- 指標的 `--params`（`eval measure`、`eval anchor`、`eval sigma`、`eval preregister` 與 `submit.yaml` 的 `metric_params`）
  的 key 或 value 含 `,`、`=`、`|` 或換行時 FAIL，`reason=` 字是既有的 `invalid:`（`ValidationFailed`）。
  讀數的 id 由 `k=v` 以 `,` 串起來、再與其他欄位以 `|` 串成，這樣的參數讓兩組不同的參數得到同一個 id。
  內建指標的參數不含這些字元，只有 `--plugin` 登記的指標與手寫的值會碰到；已經寫進台帳的讀數不受影響。
- `uv.lock` 的 Pillow 從 12.3.0 升到 13.0.0。12.3.0 有已知漏洞（影像解碼的記憶體錯誤、解壓縮炸彈檢查被繞過、
  開檔時的 ReDoS），13.0.0 修掉。`pyproject.toml` 的 `pillow>=10.0` 沒有變，從 PyPI 新裝本來就拿到 13.0.0；
  照 lock 裝的環境（這個 repo 的 `uv sync`）重新 sync 一次。mlverify 用 `Image.open()` 打開資料集裡的每張圖，
  已經裝著舊 Pillow 的環境（包括訓練 venv）請自己升到 13.0.0 以上，裝 mlverify 不會替你升。
- CI 與 PostgreSQL 的 workflow 把 action 釘在 commit（與 `publish.yml` 相同的兩個），checkout 不把 token 留在
  工作目錄。

### 讀舊紀錄

0.17.0 與 0.18.0 寫的紀錄改名後照樣讀，一個位元組都不改寫：版本欄位 `vcp_version` 與 `mlverify_version` 都收
（恰好一個）；`source.framework: vcp.fuse` 照樣是融合 run；`.vcp-code/` 匯出目錄、`logs/vcp-*.jsonl` 命令紀錄
（備份清單兩種都收）、舊的 Mermaid 圖字樣（覆寫判斷兩種都認）；消耗授權時，`dist-vcp` 與 `dist-mlverify` 視為同一個
root（名字完全相同的優先；`authorize --free` / `--set` 不做互換，見「從 0.18 升上來」第 9 步）。新舊名字的對照表在 `src/mlverify/core/legacy.py`。

### 留到 1.0 之後

- 純新增、之後的 MINOR：`train status` 的 `local_only=`（`backed=` 仍把只在本機的副本算進去）；1.0 設計文件
  附錄 A.3 的新欄位、事件與選項；`validate` 選用的 `--resolve-views`；存取器檢查 `eval_gold_only`；judge 與 sigma 改走存取器；驗證 `unseal_event_sha256`；
  共用台帳的幾項（落單者的 WARN、綁定窗、`backup pull --overwrite` 上鎖、平手時取哪一列）；給 notebook 用的
  Python API；單一大陣列的選取列存取器；合成 plugin 的端到端流程。
- 2.0：表格與文字資料、K-fold 與時序切分（要改 `Sample` 與 dataset card 的 schema）；`validate` 預設就解析
  views；`board_rule=last` 遇到 errored 的處理；執行狀態與領域判決分開、VERDICT JSON 的 schema 版本、manifest 的
  logical roots（稽核 VCP-015、VCP-032、VCP-033）——這三項改的是既有語意，1.x 的現況就是契約。
- 已知還開著的捷徑（只留紀錄，沒有拒絕）：把同一份預測與權重換個 run id 重新 ingest、再當 baseline stage；主張
  寫了、候選量之前先當 baseline stage；指標參數換個寫法（例如 `max_dets=0100` 與 `100`）會被當成另一格；預測檔改
  一個位元組就繞過所有 sha 比對；σ_p 可以換 seed 重估、`judge` 取最新一筆；融合配方先在沒人主張的暫時 run 上量。
  完整清單在後記 W2 一節的開放待辦。

## [0.18.0] - 2026-11-09

稽核 Wave 1c：程式碼快照與產物授權（VCP-004 / VCP-006；#69，合併 commit `93e1a83`；spec
`docs/superpowers/specs/2026-10-31-vcp-wave1c-code-snapshot-and-authorization-design.md`，計畫
`docs/superpowers/plans/2026-11-03-vcp-wave1c-code-snapshot-and-authorization.md`，後記
`docs/superpowers/plans/2026-11-03-vcp-wave1c-followups.md`）；同期的 #67、#68 只有文件（課程簡報素材 v3、期末報告的
英文說明）。tag `v0.18.0` 打在發版 PR 的合併 commit 上。本版之後，1.0.0 的門檻（spec §13）剩凍結前的契約項與
1.0.0 自己的條目。
MINOR 的理由：
- 新產物 kind：`code_snapshot`（`artifacts/code_snapshot/code-<16 hex>/`：`snapshot.json`、`index.jsonl`、
  `files/`；內容定址、同內容重用、不做 supersedes）、`code_trace`（`artifacts/code_trace/<run>-a<n>-t<seq>/trace.json`）、
  `authorization`（`artifacts/authorization/<id>/authorization.json`；撤銷 = supersede）。
- 寫進紀錄的新內容：`train.yaml` / `run.yaml` 的 `evidence` 多三種 kind（`code_snapshot`、`code_trace`、
  `authorization`），名稱 `authorization` 與以 `code.`、`code_trace.` 開頭的名稱保留；`train/env.<n>.json` 多 `code`、
  `distributions`、`identity` 三段；`train.log.jsonl` 多一種 `note`（`key=code_changed`，不加事件種類）；
  `stage.json` 的 `Staged.code` 與 kernel 的 `Artifact.code_snapshot`；`submit.yaml` 的 `require_code`；備份清單的四個
  新 role（`code_snapshot` tier 2、`code_trace` tier 1、`authorization` tier 1、`authorization_basis` tier 2）；
  provenance 的 run entity 多 `code_grade`。
- CLI 契約：新命令群 `vcp code snapshot | verify | diff | export` 與 `vcp artifact authorize`；新選項
  `train run --code-root DIR…`、`--authorization ID`，`eval ingest --code LABEL=ID…`，`submit stage --code ID`
  （kernel）；新 VERDICT 欄位：`train run` 一律帶 `code=` `code_snapshot=` `code_trace=`，有 git root 時帶
  `untracked_code=`，條件欄位 `code_missing=` `code_gaps=` `code_changed=` `authorization=` `child_vcp=`；
  `train status`、`eval ingest`、`submit stage` 的 `code=`；`final` 表的 `why=code_required`；`eval status` 每個
  run 的 `code=`。新 `reason=` 字：`unauthorized:`、`superseded:`、`unbindable:`、`code_outside:`、
  `code_required:`、`too_large:`、`vcp_mismatch:` 是 FAIL（exit 1），`code_unavailable:` 是 ABORT（exit 2）。
- `train run` 的環境探針（PROBE）從第一次寫入之後提前到之前：探針失敗是一個檔都不寫的 ABORT（以前會留下
  `running` 的 attempt）。
- API：`ArtifactWriter` 的保留輸入名 `code_snapshot.<label>` 與 `authorization`（`create` 與 `commit` 各檢查一次）；
  `vcp.code.process.snapshot_inputs`、`vcp.code.generated.register_generated`、
  `vcp.artifact.authorization.authorization_input` / `consume`；`Session` 的 import 追蹤；`vcp.core.proc.git_environment`、
  `vcp.core.paths.path_key` / `is_under`、`vcp.data.evidence.IntactMemo`。

### Added
- **程式碼快照**：`train run` 每個 attempt 在第一次寫入前規劃 root（`cwd`、`script`、探針回報的 editable 目錄——包括
  訓練 venv 裡的 vcp——與 `--code-root`），在記憶體裡掃描、寫或重用 `code_snapshot`，掛成 `code.<label>` ref。規則固定
  （`vcp.code.rules`，`rules: 1`）：git root 的追蹤檔（`CODE` 與 `CONFIG`）加上未追蹤但未被忽略的 `CODE` 檔（新增、還沒
  `git add` 的 helper 會被讀、會保留位元組——VCP-004 的實際觸發）；未追蹤的設定與資料、被忽略的檔、機密檔名、`.` 開頭的
  路徑、data / configs root、checkpoint glob 的基底目錄、symlink 都不讀，所以框架寫進 `--cwd` 的輸出不改身分。保留
  上限：`train run` 單檔 ≤ 1 MiB、每 root 累計 ≤ 64 MiB；`vcp code snapshot` 全保留；每 root ≤ 20,000 檔、雜湊 ≤ 512 MiB。
  快照寫不成（`locked` / `partial` / `unwritable` / `drift`）或掃描失敗時只 WARN `code_snapshot=partial|none`，訓練照跑；
  有 `--authorization` 時 fail closed。`untracked_code > 0` 時子程序開始前 stderr 先印一行路徑。
- **結束時的比對**：子程序結束後重算快照 index 列過的檔，有不同或不見 → `note` `code_changed` 與 WARN `code_changed=`。
- **import 追蹤**：在 `vcp train run` 底下用 `Session` 的子程序結束時把 `sys.modules` 分類成 `root` / `changed` /
  `unlisted` / `generated` / `stdlib` / `distribution` / `outside`，寫 `code_trace` 產物（input 名 `snapshot.<label>`）；
  `complete` 時 `code_trace=complete`，否則 WARN `incomplete`（`code_gaps=`）。DataLoader worker、非 0 rank、
  `VCP_CODE_TRACE=0` 不追蹤；整段包在 `try` 裡，失敗只印 `[vcp] code trace skipped: <原因>`，永不改 exit code。生成程式碼
  登記表內建 `torch_inductor`、`torch_extensions`、`triton`，`register_generated` 加登記項。
- **程式碼等級** `traced > snapshot > commit > declared`，讀取時由 `env.<n>.json`、`train.yaml` 與產物算，不存：run 取
  最弱的 attempt，fused run 取成員最低，沒有 `train.yaml` 的 run 有完好的 `code.*` ref 才是 `snapshot`；產物被刪或被改時
  往下掉。`train status`（`--json` 有每個 attempt 的等級與 root）、`eval status`、`submit stage` / `final` 與 provenance 都讀它。
- **`submit.yaml` 的 `require_code`**（預設 `declared`，等於預設時不寫出）：candidate 低於它 → FAIL `code_required:`；
  baseline 與 probe 不擋，寫 pairing check `code:<run>=<等級>`；`final` 重讀，不夠的 `why=code_required`。kernel 提交以
  `submit stage --code ID` 把 `vcp code snapshot` 寫的 bundle 快照記進 `stage.json`。
- **授權**：`vcp artifact authorize --basis artifact:K/I|run:R --for artifact|train` 從 benchmark 算出 claims（`--free`
  拿掉、`--set N=V|N=@PATH` 加上），寫 `authorization` 產物；`ArtifactWriter` 的 `authorization` 輸入與
  `train run --authorization` 在第一次寫入前消耗它：綁住的任何一項不同 → FAIL `unauthorized:`（`differs=`）；授權或依據
  壞了、被取代、不見 → `superseded:`；可重複使用，撤銷 = 用新授權 supersede。
- **產物 job 的同程序追蹤**：`snapshot_inputs` 取得的快照，`ArtifactWriter` 在 `create` 與 `commit` 對 `sys.modules`
  分類：root 外的模組 → `code_outside:`，被 import 的檔改了 → `drift:`，沒被 import 的檔改了不影響。
- **`vcp code`**：`snapshot`（寫或重用，全保留，重用有上限的快照時 WARN `not_kept=`）、`verify --id`（快照本身還成立嗎，
  不看工作樹）與 `verify --dir`（驗 `export` 出的目錄，不需要 git；VERDICT 帶 `id=`，同時給 `--id` 必須等於它，否則
  `mismatch:`；index 路徑上的連結一律 `mismatch:`、不跟隨）、`diff --id --root | --run [--attempt]`（目前的檔漂移了沒，
  不碰快照位元組）、`export --id --out`（不寫進 data root、不覆寫非空目錄）。
- `eval ingest --code LABEL=ID`：把 `vcp code snapshot` 寫的快照掛到 `train run` 以外的 run（binding `manual`）。
- 備份與 `gc scan` 收快照、trace、授權與依據（run 依據的 `run.yaml` 不見 → 那個 run 的備份 `not_found:`）；provenance
  圖有新的 entity 與邊（快照 → trace、授權的依據、kernel 快照 → submission）。
- 回歸門檻 `tests/unit/test_regression_gate.py` 加 `0.18.0` 那一列；`examples/quickstart.py` 多一段 `train run` →
  `code=snapshot` → `vcp code verify`（要求 `status=OK`）。

### Changed
- `train run` 第一次寫入前的順序：輸入檢查 → 探針 → 子程序的 vcp（`--venv` 裡的 vcp `MAJOR.MINOR` 不同 → FAIL
  `vcp_mismatch:`、`child_vcp=`）→ root 規劃與掃描 → 授權比對 → 磁碟檢查 → 寫快照。`--code-root` 不是目錄 → FAIL
  `not_found:`；`code.<label>` / `authorization` 的 ref 名稱跟 `--evidence` / `--labels` 撞名 → `evidence_conflict:`。
- 環境探針多回報 `distributions` 與 `identity`，只看 `sys.path` 上非空的項目：在哪個目錄下命令，記下的 distribution 都
  一樣（目前目錄裡過時的 `*.egg-info` 不再蓋掉真的那一份）。
- provenance 的 run entity 只在等級高於 `declared` 時帶 `code_grade`（缺席 = `declared`）：沒有程式碼紀錄的圖、已預登記的
  E5 與已發表的 benchmark 的 `workload_hash` 都跟 0.17 相同。
- 與 spec 文字不同、以程式碼為準的地方集中在後記 §2.1 第 45 條：`verify --dir` 帶 `id=` 並接受 `--id`；明要的快照遇到
  不存在的 root → FAIL `not_found:`；`vcp code snapshot --root` 在 data root 或 configs root 裡面 → `invalid:`；一般目錄
  root 不往下走進含 `.git` 項目的子目錄（另一個 repository，記進 `excluded_paths`，要涵蓋就 `--code-root`）；有 `.git`
  項目但 git 問不動的樹仍是 git root、掃描 fail closed；大小寫重名的預檢每個平台都做，Windows 的路徑長度預檢量暫存檔的
  路徑；`authorize` 多 `--supersedes OLD`。
- CI 的測試 job 逾時從 30 分鐘改成 45 分鐘（Windows 的 job 加上 Wave 1c 約 30 分鐘）。

### Fixed
- `vcp.core.build` 的 git 呼叫改用 `vcp.core.proc.git_environment()`（去掉 `GIT_DIR` 等決定 repo 的變數）：在 git hook
  或設了 `GIT_DIR` 的 shell 裡，產物的 `vcp_version` 仍是 vcp 自己 repository 的 commit，不再記成別的 repo 的。
  `gitstate` 用同一個環境（dirty 工作樹後記 §3 第 3 條）。

### 相容性與升級
- 0.17 以前的 vcp 讀到新紀錄會 FAIL：`train.yaml` / `run.yaml` 的新 evidence kind（每個 0.18 的 `train run` 都會寫）、
  備份清單的新 role、`stage.json` 的 `code` / `code_snapshot`、寫了 `require_code` 的 `submit.yaml`（`extra_forbidden`）。
  讀同一個 data root 的每個 checkout 與每個訓練 venv（editable 的 vcp）都先升到 0.18，再跑第一個 0.18 的 `train run`；
  訓練 venv 的 vcp MINOR 不同 → FAIL `vcp_mismatch:`，一個檔都不寫。
- provenance 索引：`code_grade` 是 run entity 的新屬性，`sync` 會當成改寫而拒絕 → 每個 checkout `vcp provenance rebuild`
  一次（SQLite 與 PostgreSQL 都是）。
- 舊紀錄照讀、不改寫、不補快照：0.11 以後的訓練 run 多半是 `commit`，更早的、dirty 而沒有 patch 的、沒有 `train.yaml`
  的是 `declared`。`env.<n>.json` 的新段落舊 vcp 不讀；三種新產物在舊 vcp 眼中是一般產物，`artifact verify` 照驗。
- 沒有新內容的紀錄位元組不變：沒有新 ref 的 `TrainRecord` / `RunCard`、`require_code: declared` 的 profile、沒有
  `code` 的 `stage.json` 都跟 0.17 逐位元組相同（golden `tests/compat_v0170.py`）。
- 快照可能含寫死在程式碼裡的機密，會跟著進 data root 與 tier 2 備份：機密放環境變數或憑證檔。

### 已知限制
- 見 spec §12 與後記 §1、§2.2。主要是：
  - 只追得到用 `Session` 的 Python 程序：worker、非 0 rank、非 Python 程式、被強制結束的程序沒有 trace，等級最多 `snapshot`；
  - 未追蹤的設定不是身分；就地編譯的擴充是 `unlisted`；生成程式碼登記表只內建三項；「改過」是事後比對；
  - 訓練 venv 裡 editable 的 vcp checkout 整個是一個 root：雜湊慢、文件一改 id 就變；data root 路徑長時在 Windows 上會被
    `MAX_PATH` 預檢降成 `unwritable`（開了 `LongPathsEnabled` 也一樣）；
  - 等級每次讀取都全量雜湊；重用的粒度是 root；儲存不去重；中斷的半途目錄擋住那個內容直到 `vcp artifact clean`；
  - 授權不判斷 benchmark 的內容、沒有時效；沒有授權時，少數非磁碟滿的寫入錯誤仍會讓 `train run` ABORT（後記 §2.2
    第 11 條，凍結前的契約項）。

發版時的全套測試（Windows）：`uv run pytest --cov=vcp` = 3784 passed / 97 skipped，覆蓋率 96.31%。

## [0.17.0] - 2026-11-02

0.16.0 後記（`docs/superpowers/plans/2026-10-30-vcp-0160-selection-and-disk-followups.md`）§2.2 的第 6、7、10、11、
12 條，與 RSNA Knee 收尾後記（`docs/superpowers/plans/2026-10-23-rsna-wrapup-followups.md`）§4 的磁碟盤點（#63、
#64、#65；spec `docs/superpowers/specs/2026-11-01-vcp-0170-selection-gaps-and-gc-design.md`，後記
`docs/superpowers/plans/2026-11-01-vcp-0170-selection-gaps-and-gc-followups.md`）；tag `v0.17.0` 打在發版 PR 的
合併 commit 上。
MINOR 的理由：
- 台帳與產物的新內容：`selected` 列的 `chosen` 可以是空的（`select --none`）；條目多一種寫法 `<id>@<ref>`；新產物
  kind `gc_scan`（`scan.json`、`items.jsonl`）。
- CLI 契約：新命令 `vcp gc scan`；`submit select` 的 `--none`，`--record` 收 `<id>@<ref>`；新字
  `selection=unticked`（`select`、`status`；`final` 對已記的空選取報 `selection=differs`）與 `--json` 的 `selection.resolved`；失敗的 `sync` 與 `upload`
  的 `sync_failed:` 也帶 `cli_warnings=`；`status`、`report`、`final` 的選取比對改以標籤為準。沒有新的 `reason=`
  字彙。
- API：`VcpError.cli_warnings`（`PlatformError(cli_warnings=)` 照舊可用）與
  `vcp.submit.platforms.base.with_cli_warnings`；`SubmissionLedger.refs_of`、`owners`；`vcp.submit.select.resolve`；
  `vcp.train.status.checkpoint_dirs`；backup `Collector` 的記錄端（`Recorder`、`attempt`）與 `walk_all(split=)`；
  `vcp.core.atomic.append_whole_line`。

### Added
- `vcp submit select --none`：記下「平台上一發都沒勾」，寫一列 `chosen: []`（最新一列已是空的就不寫；之後再
  `--record` 以新列為準）。`selection=unticked` 單獨不 WARN；有 `final` 列時是 `unticked,differs`、WARN，因為平台
  會照自己的規則挑，vcp 不知道挑了哪幾發。不判 `slots`。
- `--record <id>@<ref>`：同一個 id 傳過不只一次時，指定勾的是哪一發；ref 要是那個 id 的上傳（`uploaded`、
  `scored`、`errored` 列的 `platform_ref`），否則 `not_found:`。`report` 只標那一發；比對的單位仍是 submission
  標籤，所以 `slots` 數的是不同標籤數。同一個 id 同時以 `<id>` 與 `<id>@…` 出現、或兩項指到同一個 ref →
  `invalid:`。
- `vcp gc scan [--root DIR]… [--min-mib M] [--no-record] [--json]`：磁碟盤點。掃 data root（遞迴）、每個 run 的
  檢查點目錄（不遞迴）與 `--root`；每個大項目（預設 ≥ 100 MiB）印一行：類別（`protected` `debris` `referenced`
  `rebuildable` `record` `unreferenced`）、大小、引用者，有 `train upload` 驗過的副本時加 `copy`，逐位元相同的
  複本加 `duplicate of`。只讀正本（run 卡、`train.yaml`、台帳、預登記、backup 清單與目的地、產物 manifest 的
  input），不讀 provenance 索引；不上鎖；**不刪任何檔**，也沒有刪除模式——所以 RSNA 收尾後記與賽後報告寫的
  `vcp gc --dry-run` 改名為 `gc scan`。有引用沒讀到（`skipped=`）、有目錄讀不了（`unreadable=`）、有 run 還在
  `running`（`running=`）時 WARN。
- 產物 `artifacts/gc_scan/<id>/`（id `gc-<時間>-<nonce>`；`scan.json` + `items.jsonl`）：每次掃描寫一份，記下當時
  vcp 的紀錄有沒有引用每個大項目，人刪了檔之後它就是證據；`--no-record` 不寫（VERDICT `scan=none`）。

### Changed
- `foreign:<ref>` 條目在讀取時解析：ref 之後被台帳認成自己某個 id 的上傳，就讀成那個 id。台帳照寫人說的；0.16.0
  對這種條目的 `differs` 誤報與 `report` 不標都消失。`select` 記這種條目時多印一行 `note:`。
- 失敗的 `sync`（`sync_failed:`、CLI 非 0、`platform_response:`；`kaggle_not_found:` 時是 `cli_warnings=0`）與
  `upload` 上傳前同步的 `sync_failed:`，VERDICT 也帶 `cli_warnings=<n>`；某一頁內容壞掉時，這一頁與前面頁的警告行
  一起算。FAIL 只有個數，行在 log。
- 每日 log `logs/vcp-<日期>.jsonl` 在 Windows 上的行尾從 CRLF 改成 LF（#63 換掉了 `logging.FileHandler`）。
- `train status` 的 `.tmp` 掃描改用 `os.scandir`：不進符號連結與 junction（之前指回上層的 junction 會一路繞到
  reparse 上限）；讀不了的目錄每個只略過一次，記一筆 WARNING、印一行 `tmp_scan: skipped <path> (<Class>)`，不再
  ABORT；連結以它自己的路徑列出，指向不存在目標的 `.tmp` 連結也列。VERDICT 與 `--json` 不變（#64）。
- `console_marker` 讀不到 console 時記 WARNING（檔案不存在只記 DEBUG）；`status_cmd`、`_final_locked`、`train_run`
  拆成小函式，輸出不變（#64）。

### Fixed
- 其他只增的 jsonl 寫到一半失敗（磁碟滿、被中斷）不再留下半列：量測台帳（`readings`、`judgements`、`sigma`）、
  `prereg.log.jsonl`、`supersession.jsonl`、`history.jsonl`、`anchors.log.jsonl`、`unseal.jsonl`、
  `backup.log.jsonl`、`submissions.jsonl` 與每日 log 都經 `append_whole_line`，失敗時只截掉自己寫的位元組（#63）。
  之前黏上去的半列會讓之後讀它的命令 FAIL `bad ledger row`，或讓 `backup verify` 永遠報 `bad_stamps:`。
- `stamp()` 在 Linux 上也把 1000 年以前的年份補到四位（glibc 的 `%Y` 印 `1-01-01`，Windows 印 `0001-01-01`）；
  四位數年份的輸出不變。

### 相容性與升級
- 0.16.0 讀到空的 `chosen`（`select --none` 寫的）會 FAIL `bad ledger row`（每個 submit 寫入命令、`status`、
  `report`、`backup manifest`、`backup verify`）。讀寫同一份台帳的每個 checkout 或 worktree 先升到 0.17.0，才第一次
  `select --none`（`configs` 台帳：共用它的每個 checkout；`shared` 正本：同一個 data root 的每個 worktree）；在那
  之前 0.16 與 0.17 可以共用台帳。
- `<id>@<ref>` 條目 0.16.0 照常載入，但讀錯：`status`、`select`、`final` 可能誤報 `differs`，條目數與標籤數不同時
  誤報 `slots`，`report` 不標這些列。多半只會多報、不會 FAIL；例外是沒有 `final` 列、可選的 id 有兩個以上、記了
  `A@1,A@2` 時，0.17.0 報 `slots`（不同標籤數 1），0.16.0 照條目數報 `ok`。建議升級，不擋。
- `foreign:<ref>` 的解析只改讀法；同一份台帳在 0.17.0 的 `differs` 比 0.16.0 少（少的都是誤報）。
- `gc_scan` 是新的產物 kind；舊 vcp 的 `artifact status`、`verify`、`clean` 與 provenance 索引不分 kind，照常
  處理。backup 清單的位元組不變（重構前先鎖了 golden）。
- 在 Windows 上讀每日 log 的工具若依賴 CRLF，要改成按 LF 切行。
- 不需要遷移：0.16.0 寫的每一列在 0.17.0 意思不變。

### 已知限制
- 見 spec §12 與後記 §1、§2.2。主要是：
  - 平台的勾選仍讀不到（kaggle CLI 2.2.5 沒有對應旗標）；`--none` 時平台會計哪幾發，vcp 不知道；
  - 沒有 ref 的一發只能用裸 id 記，ref 含逗號的條目寫不出來；
  - 失敗的 `sync` 只帶警告的個數，本機 `OSError` 的 ABORT 不帶；
  - gc 只知道 vcp 自己的紀錄，`unreferenced` 不等於可以刪；只以 sha 記的權重（`eval ingest --weights`、kernel 的
    `WeightRef`）不算引用；
  - gc 不跟隨連結，也還不說有連結沒走（後記待辦 10）；硬連結算兩次；壓縮或重新打包的複本認不出來；符號連結
    迴圈讓整次掃描 ABORT（停下，不給錯的分類）；很大的 `--root` 沒有進度輸出；
  - 整列 append 不加鎖：檢查與截斷之間有短窗口，硬殺與斷電不涵蓋。

## [0.16.0] - 2026-11-01

RSNA Knee 收尾後記（`docs/superpowers/plans/2026-10-23-rsna-wrapup-followups.md`）§1 的 1b、§2、§3（#58、#61；
spec `docs/superpowers/specs/2026-10-30-vcp-0160-selection-and-disk-design.md`，後記
`docs/superpowers/plans/2026-10-30-vcp-0160-selection-and-disk-followups.md`）；tag `v0.16.0` 打在發版 PR 的
合併 commit 上。
MINOR 的理由：
- 台帳與產物的新內容：提交台帳的事件 `selected`；`submit.yaml` 的鍵 `selection_warn_hours`；`env.<n>.json` 的
  `disk`；`train.log.jsonl` 的 `disk_full`／`low_disk` note，以及 `started` 事件的 `checkpoints`、`final`。
- CLI 契約：新命令 `vcp submit select`、新選項 `train run --min-free-gib`；新 VERDICT 欄位 `selected=`
  `written=` `selection=`（`select`、`status`、`final`）、`cli_warnings=`（`sync`、`upload`）、`free_gib=`
  `min_free_gib=` `disk_path=` `disk_evidence=` `disk_check=`（`train run`）、`tmp=`（`train status`）；新
  `reason=` 字彙 `low_disk:`、`disk_full:`（只在 `train run`）；`status`、`final`、`sync`、`upload`、`train run`、
  `train status` 可能從 OK 變成 WARN。
- API：`Platform.list_submissions` 回傳 `PlatformList`（舊的 list 回傳仍被接受）。

### Added
- `vcp submit select --dataset T --record A,B [--message M]`：記下在平台上實際勾選的最終提交，一組選取記一列
  （同一組再記不寫）；`final` 封槍之後也能記；不看截止、不呼叫平台。
- `submit status` 的 `selected=<n>|none`、`selection=none|ok|missing|slots|differs`：截止前
  `selection_warn_hours`（預設 48，`null` 關掉 `missing`）還沒記、數量不對、或與 `final` 不同時 WARN；只在
  `board_rule: best` 核對。`report` 標出被選的列；`final` 印 `next:`，已記的選取與這次不同時 WARN
  `selection=differs`。
- `sync`、`upload` 的 `cli_warnings=<n>`：每行印 `cli_warning: <行>`，提到 outdated 時提示升級 CLI；警告不寫台帳；
  `status` 不提示（spec 裁決 R1）。`upload` 以 `upload_failed:`、`upload_unconfirmed:` 收場時，回讀看到的警告
  也算進去，包括後面的頁失敗之前已經讀到的頁。
- `train run --min-free-gib G`（預設 10，`0` 只記錄）：第一次寫入前量每個會寫的磁碟區（run 目錄、`--cwd`、
  checkpoint glob 的前綴），最低的低於門檻就 ABORT `low_disk:`；讀數寫進 `env.<n>.json` 的 `disk`；讀不到 WARN
  `disk_check=unavailable`。
- attempt 失敗後：console 最後 64 KiB 有磁碟滿的字樣 → FAIL `disk_full:`（`disk_evidence=console`）；可用空間
  掉到門檻下 → FAIL `low_disk:`（the disk may have filled）；兩者都寫一筆 `note` 事件。vcp 自己在 `train run`
  裡寫不下紀錄（ENOSPC、EDQUOT、WinError 112／39）→ 停掉 child、ABORT `disk_full:`（`disk_evidence=vcp`）；上傳
  步驟的記帳寫不下時，建議改成 `vcp train upload`，不是 `--resume`。
- `train status` 的 `tmp=<n>`：列出 run 目錄（遞迴）、登記過的 checkpoint 旁邊、以及 `started` 事件記下的
  `--checkpoints`／`--final` glob 所在目錄（不遞迴；相對的 glob 不往 cwd 的上層掃）裡殘留的 `.tmp`；有就 WARN。
  唯讀、不刪。

### Changed
- `run.yaml`、`train.yaml`、`submit.yaml`、`dataset.yaml` 的整份重寫改成「同目錄暫存檔 → fsync →
  `os.replace`」，讀者只看得到完整的舊檔或新檔；Windows 上目標被暫時占用時重試 5 次（約 1.55 秒）。位元組不變。

### Fixed
- `train.log.jsonl` 寫到一半失敗（例如磁碟滿）不再留下半列：截斷回寫之前的位置，再把原本的錯誤丟出。
- 效能：provenance 狀態計算先建一次切分查表（#56），大圖的 FULL 重建不再每筆讀數都掃整張圖；算出的狀態完全
  相同。這是 E5 量測的殘差查出來的（`docs/benchmarks/postgres-provenance-break-even-v1.md` 最後一節）。

### 相容性與升級
- 0.15.1 以前的 vcp 讀到 `selected` 列會 FAIL `bad ledger row`（每個 submit 寫入命令、`status`、`report`、
  `backup manifest`、`backup verify`）。讀寫同一份台帳的每個 checkout 或 worktree 先升到 0.16.0，才第一次
  `select --record`；在那之前 0.15 與 0.16 可以共用台帳。
- `submit.yaml` 寫了非預設的 `selection_warn_hours` 之後，讀它的 vcp 都要 0.16.0（舊版 `extra_forbidden`）。
- 訓練端：`env.<n>.json` 多 `disk`、`started` 與 `note` 事件多幾個 key，舊 vcp 照讀；`train.yaml`、`run.yaml`
  的內容不變。不需要遷移。
- `train run` 的可用空間低於 10 GiB 時，第一次寫入前就 ABORT `low_disk:`；小磁碟或測試機用 `--min-free-gib 0`
  只記錄不擋。

### 已知限制
- 見 spec §5.4、§12 與後記 §1。主要是：
  - 只認得固定的幾種磁碟滿字樣；
  - 可用空間不反映 Windows 的配額；
  - `foreign:<ref>` 之後被認成自己的上傳時，仍以 `foreign:` 標示；
  - 其他只增的 jsonl 寫到一半仍可能留下半列（後記待辦 11）；
  - `train.log.jsonl` 的截斷不上鎖；
  - `sync` 失敗時的 VERDICT 還沒有 `cli_warnings=`（後記待辦 12）。

### 0.15.1 之後在 main 上、本身不需要發版的內容
- README 改版（#54）；E5 打平點實驗的結果與量測後的發現（#55、#59）；RSNA Knee 賽後報告（#57）。

## [0.15.1] - 2026-10-24

Kaggle CLI 的版本警告不再讓讀提交列表失敗（#52，RSNA 收尾後記
`docs/superpowers/plans/2026-10-23-rsna-wrapup-followups.md` §1 的 1a）；tag `v0.15.1` 打在發版 PR 的合併
commit 上。PATCH 的理由：CLI 命令、VERDICT 欄位、exit code、`reason=` 字彙與產物／台帳內容都沒變；略過的
警告只寫進 vcp 的 log，log 行不是 CLI 契約（VERDICT 的 WARN 排在 0.16.0，後記 §1 的 1b）。

### Fixed
- 讀 Kaggle 提交列表的三條路徑（`submit sync`、`submit upload` 的上傳前同步、CLI 失敗後的回讀）：kaggle CLI
  2.2.4 在伺服器知道有更新版時，會把 `Warning: Looks like you're using an outdated kaggle version…` 印在
  stdout、JSON 的前面，`parse_submissions` 對整段輸出做 `json.loads`，因而 FAIL
  `platform_response: not JSON`（RSNA，2026-10）。現在只略過答案前面以 `Warning:` 開頭的行與空白行，每一行經
  redact 後寫進 vcp logger 的 WARNING；其他任何行、只有警告沒有答案、答案之後才出現的警告，都還是 `not JSON`。

### 0.15.0 之後在 main 上、本身不需要發版的內容
- policy v2 的三段量測證據與紀錄、操作指南與 `vcp-provenance` skill 的 v2 建議（#41–#48），以及 benchmark
  runner 的兩個修正（#42 real validation 的 artifacts、#48 CPU 身分錯誤）。skill 的更新隨本版的 plugin 版本
  發出。
- RSNA 收尾的後續計畫（#49）；E5 打平點實驗的事先登記、dense workload、分析腳本與 runner，以及 PostgreSQL 的
  ADDED／REMOVED 正確性測試（#50、#51）。
- 以上只動 `docs/`、`tests/`、skill 與 CI 的路徑篩選，`src/vcp` 不變。

### 相容性
- 不變：台帳、產物、SQLite 索引、PostgreSQL DDL 與 policy；不需要遷移，也不需要重建索引。
- CLI 2.2.5 的 JSON 形狀沒有另外確認：RSNA 端升到 2.2.5 之後 `submit sync` 成功，代表 2.2.5 的列表能被解析；
  `is_errored` 依賴的出錯形狀沒有再驗證。

## [0.15.0] - 2026-10-10

PostgreSQL adaptive provenance 的 policy v2（#39，Data_Base 課程專題；spec
`docs/superpowers/specs/2026-10-09-vcp-postgres-adaptive-policy-v2-design.md`）；tag `v0.15.0` 打在發版 PR
的合併 commit 上。
MINOR 的理由：
- policy artifact 的新內容：`policy.json` 可以是 `policy_version: postgres-adaptive-v2`，帶 `band`
  （`stratified_edges`：依 `⌊log10 total_edges⌋` 分層，每層記 incremental／full 的 RMSE 與觀測數；或
  `relative`），沒有 v1 的兩個 RMSE 欄位；id 是 `postgres-adaptive-v2-<calibration sha 前 12 碼>`。
- 決策 telemetry 與 `vcp provenance ingest` VERDICT 的 `policy_version` 多一個值 `postgres-adaptive-v2`；
  reason 字彙不變（DDL 不變）。
- `load_policy_artifact` 對 `policy.json` 裡認不得的 `policy_version`，在模型驗證之前就報
  `incompatible_policy: provenance policy policy version`。
- benchmark runner（`tests/performance/provenance/`，證據契約的一部分）：held-out v2 的 seeds
  `HELDOUT_V2_SEEDS = (20261101, 20261102)`、比較方法 `postgres_adaptive_v1`、選項
  `--comparison-policy-from`、held-out v2 的輸出 `kind = postgres-provenance-heldout-v2`。

### Added
- `vcp.provenance.policy_bands`：兩種信心帶（`RelativeBand`、`StratifiedEdgesBand`）、
  `band_allows_incremental`、`fit_band`、`edges_decade`、`width`。
- `vcp.provenance.strategy`：`AdaptivePolicyV2`、`fit_cost_models`、`fit_policy_v2`、`policy_from_payload`、
  `POLICY_VERSION_V2`、`SUPPORTED_POLICY_VERSIONS`、`HELDOUT_V2_SEEDS`；`select_strategy`、
  `load_policy_artifact`、`write_policy_artifact` 依 `policy_version` 分派。
- 預先登記的候選帶比較 `tests/performance/provenance/compare_bands.py`（commit `1823807`，之後才執行）與證據
  `docs/benchmarks/postgres-provenance-band-comparison-v1.json`：以 seed 交叉驗證的標準化殘差為判準，勝者
  `stratified_edges`（B 1.011 對 A 1.584）。
- 凍結的 policy `postgres-adaptive-v2-9f4e58346529`（`policy.json` SHA-256
  `6fe654a90468edb57aa84fdec7ac2e53cf18b20106f7a77d65df8ac7cd27c000`）：
  `docs/benchmarks/postgres-provenance-policy-v2.json` 與它的 `-artifacts/`，由 `publish_policy_v2.py` 從
  calibration v2 與比較結果發布；成本模型與 v1 完全相同，只差信心帶。
- held-out v2 評估（`evaluate_adaptive.py --comparison-policy-from`）：v2 與凍結的 v1 在新 seeds 上同場，
  v2 的正式 gate、v1 並列、各規模層的診斷與 H1／H1a；real 驗證同樣可加 v1 比較方法。
- 量測前的檢查：policy 配對（v2 為主、凍結的 v1 為比較、同一份 calibration）與環境指紋（PostgreSQL 主版號、
  backend schema、`maintenance_environment` 指紋），不符就在量測之前停下。

### Changed
- 操作指南：full rebuild 不自動 `VACUUM`（2026-10-09 裁決：它會改變 FULL 的量測成本），需要時手動
  `VACUUM (ANALYZE)`；`auto` 的建議依 policy 版本分開寫。README 路線圖：policy v2 排在稽核 Wave 1c 之前。
- `.gitattributes`：`docs/benchmarks/**` 不做換行轉換，Windows checkout（`core.autocrlf=true`）才不會改到
  證據檔的雜湊。

### 相容性
- 不變：PostgreSQL DDL 與 `POSTGRES_SCHEMA_VERSION`（1）、`BENCHMARK_SCHEMA_VERSION`（1）、reason 字彙、
  SQLite 索引、提交台帳與其他產物格式；不需要遷移，已建的 PostgreSQL 索引不必重建。
- policy v1（`postgres-adaptive-v1-9f4e58346529`）照舊載入，決策逐位元相同：三份 v1 證據的 219 個決策都重現。
- 0.14.0 以前的 vcp 讀到 v2 的 `policy.json` 會報 `mismatch: provenance policy payload`（它把每個
  `policy.json` 都當 v1 嚴格驗證）。
- 量測（six-method v2、held-out v2、real RSNA v2）在本版之後依計畫附錄 A，從 `v0.15.0` 的 worktree 跑；
  結果另行發布。

## [0.14.0] - 2026-10-09

VCP-048：平台做完卻沒有分數的提交（#37）；tag `v0.14.0` 打在發版 PR 的合併 commit 上。
MINOR 的理由：
- 台帳新事件 `errored`：必填 `submission_id`、`source`、`at`、`platform_ref`、`platform_status`，
  帶 `public` 或 `private` 是 schema 錯誤（`errored needs no score`）。由 `sync` 與 `upload` 的上傳前
  同步寫入，一律 `source=platform`。0.13.0 以前的 vcp 讀不動它（見「相容性與升級」）。
- VERDICT 新欄位：
  - `submit sync` 的 `errored=`（一律印）：這次寫入的 `errored` 列數；大於 0 時 WARN，所以新的出錯
    只在寫入的那一次提醒。
  - `submit status` 的 `errored=`（一律印）：最新一發出錯的 id 數。出錯是已結束的狀態，從不因此 WARN。
- `submit final` 的決選表（`final` 列的 `table`）多一個 `why` 值 `errored`。它不在 `NOT_RANKED`，
  所以算進 `unranked=`、列在沒排名的清單裡（WARN）。
- `--json` 的新內容：`sync` 的 `result.errored`（這次寫入的列的 id，照寫入順序）、`status` 的
  `result.errored`（id 清單）、`report` 每列的 `errored`（foreign 一律 `false`）。
- 人看的行：`sync` 每寫一列印 `errored: <id> (the platform finished it without a score)`；
  `status` 印 `errored: <id>`；`report` 出錯那一發的行尾加 ` errored`。
- 行為：`sync` 的冪等改跟同一個 ref 最新的結果列比（見 Changed）。

### Fixed
- **VCP-048：平台做完卻沒有分數的提交。** Kaggle code submission 的隱藏重跑出錯時，CLI 2.2.4 把它
  列成 `SubmissionStatus.COMPLETE`、兩個分數都是空字串，JSON 沒有錯誤訊息。`sync` 只看分數，那一發
  在台帳裡跟「還在跑」一樣：`status` 永遠算它 unscored 而 WARN，`report` 分不出出錯與還沒出分，
  `final` 可能選中一個在平台上沒有結果的 id。現在：
  - 平台契約多一個判斷 `PlatformSubmission.errored`。Kaggle 的規則
    （`vcp.submit.platforms.kaggle.is_errored`）：狀態以 `.` 分割的最後一段轉小寫是 `error`，或是
    `complete` 而 public 與 private 都空；帶分數的一律不算。
  - `sync`（含上傳前同步）對上 id 之後照舊先綁定，出錯的一發寫一列 `errored`、不寫 `scored`。之後
    平台替同一發補上分數，照樣寫 `scored`，以較新的那列為準。
  - 每一發的結果由這個 id 的 `scored` 與 `errored` 列一起、照 `assign_scores` 的規則歸屬：`scored`
    是已出分，`errored` 是出錯，沒有是還沒出分。
  - `status` 把最新一發出錯的 id 列在 `errored=`，不算 unscored。
  - `report` 出錯那一發沒有 public／private，下一發的 delta 跟接在還沒出分的一發後面一樣是空的。
  - `final` 依序判斷 `probe`、`not_uploaded`、`errored`，然後才是 sealed 讀數與來源檢查；出錯的
    不讀 provenance 與 sealed 讀數。重傳之後出分就照常排名。
  - `arrivals()` 判斷 foreign ref 是不是自己的上傳時，`errored` 列跟 `scored` 列一樣能把 ref 綁到
    id。
- Release 回歸門檻多一列 `VCP-048 (0.14.0)`（Kaggle 的判斷、schema、sync 的寫入與來回、arrivals、
  status、final），刪掉或改名任一個測試即紅。

### Changed
- `submit sync` 的冪等改跟同一個 (id, ref) 最新的結果列（`scored` 或 `errored`，台帳順序）比：是
  同一種、分數與狀態也相同才不寫。狀態沒變時重跑照樣不寫；在有分數與沒分數之間來回時（分數 → 空 →
  同一個分數，或空 → 分數 → 空）每一步都寫，結果跟平台最後的狀態一致。沒有 `errored` 列的台帳，
  最新的結果列就是最新的 `scored` 列，行為跟 0.13.0 相同。
- `final` 什麼都排不了時，`no_sealed_readings:` 的訊息在有出錯的候選時說出幾發出錯（列出 id）：
  最新一發沒有分數，到平台看、再傳一次；還有其他沒排上的條目時才接著保留解封 sealed 的提示。字彙
  照舊，VERDICT 不加欄位。
- 文件：`docs/reference/cli.md` 的 `submit upload`、`sync`、`final`、`status` / `report` 與台帳
  位置一段；`CLAUDE.md` / `AGENTS.md` 的事件清單；skill `vcp-train-submit-backup` 與鏡射；提交治理
  spec 第 32 條；稽核文件第 18 節；spec `2026-10-09-vcp-errored-submissions-design.md` 與後記
  `2026-10-09-vcp-048-errored-submissions-followups.md`。
- Python API（自己登記平台、或在程式裡呼叫這些函式的人要看）：
  - `PlatformSubmission` 多一個欄位 `errored: bool = False`（放在最後、有預設值，既有的建構呼叫
    不必改）。用 `register_platform` 登記的平台要自己判斷哪一發算出錯，不設就永遠不寫 `errored` 列。
  - `SyncResult.errored_ids`（這次寫入的 `errored` 列的 id，照寫入順序）與唯讀 property `errored`
    （它的長度）。
  - `StatusView.errored`（必填，只有 `status()` 建它）；`ReportRow.errored`（預設 `False`，放在
    最後，位置參數的建構照舊）。
  - `SubmissionLedger.outcomes`、`assigned_outcomes`、`latest_outcome`、`outcome_for_ref`。
    `score_for_ref` 保留，但 vcp 自己不再用它。
  - `assign_scores` 搬到 `vcp.submit.ledger`（`final` 也要用，放在 `report` 會循環 import）；
    `vcp.submit.report` 照樣匯出它，舊的 import 不用改。它的 `scores` 也可以帶 `errored` 列。

### 相容性與升級
- 0.13.0 以前的 vcp 讀到 `errored` 列會 FAIL `bad ledger row`：每個讀者都嚴格驗每一列。所以一份
  台帳的每個讀者與寫者都先升到 0.14.0，才讓 0.14.0 對它跑 `sync` 或 `upload`：
  - `configs` 模式的台帳跟著 git 走：共用它的每個 checkout；
  - `shared` 模式的正本：同一個 data root 的每個 worktree。
- 不用遷移：升級後第一次 `sync` 替平台上已經出錯的那幾發各補寫一列 `errored`，WARN 一次
  （`errored=`），之後 `status` 不再因為它們 WARN。先跑的若是 `upload`，上傳前同步照樣補寫，但它的
  VERDICT 不報。
- 沒有 `errored` 列的台帳，讀寫行為跟 0.13.0 相同；`submit.yaml` 與其他產物的格式不變。
- `final` 可能從 OK 變成 WARN：候選或 baseline 的最新一發出錯時，它算進 `unranked=`、列在沒排名的
  清單裡。同一份台帳在 0.13.0 看不出出錯，可能是 OK。
- 已知限制（後記 §1；開放待辦在後記 §2.2）：
  - 沒有錯誤訊息的文字：CLI 2.2.4 的 JSON 沒有，vcp 不碰憑證、也不改用 Python API；錯在哪要到
    平台的提交頁看。
  - 沒有公開排行榜的比賽，每一發 COMPLETE 都沒有分數，會被判成出錯；`final` 因此一發都排不了，只會
    FAIL `no_sealed_readings:`（0.13.0 照 sealed 讀數排名）。目前沒有這種比賽。
  - foreign 列不變：它本來就存 `platform_status`，出錯的 foreign 一發只多一筆快照，不寫 `errored`
    列。
  - Manual 平台沒有列表：出錯的一發在 `status` 裡一直是 `unscored`，需要時用 `note` 事件手記。
  - 平台若把出錯的一發排回 PENDING，pending 什麼都不寫，結果仍是出錯，直到它出分或再出錯（Kaggle
    目前不會這樣）。
  - `upload` 的 VERDICT 不報上傳前同步寫的 `errored` 列，之後的 `status` / `report` 才看得到。
  - `status` 只看每個 id 最新的一發：較早的一發出錯、最新的已出分時不列它（`report` 那一行仍標
    ` errored`）。
  - `final` 也只看最新的一發（刻意偏保守）：較早的一發有分數、最新重傳的那一發出錯時，這個 id 是
    `why=errored`、不排名；再傳一次、出分之後恢復排名。
  - 狀態字在解析時就經過 redact：32 個以上連續英數字的狀態會變成 `<redacted>`，認不出出錯。實際的
    狀態字遠短於此。

## [0.13.0] - 2026-10-05

第三輪回報的 VCP-044～047 與文件同步（#35）；tag `v0.13.0` 打在發版 PR 的合併 commit 上。
MINOR 的理由：
- `reason=` 新字：`root_mismatch:`、`manifest_incomplete:`、`upload_unconfirmed:`。既有字用在新情境：
  `not_found:`（0.12 的 SQLite 索引）、`mismatch:`（schema 2 的索引）、`upload_failed:`（CLI 失敗，
  而且平台沒有列出）、`forget_refused:`（清單缺檔、本機副本不在目的地）、`sync_failed:`（列表逾時）。
- VERDICT 新欄位：
  - 每個 `vcp provenance` 命令的 `root=`（失敗時也帶）；root 不符時的 `index_root=`；PostgreSQL
    `rebuild` 取代別的 root 時的 `replaced_root=`。
  - `backup verify` 的 `incomplete=`（一律印）與 `local_copies=`（給了 `--dest` 時）；
    `backup status` 的 `incomplete=`；`backup push` 與 `backup manifest` 的 `local_copies=`。
  - `submit upload` 的 `exit_code=`（FAIL 時加 `readback=`）。
- `--json` 的新內容：
  - `provenance rebuild` 與 `sync` 的 `result.replaced_roots`：只有 PostgreSQL `rebuild` 取代了別的
    checkout 的 generation 時有值（那個 generation 記的 root；它沒記 root 時是 `{}`），其他情況是 `null`。
  - `provenance status` 的 `result.index`（這個 checkout 的索引在哪裡），以及索引記的四個 root 鍵
    `configs_root_id`、`configs_root`、`data_root_id`、`data_root`。
- 寫入內容：
  - SQLite 索引每個 configs root 一份：`indexes/provenance-<configs root id>.sqlite3`，schema 3，
    記著它服務的 configs root 與 data root。
  - PostgreSQL generation 的 metadata 多四個 root 鍵（DDL 不變，`POSTGRES_SCHEMA_VERSION` 仍是 1）。
  - `backup.log.jsonl` 的 `incomplete` / `local_copies`（大於 0 才寫）。
  - 同一個路徑有多個驗過的上傳時，清單優先記 rclone 的那份。
- 行為：tier 3 push 會送本機副本、會拒絕缺檔的清單；`--forget-remote` 多拒絕兩種情況；
  `submit upload` 在 kaggle CLI 失敗時回讀。

### Fixed
- **VCP-044：provenance 索引的 root 身分。** 每個 configs root 一份 SQLite 索引；兩種後端都記下索引的
  configs root 與 data root，root 不符時在任何 replay 或前綴檢查之前 FAIL `root_mismatch:`
  （`index_root=`），不再把另一個 checkout 分岔的台帳報成 `prefix_drift:`。root id 跟鎖檔同一個規則
  （`vcp.core.paths.path_id`）。PostgreSQL 一個 database 只服務一個 checkout：`sync` 不取代別的
  root 的 generation，`rebuild` 取代時 WARN `replaced_root=`；沒記 root 的舊 generation 在 rebuild
  之前一律 FAIL。`impact`、`stale`、`explain`、`graph` 也解析 configs root；解析不了時，每個
  `vcp provenance` 命令照樣以 VERDICT 收尾。
- **VCP-045：備份清單的完整性。** run 紀錄在清單建立前登記的 checkpoint 與證據都要在清單裡（任何角色
  都算）。缺了 → `backup verify` FAIL `manifest_incomplete`（`incomplete=`）；`backup status` 每份
  清單都重算，WARN 且不算 verified；tier 3 push 在動任何檔案之前 FAIL；`--forget-remote` 拒絕；
  `backup manifest` 寫出前自檢，有缺口 ABORT。
  - `backup status` 因此會讀清單點名的 run 紀錄。讀不了的那一份只讓它所在的清單變 `unchecked`
    （備註寫出那個檔與原因），其他清單照常列出，`backup verify` 照樣 FAIL。
  - `backup manifest --conclusion all` 跳過的 run 不留半份：走訪失敗時，那次走訪加進清單的項目全部
    收回；點名它的判決、提交與融合 run 也一起跳過（跟 run 被刪掉時一樣），都列在 `skipped=`。
- **VCP-046：本機的 `remote_copy` 跟著目的地走。** 不在 rclone、也不在目的地裡的副本，跟著
  `--tier 3` 推到目的地（從原檔送，原檔不在或不符就從本機副本送）、在目的地驗；0.13 以前的推送與
  驗證列不替它背書；`--forget-remote` 在它到目的地之前拒絕；`backup pull` 先從目的地拉，沒有再退回
  本機副本。
- **VCP-047：Kaggle CLI 失敗時回讀。** CLI 非 0 退出時在同一個上傳交易裡回讀（排除台帳已知的 ref，
  exit 0 的回讀也排除）：平台列出了 → 照寫一列、WARN `exit_code=`；沒列出 → FAIL `upload_failed:`；
  判斷不了 → FAIL `upload_unconfirmed:`。兩種 FAIL 都不寫列。Kaggle 的列表呼叫（上傳前同步、`sync`、
  回讀）各加 120 秒逾時；上傳本身不加。
  - exit 0、CLI 沒印出 ref 時，回讀若只看到台帳已知的 ref，會等滿整個回讀窗（約 17 秒），照舊記成
    未確認（`confirmed: false`）的上傳。
  - 逾時結束整棵程序樹（`uv tool` 裝的 kaggle 是啟動器加一個 python 孫程序）：Windows 用
    `taskkill /T /F`，不開新的程序群組，Ctrl+C 照樣傳得到 CLI；POSIX 讓 CLI 在新的 session 裡跑、
    用 `killpg` 結束；結束樹之後 CLI 還在就 `proc.kill()`。

### Changed
- 文件同步：稽核文件的狀態與第 17 節；1.0 門檻統一成一種說法；README 的穩定度說法；交接文件；
  `CLAUDE.md` 與 `AGENTS.md` 逐位元相同；orientation 地圖的版本歷史。新增
  `docs/reference/commit-map-2026-10.tsv`（2026-10 歷史改寫前後的 commit 對照，見「版本規則」）。
- 「版本規則」的發版步驟第 4 步照實際做法改寫：`main` 受保護，發版 commit 走 PR，tag 打在合併
  commit 上。
- Python API（自己登記平台、或在程式裡呼叫這些函式的人要跟著改）：
  - `vcp.provenance.backend.make_backend(config, data_root, configs_root)` 與
    `vcp.core.paths.provenance_index_path(data_root, configs_root)` 多了 `configs_root`；
    新增 `vcp.core.paths.path_id`。
  - `Platform.upload(...)` 多了關鍵字參數 `known_refs=`（台帳已有的 ref，回讀時略過）；用
    `register_platform` 登記的平台要接受它。

### 相容性與升級
- 升級步驟：
  1. 每個 checkout 跑一次 `vcp provenance rebuild`，SQLite 會建新檔。用 PostgreSQL 的，先讓每個
     checkout 各用自己的 service／database，再 rebuild。
  2. 不再有 0.12 的使用者之後，刪掉 `indexes/provenance.sqlite3`。
  3. 0.10.0 以前、為「同檔名不同路徑」的多折 run 建的清單，現在會報 `manifest_incomplete:`。用新 id
     重建清單，重推、重驗。
  4. 清單裡有本機副本，又要推到別的目的地時：用 0.13.0 跑一次 `backup push --tier 3` 與
     `backup verify`。在那之前，`status` 不會說 verified。
- 0.12 讀不動帶 `incomplete` / `local_copies` 的 `backup.log.jsonl` 列（`extra_forbidden`），同一個
  configs root 的寫入者要一起升級。
- 索引跟著 checkout 走：搬移或改名 checkout 之後要再 rebuild 一次。刪掉 worktree 不會刪它在
  `indexes/` 的 `provenance-<configs root id>.sqlite3`；索引是衍生品，不用的可以直接刪。
- 提交台帳（`submissions.jsonl`）的格式不變。

## [0.12.0] - 2026-09-29

RSNA Knee 第二輪回報的 VCP-038 第 2–4 段與 VCP-014（#33）；tag `v0.12.0` 打在發版 PR 的合併
commit 上。MINOR 的理由：
- `submit.yaml` 新欄位 `ledger: configs | shared`（`configs` 不寫出）。
- 新命令 `vcp submit ledger adopt`。
- 新選項：`submit upload --no-sync / --force "<理由>"`。
- VERDICT 新欄位：`ledger=`（寫入命令與 `status`）、`sync=`、`bound=`、`forced=`、`uploads=`、
  `already_uploaded=`、`rows=`、`sources=`、`duplicates=`。
- `reason=` 新字：`sync_failed:`、`already_uploaded:`、`not_adopted:`、`not_shared:`、
  `ledger_conflict:`。`locked:` 也用在等不到台帳鎖、以及同一個程序重入同一把鎖的 ABORT 上；既有的
  `invalid:`、`exists:`、`not_found:` 用在新情境。
- 台帳寫入內容的改變：
  - `uploaded` 的新來源 `source=platform`（同步綁上的平台發）與 `reason` 欄位（`--force` 的理由）；
  - `scored` 依 ref 冪等，`sync` 不再每次重寫。

### Added
- `ledger: shared`：台帳正本放在 `<data_root>/submit/<test>/submissions.jsonl`，同一個 data root 的
  worktree 共用一份。
  - 正本只由 `vcp submit ledger adopt [--from PATH]…` 建立。本 checkout 的 configs 台帳一定收，
    `--from` 再加；依 `ts` 合併一次，相同的列只留一份，同 id 的 `staged` 不同 → `ledger_conflict:`。
  - 沒有舊台帳也要跑一次，它建立空的正本。還沒 adopt 前，每個 submit 命令（含 `status`、`report`）
    都 FAIL `not_adopted:`。
  - `--from` 指到正本自己 → `invalid:`；同一個來源換個寫法再給一次，只讀一次。
- 台帳鎖 `vcp.core.lock`：`<data_root>/locks/submissions-<hash16>.lock`，Windows 用
  `msvcrt.locking`、其他平台用 `fcntl.flock`。
  - 寫入命令整段持有，拿到鎖才重讀台帳。
  - 等 60 秒拿不到 → ABORT `locked:`，訊息寫著持有者的命令、pid、主機與時間。
  - 同一個程序重入同一把鎖 → 立刻 `locked:`，不等。
- `submit upload` 先把平台列表同步進台帳再算配額（讀不到 → `sync_failed:`；`--no-sync` 略過、
  WARN）。同步之後才 FAIL 時，VERDICT 帶 `sync=` / `bound=`，同步寫的列留在台帳。
- 重傳護欄（VCP-014）：同一個 id 已上傳過 → FAIL `already_uploaded:`，訊息說明要加
  `--force "<理由>"` 才照傳。`final` 需要重傳時印出完整命令。
- `submit sync` 把對上 id 卻沒有對應上傳的平台發（PENDING 也算）寫成 `uploaded(source=platform)`，
  算配額也擋重傳；VERDICT `bound=`。

### Changed
- `submit sync`：
  - 只在 ref 還沒有 `scored` 列、或分數或狀態變了才寫；「最新分數」依平台時間 `at`。
  - 用描述配對時，先找以 id 開頭的描述，沒有才找提到 id 的（`S2 same as S1` 是 S2 的）。
  - 檔名＋時間的配對只看 vcp 與手動的上傳。
- `submit record`：
  - 補記已上傳過的 id → WARN `already_uploaded=<n>`（仍寫列）。
  - `--platform-ref` 已經有 `uploaded` 列 → FAIL `exists:`，不寫。配額裡同一個 ref 的上傳只算一次。
- `submit stage` 不收 `submissions.jsonl` 這個 id（`invalid:`）。
- `status`、`report`、備份不上鎖，略過還沒寫完的最後一列；備份的走訪與驗證、provenance 的檢查點
  跟著台帳位置走。

### 相容性
- 新 vcp 照讀舊台帳與舊 `submit.yaml`。`configs` 模式除了加鎖、上傳前同步、綁定與護欄，其他行為
  不變，既有台帳不必遷移。
- 舊 vcp 讀得動新台帳（用到的欄位都是既有的），但不會加鎖；讀到帶 `ledger:` 的 `submit.yaml` 會
  FAIL `extra_forbidden`。
- 切到 `shared` 的程序：
  1. 每個寫入者都先升到 0.12.0。
  2. 每個 worktree 都 commit 並拉到 `ledger: shared`；之後所有 submit 命令都停在 `not_adopted:`。
  3. 在任一個 checkout 跑一次 `vcp submit ledger adopt --dataset T --from <其他 worktree 的 configs
     台帳>…`；本 checkout 的一定會收進來。

## [0.11.0] - 2026-09-28

RSNA Knee 第二輪回報的 VCP-040 + 042（#30）與 VCP-041（#31）；tag `v0.11.0` 打在發版 PR 的合併
commit 上。MINOR 的理由：
- 新命令 `vcp data labels`。
- 新選項：`train run --evidence / --labels / --require-clean`、`eval ingest --evidence / --labels`。
- VERDICT 新欄位：`evidence=`、`labels=`、`evidence_changed=`、`commit=`、`modified=`、`untracked=`、
  `git_changed=`。
- `reason=` 新字：`labels_outside_subsets:`、`labels_on_sealed:`、`labels_mismatch:`、
  `evidence_conflict:`、`role_reserved:`、`dirty_tree:`。既有的 `invalid:` 也用在標籤列格式與
  `--evidence` 參數上。
- 新產物種類：`label_set`、`evidence`。
- 寫入內容的改變：
  - `run.yaml` / `train.yaml` 的 `evidence` 清單；
  - `train.log.jsonl` 的 `evidence` 事件，以及 `note` 的 `evidence_changed` / `git_changed`；
  - `env.<n>.json` 的 `git` 新欄位與 `train/git.<n>.patch`；
  - 備份新角色 `label_set` / `evidence`。

### Added
- `vcp data labels`（VCP-042，#30）：訓練標籤檔（`.csv` / `.jsonl`，一個 id 一列）對切分 plan 驗過後，
  存成不可變的 `label_set/<id>`。
  - 落在允許子集以外的 dataset 樣本 → FAIL `labels_outside_subsets:`。只報計數與前 5 個 sample id，
    不報標籤內容。
  - sealed 子集不能標（`labels_on_sealed:`）。
  - 不在 dataset 裡的列記 `external=`。
  - 一列都沒對到 → WARN。
- run 讀的證據檔（VCP-040，#30）：
  - 證據檔複製成不可變的 `evidence/<run>-<name>-<sha12>`。
  - `run.yaml` / `train.yaml` 多一張 `evidence` 參照清單，空的時候不寫出。
  - 附上的入口有三個：
    - `train run --evidence NAME=PATH --labels ID`：預檢（含名稱衝突與保留檔名）都在第一次寫入前；
      結束時原檔變了 → WARN `evidence_changed=`。
    - `Session.attach_evidence / attach_labels`。
    - `eval ingest --evidence / --labels`。
- 下游跟著認得證據與標籤集：
  - `train status`：`evidence=` / `labels=`，`--verify` 多出 `evidence:<名稱>` drift。
  - `eval status`：每個 run 的 `labels`。
  - 備份：新角色 `label_set`（tier 1）與 `evidence`（tier 2，含歷史列）。`backup verify` 比對 run
    釘住的 `manifest_sha256`。
  - provenance 圖：「產物 → run」的 `CONSUMED_BY` 邊；參照壞掉時 run 就是 broken。
- `train run --require-clean`（VCP-041，#31）：
  - `--cwd` 所在 repo 的追蹤檔有改動時，在第一次寫入前 FAIL `dirty_tree:`，帶 `modified=` 與 `commit=`。
  - 不在 repo 裡或 git 不能用 → `not_found:`，附 git 的原因。
- `vcp.train.gitstate`：vcp 對訓練 repo 的 git 呼叫都在這裡。
  - 固定前綴、`core.quotepath`、submodule 格式與結尾的 `--`。
  - 不繼承 `GIT_DIR` 等決定 repo 的環境變數；環境變數給的設定照樣有效。
  - 設 `GIT_OPTIONAL_LOCKS=0`。

### Changed
- `train run` 的工作樹紀錄（VCP-041，#31）：
  - 追蹤檔有未提交改動 → WARN（`modified=`），diff 存成 `train/git.<n>.patch`（10 MiB 以內），在該
    commit 上 `git apply` 就能還原。
  - `env.<n>.json` 的 `git` 多記改動與未追蹤的數量和路徑，以及 status 與 diff 的 sha256。
  - 結束時 HEAD 或追蹤檔的 diff 變了 → `note` 事件 `git_changed`，並 WARN。
  - 未追蹤檔（含 submodule 裡的）不算改動。
  - VERDICT 多 `commit=` / `modified=` / `untracked=`。
- `register_checkpoint` 只給權重；run 讀的其他檔改用 `attach_evidence`（VCP-040）。
- provenance 圖：`evidence` 產物只經由 run 自己的清單連到 run。沒被參照的副本（例如 ingest 失敗留下的）
  不再畫成 consumed。

### 相容性
- 新 vcp 照讀舊紀錄。
- 舊 vcp 讀不了這兩種新東西：
  - 帶 `evidence` 的 `run.yaml` / `train.yaml`，會 FAIL `extra_forbidden`；
  - 帶新角色的備份清單。
- 訓練 venv 要跟著升級。若它裝的是舊版、非 editable 的 vcp，wrapper 附上 `--evidence` / `--labels` 後，
  `Session.register_checkpoint` 就會失敗。比賽工作區的兩個 venv 應以 editable 指向新 tag 的 worktree。
- `GitInfo.dirty` 的意思不變，只有 submodule 裡的未追蹤檔不再算。
- `env.<n>.json` 的新欄位都有預設值，而且 vcp 本身不讀回它。

## [0.10.0] - 2026-09-25

RSNA Knee 第二輪回報（VCP-035 … VCP-043）裡可以先修的五件，各一個 PR（#24–#28）；tag `v0.10.0`
打在發版 PR 的合併 commit 上。MINOR 的理由：`submit upload` 的 VERDICT 多了 `platform_ref=` /
`readback=` / `detail=`；`reason=` 字彙多了 `weights_not_in_candidate:`、`upload_failed:`；
`uploaded` 列可以帶 `platform_ref`，`sync` 對新的 (id, ref) 即使分數沒變也寫 `scored` 列；backup
manifest 對多折 run 多出條目；`train upload` 的遠端名稱對同名 checkpoint 帶上層資料夾；訓練子程序
多了環境變數 `VCP_ATTEMPT`。

### Added
- `Session.attempt`（公開唯讀）與子程序環境變數 `VCP_ATTEMPT`：`--resume` 後每個 attempt 可以各寫
  自己的證據檔，不必呼叫私有的 `_attempt()`（保留為別名）；`note`、`register_checkpoint` 與收據 id
  `<run>-a<n>-<seq>` 都讀同一個數字（VCP-043，#26）。
- `vcp submit upload` 的 VERDICT：`platform_ref=`（有才帶）、`readback=matched|not_listed|ambiguous|
  known_ref|failed|interrupted`（有回讀才帶）、`detail=`（平台回覆，redact 後截 160 字）；VERDICT
  進 `logs/`，平台說了什麼從此查得到（VCP-037，#27）。
- `vcp.submit.kernel`（kernel 提交可以載入哪些權重）與 `vcp.submit.matching`（`mentions` / `leads`：
  vcp 怎麼從平台列表認出自己的上傳）。

### Changed
- **kernel candidate 的 `--weights` 必須是被判決的那組**（VCP-036，#25，使用者選的嚴格規則）：每個
  權重 run 必須是 eval run 或它遞迴展開的融合成員，否則 FAIL `weights_not_in_candidate`；candidate 的
  每個權重 run 也過 `trained_on_sealed` / `observed_sealed` / `provenance_required`；baseline 只受成員
  資格約束；probe 豁免但每項發現記進 `pairing.checks`（`weights:<run>=<finding>`）。
  `Staged.provenance` 與 `submit final` 對 kernel 提交取所有相關 run 最低的等級。
- `train upload`：run 內同名、不同路徑的 checkpoint（多折的 `fold-k/model.pt`）不再 FAIL
  `name_collision`，遠端名稱取能分開它們的最少上層資料夾以 `__` 串接（`fold-0__model.pt`）；檔名不
  重複的 run 名稱不變，舊的純檔名副本照舊算數（VCP-039，#24）。
- `sync`：配到的平台發若這個 id 還沒有帶它 ref 的 `scored` 列，分數沒變也寫一列——同檔重傳分數必然
  相同，以前那一發永遠沒有自己的分數、ref 也綁不上 id（VCP-038，#28）。
- `submit status` 的 `foreign=` 改成數到達裡的 foreign（不含其實是自己上傳的那些）。

### Fixed
- backup manifest 與 `backup verify` 的一致性層以檔名去重：一個 run 登記 `fold-0/model.pt` …
  `fold-4/model.pt` 時只留最後一個，其餘靜默消失、VERDICT 仍 OK。現在以路徑為身分（VCP-035，#24）。
- Kaggle kernel 上傳永遠 `WARN confirmed=false`：CLI 2.2.4 對 code submission 只印伺服器的 message，
  沒有成功字樣也不印 ref。現在 CLI 印了 `Submission ref:` 就採用，否則回讀提交列表：description 以
  這個 id 開頭、平台時間落在「CLI 開始前 2 分鐘到回來後 2 分鐘」的恰好一筆 → 確認並記 ref；回讀永不讓
  上傳失敗（VCP-037，#27）。
- Kaggle CLI 2.2.4 在檔案上傳送出前失敗時仍回 0、只說 `Could not submit to competition`：以前寫下一筆
  `uploaded` 列（WARN），現在是 FAIL `upload_failed:`、不寫列（#27）。
- Kaggle CLI 2.2.4 對還沒有任何 submission 的比賽印純文字 `No submissions found`：`sync` 以前 FAIL
  `platform_response: not JSON`，現在當空列表（#27）。
- 同一發被 `uploaded` 與 `foreign` 各算一次配額：台帳還不認得某一發時 `sync` 會記成 foreign，之後
  id 認領同一個 ref 也不會抵銷。`arrivals()` 現在排除其實是自己上傳的 foreign ref——`uploaded` 自帶
  那個 ref，或 `scored` 把它綁到某個 id、且與那個 id 的一發上傳相差不到 10 分鐘（最近的先配、一發只
  吸收一個）。配額、榜面現任、`final` 的 `needs_reupload` 與 `report` 一起修正（VCP-038 第 1 段，#28）。

### Upgrade notes
- 既有台帳升級後第一次 `sync`，會替過去「同分重傳」的每一發補一列 `scored`，`scored=` 一次性變大；
  之後照常冪等。
- 多折 run 之後的 `train upload` 會用新名稱上傳其餘幾折；已在遠端的純檔名副本留在原處、照舊算數。

### Not in this release
- VCP-038 第 2–4 段（上傳前先讀平台、台帳位置可設定、多寫入者拓樸與 `merge=union`）、VCP-040 + 042、
  VCP-041（稽核 Wave 1c）：先寫 spec。
- 已知的既有問題：同一個 id 的幾發分數不同時，`sync` 每次都會重寫一輪 `scored` 列（與 id 最新一列
  比較）；修它要一併重想 `latest_score` 的語意。同 id 重傳要 `--force` 的護欄（呼應 VCP-014）仍待辦。

## [0.9.1] - 2026-09-24

vcp 的 skill 變成可在任何專案使用的 Claude Code plugin，並帶上 0.9.0 之後合併的 SQLite gaps 修正（PR #21）；
tag `v0.9.1` 打在 PR 的合併 commit 上。PATCH 的理由：CLI 命令、VERDICT 欄位、exit code、`reason=`
字彙與產物 / 台帳內容都沒變；改的是衍生索引的 metadata 與打包。

### Added
- Claude Code plugin `vcp`：`.claude/` 是 plugin 根（`.claude/.claude-plugin/plugin.json`，skill 就是現有的
  `.claude/skills/`，不複製），repo 根的 `.claude-plugin/marketplace.json` 是 marketplace
  `vision-contest-pipeline`。在別的專案以 `/vcp:<skill>` 呼叫（例如 `/vcp:vcp-orientation`）。安裝：
  `claude plugin marketplace add <本機 checkout 或 eric20041027/Vision-contest-pipeline>`，再
  `claude plugin install vcp@vision-contest-pipeline`；本機 marketplace 原地載入，`git pull` 後下一個
  session 就是新版 skill。
- `tests/unit/test_skills_plugin.py`：plugin 版本 = `__version__`、marketplace 指向的根確實有 skill、每個
  skill 的 `name` 等於目錄名且 description 是觸發句、`.agents/skills` 與 `.claude/skills` 逐位元組相同
  （以前只靠人記得 `cp -r`）。

### Fixed
- SQLite provenance 索引把 canonical graph 的 gaps 存進 metadata，`verify-index` 能逐項比對（PR #21）。
  **升級注意**：0.9.0 以前建的 SQLite 索引在 0.9.1 讀取時會 FAIL
  `mismatch: graph_gaps metadata; rebuild required`，每個 data root 要 `vcp provenance rebuild` 一次
  （RSNA 規模約 3 分鐘）；重建後的索引舊版 vcp 仍讀得動。PostgreSQL 後端不受影響。

## [0.9.0] - 2026-09-23

把 provenance 索引畫成圖；tag `v0.9.0` 打在 PR 的合併 commit 上。MINOR 的理由：新增 CLI 命令
`vcp provenance graph`，連同它的 VERDICT 欄位與 `reason=` 字彙（`unsupported_format:`、
`out_in_data_root:`、`out_not_absolute:`、`exists:`、`not_a_file:`、`unsupported_detail:`、
`scope_conflict:`）。沒有任何
產物或台帳欄位的語意改變，索引 schema 不變。

### Added
- `vcp provenance graph --out FILE [--dataset D | --entity type:id] [--head D] [--detail overview|full]`：
  把 provenance 索引（SQLite 或 `--backend postgresql`）畫成 Mermaid 圖，副檔名決定格式——`.html`
  （瀏覽器直接開；Mermaid 11.17.2 從 jsDelivr 載入、以 SRI 驗證）、`.md`（GitHub 會渲染）、`.mmd`。
  只讀索引、只寫 `--out`：`--out` 不能落在 data root，也只覆寫檔頭帶標記的舊圖。`overview` 把 reading
  摺進 run → judgement 的箭頭，收據 / export / 解碼快取 / source audit / diff / backup 變成 run 的
  provenance 等級、粗框與改版箭頭的標籤，比賽自訂的 artifact kind 每種併成一個帶計數的節點；節點取
  相對各現行 head 最差的狀態（或 `--head` 指定）。範圍內有 BROKEN / REVIEW、或 `.md` / `.mmd` 超過
  Mermaid 預設上限時 WARN；`--json` 的 result 是摺好的節點與邊。vcp 自己加在節點與邊上的文字一律
  ASCII；索引裡沒有任何 dataset 時，BROKEN 仍沿著邊傳給下游。
- `vcp.provenance.render`（範圍、摺疊、狀態合併，純函式）與 `vcp.provenance.render_mermaid`（Mermaid
  文字、三種檔案、輸出路徑護欄、原子換寫）。
- skill `vcp-provenance-graph`（`.claude/skills/`，鏡射 `.agents/skills/`）：找比賽的 data / configs
  root、確認索引、畫圖、交付、怎麼讀顏色與往下追；路由表、`docs/guides/AGENT_SKILLS.md` 與 README 的
  時機表各加一列。

### Fixed
- 所有命令：輸出行含終端機 code page 編不出的字元時（例如管線化的 Windows stdout 是 cp950、run id 是
  簡體字），改印 ASCII 跳脫，`--json` 改印 ASCII 跳脫的同一份 JSON；以前會在工作做完後丟出
  `UnicodeEncodeError`，VERDICT 印不出來（`vcp provenance stale` 也會）。

### Evidence
- RSNA Knee 的真實索引（217 個實體、347 條邊）以 overview 畫成 63 個節點、69 條邊，`.html` 在瀏覽器
  由 Mermaid 11.17.2 完整渲染（9 個 dataset 框、0 個渲染錯誤）；`.md` 約 10 KB，在 GitHub 的上限內。

## [0.8.1] - 2026-09-21

PostgreSQL adaptive provenance 的五份 live 證據落地後、RSNA 訓練開跑前的 PATCH release；tag `v0.8.1`
打在 PR 的合併 commit 上。PATCH 的理由：沒有任何產物／台帳欄位的語意或 CLI 契約改變（命令、VERDICT
欄位、exit code、`reason=` 字彙、登記項都不動）。

### Added
- `python -m vcp` 可用（`src/vcp/__main__.py`），與 `vcp` 入口同一個 CLI。
- 可執行的入門範例 `examples/quickstart.py`（CI 會跑）；MIT 授權與開源專案規格檔（CONTRIBUTING、
  CODE_OF_CONDUCT、SECURITY、issue / PR 模板、CI 在 ubuntu + windows）。

### Changed
- canonical graph replay 改為串流（`open_dataset_diff`：先整檔驗證、再逐筆重放，兩遍 SHA-256 互驗）；
  `load_dataset_diff` 的 API、錯誤型別與訊息不變，exact parity 不變。
- 正式 adaptive 矩陣的 entity scales 由 1K/10K/100K/1M 縮為 1K/10K/100K（`workloads.SCALES`；
  `production_benchmark.py` 另用 `PRODUCTION_SCALES` 保留 1M）；裁決在 Plan 12 後記 §1。
- README 改為開源門面（英文主檔 + `README.zh-TW.md`），完整命令表移到 `docs/reference/cli.md`。

### Fixed
- standalone access receipt id 的 nonce 由 16 bit 加寬到 64 bit：同一秒內建立多張收據時不再撞號；
  id 形狀 `<purpose>-<dataset>-<plan>-<stamp>-<nonce>` 不變，舊 id 仍可讀。
- `evaluate_adaptive.py` 的 strict 環境模型接受 `runtime_environment()` 新增的 `system_release` /
  `system_version`；契約測試直接以真的 `runtime_environment()` 輸出驗模型。
- CLI `--help` 測試在 `GITHUB_ACTIONS` 下強制關閉 typer 的色彩與樣式。

### Evidence（不改程式碼，記在 `docs/benchmarks/postgres-provenance-v1.md`）
- 正式 calibration v2（policy `postgres-adaptive-v1-9f4e58346529`）、six-method v1（648 列、parity
  648/648）、held-out v1（aggregate gate PASS 1.018 / 1.017；every-scenario diagnostic 在 1K FAIL）、
  real RSNA v1（18 列、parity 18/18）；acceptance 表自 2026-09-20 起沒有 Absent 格。十項總結在
  `postgres-provenance-report-v1.md`，課程簡報素材在 `postgres-provenance-course-brief-v1.md`。
- 已知限制（不是 0.8.1 修的）：`auto` 的信心帶是絕對毫秒，小圖與接近全量變更的 transition 會落入 FULL
  （操作指南建議這兩種情況直接 `--strategy incremental`）；1M 未量。

## [0.8.0] - 2026-09-13

PostgreSQL Adaptive Provenance；tag `v0.8.0` 打在 PR 的合併 commit 上。MINOR 的理由：八個
`vcp provenance` 命令新增 backend/service CLI 契約，`ingest` 新增 strategy/policy 契約，並新增
PostgreSQL schema、maintenance decision 與 immutable policy artifact 內容。

### Added
- optional `postgres` extra 與 lazy Psycopg 載入；base install 和未帶 `--backend` 的流程維持 SQLite。
- noncanonical PostgreSQL v1 normalized index，包含 transactional advisory lock、atomic generation
  publication、full/incremental/NO_OP maintenance、canonical parity verification 與安全去敏錯誤。
- deterministic `incremental|full|auto` selector、safe FULL fallback、immutable calibration policy artifact
  驗證與 decision telemetry。
- localhost-only PostgreSQL 17.11 Compose harness、opt-in integration cases（`-m postgres`，未配置 service
  即 skip）、six-method benchmark、calibration-only fitter 與 frozen held-out evaluator。

### Changed
- `vcp provenance rebuild|sync|ingest|impact|stale|explain|status|verify-index` 接受
  `--backend sqlite|postgresql` 與 `--pg-service`；`ingest` 另接受 `--strategy` 與 `--policy`。
- package version 升為 `0.8.0`；README、AGENTS、操作指南、benchmark evidence boundary 與
  handoff 同步更新。

### Evidence boundary
- 2026-09-14 起本機有原生 PostgreSQL 17.11（非 Docker）：live integration v3 PASS 51/51
  （`docs/benchmarks/postgres-provenance-integration-v3.json`）；未配置 service 時 integration cases 仍是
  skipped，不是 pass。
- 沒有 large-scale、calibration、held-out、policy ID/hash 或 RSNA six-method 結果：calibration v1 與 1M
  memory gate v2–v4 都被 RAM 護欄中止，證據與下一步在 `docs/benchmarks/postgres-provenance-v1.md`；不得從
  offline doubles、SQLite smoke 或方法文件推導效能結論。

## [0.7.0] - 2026-09-13

Dataset Evolution 與 Incremental Impact Provenance。MINOR 的理由：新增 `dataset_diff` canonical
artifact、`vcp data diff` 與 `vcp provenance` CLI 契約、status/reason 字彙及衍生 SQLite schema。

### Added
- `SampleChange` strict event、deterministic ID、ADDED/REMOVED/MODIFIED/no-op summary、通用
  field-domain/effect policy 與外部 plugin registry。
- verified immutable `dataset_diff` artifact；兩端 samples/source-audit identity pin、stable order、
  fallback provenance grade、commit-last manifest。
- canonical full-replay graph與 `VALID|STALE|REVIEW|BROKEN` impact semantics，涵蓋 dataset、changed
  sample version、split、export pin、materialized cache、run/access receipt/prediction、append-only
  judgement event、fusion、artifact supersession、submission、backup。
- disposable WAL SQLite index、transactional idempotent diff ingest、canonical append sync、dirty closure、
  prefix/manifest checkpoint、atomic verified rebuild與 full parity verifier。
- CLI `data diff`、`provenance rebuild|sync|ingest|impact|stale|explain|status|verify-index`。
- real metadata-copy validation、固定 seed 1k/10k/100k/1M algorithm microbenchmark，以及直接走
  production schema / `ProvenanceIndex.ingest_diff()` 的正式 benchmark runner/result。

### Changed
- package version升為 `0.7.0`；README、AGENTS與 handover 補上 storage authority、repair、benchmark。

## [0.6.0] - 2026-09-13

稽核 **Wave 1b-2**：來源稽核與選取列存取——VCP-002（大型來源每個 job 都整檔 hash，與 train-only 列存取衝突）。MINOR 的理由：新產物 kind `source_audit`、收據與 `run.yaml` / `train.yaml` 的 `AccessRef` 多 `identity` / `source_audit`、`import` / `validate` / `measure` / `export` / `stage` / `train run` 的新 VERDICT 欄位與 WARN 字彙 `source_audit=missing`、備份角色 `source_audit`。

### Added
- **`source_audit` 產物**（`vcp.data.source_audit`）：`vcp data import` / `validate` 結束時一趟讀 `samples.jsonl`，寫 `audit.json`（`samples_hash`、大小、行數）與 `index.jsonl`（每列 `sample_id` / offset / length / 該列 bytes 的 sha256），id `src-<dataset>-<samples_hash 前 16 碼>`，同內容 `store.reuse` 不重算；VERDICT `source_audit=` `source_audit_state=created|reused`。
- **存取器走稽核**：`DatasetAccess.open` 有稽核就不再掃 `samples.jsonl`，只 seek 授權的列；每列先比稽核的 sha 再比 `sample_id` 再解析（同長度篡改也會 `mismatch:`）；稽核壞掉 `mismatch:` FAIL；缺席退回整檔 hash。收據多 `identity: source_audit|full_hash`、`source_audit`、`source_audit_sha256`；`AccessRef` 多 `identity` / `source_audit`；走稽核時收據產物的 `inputs` 列稽核的 `manifest.json`。
- **消費者**：`vcp train run` 任一收據退回整檔 hash → WARN `source_audit=missing`；`vcp eval measure` / `vcp data export` 印 `identity=` 並在退回時 WARN `source_audit=missing`（VERDICT 欄位）；`vcp submit stage` 印 `identity=`。
- 備份證據圖收收據背後的稽核（角色 `source_audit`，tier 2）；回歸門檻多一列 `wave 1b-2 (VCP-002)`；真資料唯讀整合測試。

### Changed
- `_LINE` / `peek_sample_id` 移到 `vcp.data.source_audit`；`index_samples` 介面不變。
- README、AGENTS.md / CLAUDE.md、交接文件、RSNA RUNBOOK；spec §15 補充決定。

## [0.5.0] - 2026-09-12

稽核 **Wave 1b-1**：角色範圍存取與收據——VCP-001（`Dataset.load()` 無法證明 train-only 存取）、VCP-003（access flags 是自我宣告）。MINOR 的理由：新產物 kind `access_receipt`、`run.yaml` / `train.yaml` 的 `access`、三本台帳與 `stage.json` 的 `provenance`、`submit.yaml` 的 `require_provenance`、新 VERDICT 欄位與字彙（`denied:`、`contaminated:`、`observed_sealed:`、`provenance_required:`）、`MaterializedReader.dataset` 移除。

### Added
- **`DatasetAccess`**（`vcp.data.access`）：card-only 載入 + 按 plan 角色授權的列讀取；open 時整檔 hash 身分並只 peek 行首 `sample_id` 建索引，未授權的列永不解析；未授權存取 `AccessDeniedError`（`denied:`）並計數；sealed 沿用 unseal 留痕。關閉時（含例外）存取器把 `AccessReceipt` 寫成 `artifacts/access_receipt/<id>/receipt.json`（v0.4.0 的 `ArtifactWriter`），呼叫端只能加 `notes`。
- **收據綁定**：`Session.access()` / `MaterializedReader`（現在是 context manager）在 `vcp train run` 下把收據登記進 `train.yaml`（`access` 事件），`train run` 結束抄進 `run.yaml`；`vcp eval ingest --receipt` 掛外部收據。
- **provenance**（`vcp.measure.provenance`）：`receipt > export > declared` 讀取時算出；`Reading` / `Judgement` / `Staged` / `FinalEntry` 記等級；`vcp eval status` / `report`、`vcp submit status` 印它。
- **強制點**：`measure` 的乾淨基底 = `trained_on ∪ 收據觀測`（點名被讀過的子集 → `contaminated:`）；`judge` 候選或基準讀過主張子集 → `INVALID contaminated:<run>/<subset>`；`submit stage` / `final` 的 `observed_sealed:` 與 `submit.yaml` `require_provenance`（預設 `declared`）；`train run` WARN `observed_beyond_trained_on=` / `receipt_invalid=`。
- `vcp eval status` 多 `provenance_failed=`（算不出 provenance 的 run，WARN；run 仍計入 `runs=`）與每個 run 一行 `provenance=… observed=…`；`vcp submit status` 印每筆提交的 `provenance: <id>=<grade>`（缺 `stage.json` → `-`）。
- 備份證據圖收 run 的收據（角色 `access_receipt`）；`vcp data export` 每次留收據並記進 manifest；回歸門檻多一列；真資料唯讀整合測試。

### Changed
- `Dataset.load_card`、`append_unseal`；`assert_run_matches` 收 card；`train run` 父程序不再解析 `samples.jsonl`。
- `MaterializedReader`：`reader.dataset` 移除（改 `card` / `access` / `sample()`），在 `VCP_RUN_ID` 下必須給 `plan_id` / `subset`。
- 存取器字彙：`roles:`（角色沒對到子集）、`sealed:`（一次多於一個 sealed 子集）為 `ValidationFailed`；`mismatch:`（身分、覆蓋、列在 open 後被改寫）為 `IntegrityError`；`InvariantError` 不再用於資料層的輸入錯誤。
- README、AGENTS.md / CLAUDE.md、交接文件；spec §16 補充決定。

## [0.4.0] - 2026-09-12

稽核（2026-09-11）的 **Wave 1a**：不可變產物層——VCP-005（產物路徑可被覆寫，破壞不可變證據）與 VCP-007（ID、seed、輸出缺少共同 contract）。MINOR 的理由：新命令群 `vcp artifact`、新產物形態 `artifacts/<kind>/<id>/manifest.json` 與 `supersession.jsonl`、新 `reason=` 字彙（`partial:`、`unsafe_path:`、`reserved_name:`、`closed:`、`drift:`、`spec_mismatch:`）。

### Added
- **不可變產物**（`vcp.artifact`）：`ArtifactWriter.create(spec, data_root=…)` 以 `os.mkdir` 獨佔搶 `<data_root>/artifacts/<kind>/<id>/`，`spec.json` 記 open 時的宣告，每個檔經 `write_once`，`manifest.json` 最後寫 = commit 點（沒有它就不是產物）；例外離開留半途目錄與經 redact 的 `failure.json`；writer 不刪任何東西。`ArtifactSpec.id_pattern` 的具名群組必須等於同名欄位（RSNA「id 說 s42、CLI 收 seed 43」在 open 就擋）；`inputs` 在 open 雜湊、commit 重驗（`drift:`）。`store.reuse` 要完整 spec 逐欄相等（`notes` 除外）；`supersedes` 在 open 查舊產物存在且已 commit、commit 驗逐檔 sha 並記舊 manifest sha、之後 append `supersession.jsonl`；`lineage` / `head` 允許分叉但 WARN；`verify` 四項（mismatch / missing / extra / unlinked）；`relink` 補台帳缺列；`clean` 只移除超過寬限期的半途目錄與 `.tmp`。
- **`vcp artifact create|show|verify|lineage|status|relink|clean`**（`cmd=artifact.<name>`；失敗時保留 `kind=` / `id=`）。
- **`vcp.core.atomic`**：`write_once` / `write_once_text` / `write_once_stream`（同目錄 `.<name>.<nonce>.tmp` → fsync → 目標不存在才 `os.replace`；不是跨程序鎖）。`core/paths.py` 新增 `artifacts_root` / `artifact_dir`，`check_relative_path` 從備份層搬來；`core/config.py` 新增 `dump_yaml_text`。
- Release 回歸門檻多一列（`wave 1a (VCP-005, VCP-007)`）；真資料整合測試 `tests/integration/test_artifact_status.py`（唯讀）。
- `vcp artifact verify` 重讀 `supersedes_sha256` 所指的舊產物 `manifest.json`（不在 → `missing` 多 `<old>/manifest.json`，sha 不符 → `mismatch` 多 `<old>/manifest.json`），並比對台帳列的 `supersedes_id` / `supersedes_sha256` 是否與 manifest 相符（不符 → `mismatch` 多 `supersession.jsonl`）：沒有這一步，重寫根產物的 `manifest.json` 對根與接替者兩邊的 `verify` 都會回報乾淨（VCP-005 最終審查 Important #1）。
- `ArtifactWriter` 每次寫入 / `commit()` 前確認自己搶下的目錄還在（被 `vcp artifact clean` 移走 → `not_found: … removed while the job was open`）；例外離開時若目錄已不在就不再寫 `failure.json`（否則會把目錄復活成沒有 `spec.json` 的外來目錄，任何命令都不能再清或建）。`vcp artifact create` 在搶 id 前先驗每個 `--file` 的檔名（`unsafe_path:` / `reserved_name:`）與是否重複（`exists: --file … given twice`），避免留下卡住 id 的半途目錄（最終審查 Important #2 與 minor）。

### Changed
- vcp 自己的四個寫一次檔——split plan（`save_plan`）、預登記 yaml（`create_prereg`）、融合配方（`save_recipe`）、backup manifest（`write_manifest`）——改經 `write_once_text`；訊息、例外類型、`fields` 與寫出的位元組不變。
- README、AGENTS.md / CLAUDE.md、交接文件；spec §16 補充決定。

## [0.3.0] - 2026-09-11

稽核（2026-09-11，VCP-001..034）的 **Wave 0**：兩個已寫好但未進 main 的正確性修正、既有預登記的稽核、release 回歸門檻。MINOR 的理由：台帳的 `foreign` 列語意改變（同 ref 可多筆快照）、`sync` 的 VERDICT 多 `refreshed=`、預登記錯誤的 `reason=` 字彙與 `prereg=` 欄位改變。

### Fixed
- **預登記綁定第一筆 log 列**（measure，VCP-008，原 Codex commit d193113）：`load_prereg` 只信任 bytes 仍 hash 到 `prereg.log.jsonl` 該 id 第一筆列的 yaml——沒有列 → `ValidationFailed("not_found: … never registered")`，hash 變了 → `IntegrityError("mismatch: …")`，兩者 `fields={"prereg": id}`。登記後改 `t_min` / `min_bases` / claim 再借用早先時戳的「事後預登記」從此不可能。judge、提交層 gate、備份層 `judgement:` 走法都經它，所以一份被竄改的預登記讓三者一起 FAIL。既有 `configs/datasets/rsna-knee/prereg/` 三份 yaml 對第一筆 log 列 **3/3 相符**（不改歷史）。
- **foreign submission 的狀態刷新**（submit，VCP-009，原 Codex commit d881a1d）：同一 `platform_ref` 可有多筆 `foreign` 快照，`sync` 在狀態或分數改變時 append（PENDING → COMPLETE / ERROR、COMPLETE 分數修正），`arrivals()` 每個 ref 只取最新，quota 與 `status` 的 `foreign=` 每個 ref 算一次；同頁重跑零新列。原問題：PENDING 時記下 ref 後，同 ref 的 COMPLETE/分數因「ref 已知」被跳過，台帳永遠沒有分數。

### Added
- `SyncResult.refreshed` 與 `vcp submit sync` 的 VERDICT / `--json` `refreshed=`（已知 ref 的新快照數；不觸發 WARN）。
- **Release 回歸門檻** `tests/unit/test_regression_gate.py`：稽核 §11 點名的六個修正（8c6b5c4 台帳快照與路徑安全、883da62 備份端到端與隱私掃描、d9b2331 CLI 失敗身分、7c31c3d 遺失 fuse.json 的完整重建、12a9cd4 事件單一來源與上傳檢查順序、6a4cc58 重複表頭 / 巢狀配對 / 最新判決）加 Wave 0 兩項，各對應其測試函式；刪掉或改名任一個測試即紅。
- 狀態序列測試：PENDING → ERROR、COMPLETE 分數修正、平台無 `ref` 的列、同頁重複 / 同時間兩個 ref；端到端多一次「隊友的發轉 COMPLETE」。

### Changed
- 量測 spec §17、提交治理 spec §17-26、README `sync` 列。

## [0.2.0] - 2026-09-11

第一個有 tag 的版本。內容 = 六個子專案（資料、量測、融合、訓練、提交治理、備份審計）+ 各層後記的 hygiene 處置（Plan 6c、7c、Hygiene A/B/C、cli context、fuse 遺失紀錄）+ RSNA Knee 基準流程（`projects/rsna-knee/`）+ 操作與交接指南。

### Added
- **建置身分**（core）：`vcp.core.build`——`probe_build` / `build_info` / `build_string` / `parse_build_string` / `git_head`。只有 git 真的追蹤 `__init__.py` 的目錄才算 checkout；裝進別人 repo 內 venv 的 wheel 不會借用那個 repo 的 commit。
- **單一版本來源**：`pyproject.toml` 改 `dynamic = ["version"]`，以 `[tool.hatch.version]` 讀 `src/vcp/__init__.py`。
- 本檔與版本規則；`tests/unit/test_package.py` 的三方一致性測試。

### Changed
- **產物的 `vcp_version`**（fuse、submit、train、backup）：`fuse.json`、`stage.json`、訓練環境快照、backup manifest 從此記 build string 而非裸版本號。欄位型別不變，`0.1.0` 時期的產物照讀。
- **`vcp version`**：印 build string；VERDICT 帶 `version= build=` 與（從 checkout 執行時）`commit= dirty=`；`--json` 給 `version` / `build` / `commit` / `dirty`。
- 訓練層 `git_info()` 改為 `vcp.core.build.git_head` 的薄包裝，行為不變。

## [0.1.0] - 未發版

從第一個 commit（`4d6ed00`，2026-09-02）到 `03aecc3`（2026-09-07）共 240 個 commit 都宣告 `0.1.0`，沒有 tag，`__version__` 從未改過。這段期間寫出的產物——含 RSNA Knee 的 backup manifest、`stage.json`、`fuse.json` 與訓練環境快照——裡的 `"vcp_version": "0.1.0"` **不能回推到單一 commit**。要定位它們只有兩條路：產物自己的時戳對照 `git log`，或訓練環境快照另記的 `git.commit`（只有那一種產物有）。這些產物不可改寫；本註記是它們唯一的解析說明。
