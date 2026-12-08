# MLverify 1.0 後記

設計：`docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md`。每個工作流一節，記執行期的裁決、結果與開放待辦。

## W1 Python 版本

### 各版本的全套測試結果

修正前（第一輪；數字由 log 的進度列計數，`-q` 重複使 pytest 不印摘要列）：

| 版本 | passed | skipped | failed | 備註 |
|---|---|---|---|---|
| 3.12（`.venv`，基準） | 3833 | 97 | 0 | before the fixes |
| 3.11（`--isolated`） | 3831 | 97 | 2 | before the fixes |
| 3.13（`--isolated`） | 3832 | 97 | 1 | before the fixes |
| 3.14（`--isolated`） | 3832 | 97 | 1 | before the fixes |

修正後（2026-11-20，commit `4697278`；四個版本同時跑，數字取自 pytest 的摘要列）：

| 版本 | passed | skipped | failed | 備註 |
|---|---|---|---|---|
| 3.12（`.venv`） | 3833 | 97 | 0 | 18 分 47 秒 |
| 3.11（`--isolated`） | 3833 | 97 | 0 | 18 分 33 秒 |
| 3.13（`--isolated`） | 3833 | 97 | 0 | 18 分 43 秒 |
| 3.14（`--isolated`） | 3833 | 97 | 0 | 20 分 04 秒 |

最終審查的修正之後（commit `63e8600`）再跑一次：四個版本都是 3834 passed、98 skipped、0 failed（多出的一個 skip 是只在非 Windows 跑的 junction 測試）。

都在 Windows 上跑。Linux 上的結果要等 2026-12-07 之後 push、CI 跑過才有。

### 相依套件的標記

無。`uv lock` 一次解開；核心與選用相依都不需要環境標記。lock 只多了 `tomli`（3.11 的條件相依），`numpy` 與 `scipy` 為了涵蓋 3.11 多解出一組較低版本（numpy 2.4.6、scipy 1.17.1），3.12 以上仍用原版本。

### 為了其他版本修了什麼

- `fix(provenance): resolve --out as given`：`prepare_output` 把已是 `Path` 的 `out` 又複製一次再 `resolve()`；3.11 的 pathlib 複製會把 `\?\C:...` 的筆誤重新解析成相對於 cwd 的絕對路徑，`out_not_absolute` 因此不觸發。改成不複製。位置：`src/vcp/provenance/render_mermaid.py`；測試是既有的 `test_a_path_that_resolves_drive_relative_is_refused`（3.11 紅、修後綠）。
- `test(provenance): keep the environment key test off the running Python`：`_Environment` 把 `python_version` 釘在 3.12（發表證據的校準直譯器），測試卻用實際 `runtime_environment()` 的版本。測試改為只換掉 `python_version`，仍檢查其餘鍵與鍵集合。位置：`tests/unit/provenance/test_adaptive_evaluation.py`。

### 最終審查後的裁決

- junction 的 3.11 路徑改成讀目錄項目自己帶的快取資料（`entry.stat(follow_symlinks=False).st_reparse_tag`），跟 3.12 以上的 `DirEntry.is_junction()` 讀的是同一份，不多一次系統呼叫，也不會有「讀不動」的情況。原本的做法（`os.lstat`，讀不動就當成連結）會讓 3.11 與 3.12 在讀取失敗時記下不同的東西。計畫的 Review Focus 第 2 點因此不再適用。
- `junction_by_reparse_tag` 已刪除：它只是為了讓 3.11 路徑在 3.12 的開發機上測得到，現在由 `paths._ENTRY_HAS_IS_JUNCTION` 這個開關做到。
- CI 的 Python 版本改由 job 層級的 `UV_PYTHON` 決定，三個 uv 指令不再各自帶 `--python`。少了旗標的指令會安靜地改用 `.python-version` 的 3.12，名字叫 `py3.11` 的 job 會在跑 3.12 的情況下變綠。

### push 之後 CI 找到的（2026-12-07）

PR #74 是這條分支第一次在 Linux 上跑，也是第一次用 runner 自己的 Python 跑。九個檢查裡七個綠（`Lint and format`、`postgres`、ubuntu 的 3.11 / 3.12 / 3.13、windows 的 3.11 / 3.12），兩個 3.14 的 job 各有一個原因。3.11–3.13 是 uv 下載的 Python；3.14 在兩個 runner 上都是機器本來就有的（ubuntu 是系統的 3.14.4，windows 是 toolcache 的 3.14.10），`uv` 找到就直接用。

**`Tests (ubuntu-latest, py3.14)`：7 個測試失敗，全是 import 追蹤**（`tests/unit/train/test_run_code.py` 六個、`tests/unit/backup/test_evidence_code.py` 一個），每個都多算到一個 `outside` 的模組。

- 原因：Debian / Ubuntu 的 `/usr/lib/python3.14/sitecustomize.py` 是連到 `/etc/python3.14/sitecustomize.py` 的 symlink，每個直譯器啟動時都會 import 它。分類先把連結解開，解開後的路徑不在任何 stdlib 或 site 目錄裡，就成了 `outside`。
- 這不只是測試的問題：在 Debian / Ubuntu 的系統 Python（含從它建的 venv）上，每個 trace 都是 `incomplete`，`code=traced` 到不了，帶 `code_snapshot.*` 輸入的 `ArtifactWriter` 會在 commit 時 `code_outside:`。0.18.0 就有；之前的 CI 只跑 uv 下載的 3.12，所以沒遇到。
- 修正：檔案的位置仍以連結解開之後為準。解開後不屬於 stdlib 或 site 時，再看這個檔自己的名字是不是放在 stdlib 目錄裡（目錄照樣解開連結，只有檔名這最後一層不解），是的話算 `stdlib`。兩個 commit：`fix(code): count a file the standard library holds as a link as stdlib`，與審查後收窄的 `fix(code): keep the stdlib link exception to the file's own name`。位置：`src/vcp/code/trace.py` 的 `_Classifier.classify` 與 `_stdlib_holds`；`vcp.code.process`（產物 job 的檢查）用的是同一個函式。
- 裁決 1：例外只給「放在 stdlib 目錄裡、檔名本身是連結」的檔。stdlib 裡連結的目錄、site-packages 裡的任何連結，都照連到的地方算。能在 stdlib 目錄裡放一個連結檔的人本來就能放真的檔案，兩者在紀錄裡都只由直譯器的版本與路徑代表，例外沒有放寬什麼。連結的目錄與 site-packages 裡的連結常是開發中的程式碼（把專案連進去讓它可以 import、`flit install --symlink`），其實在別處、隨時會改，算成 `stdlib` 或 `distribution` 會少報一個缺口。錯了的代價見開放待辦的 symlink 模式一條。
- 裁決 2：順序不變。連結解開後落在某個有快照的 root 裡的檔，仍是那個 root 的（會被雜湊），即使 stdlib 目錄裡有它的名字。
- 測試（`tests/unit/code/test_code_trace.py`）：`test_a_file_the_standard_library_holds_as_a_link_is_stdlib`（修正前在 Linux 上紅）、`test_a_linked_directory_in_the_standard_library_is_where_it_leads` 與 `test_a_linked_standard_library_directory_still_holds_its_links`（收窄前紅）、`test_a_stdlib_link_into_a_root_is_the_roots_file`（順序的護欄，前後都綠）。四個都要建 symlink，這台 Windows 開發機沒有那個權限，會 skip；Linux 與 CI 的 Windows runner 會跑。
- 重現：本機 WSL 是同一版 Ubuntu（26.04）、同一個系統 Python（3.14.4），裝 uv 0.12.6 之後出現同樣的 7 個失敗，trace 列出的 `outside` 正是 `/etc/python3.14/sitecustomize.py`。

**`Tests (windows-latest, py3.14)`：1 個測試失敗**，`tests/unit/provenance/test_render_mermaid.py::test_a_path_that_resolves_drive_relative_is_refused`（`DID NOT RAISE`）。

- 原因：CPython 3.14.8 改了 `ntpath.realpath`（gh-102475；3.13 的維護分支與 3.15 也有）。`provenance graph --out \?\C:\…\graph.html`（長路徑前綴少打一個反斜線）以前解析成 drive-relative 的 `C:…\graph.html`，`out_not_absolute:` 靠這一點擋下它；現在解析成 `D:\?\C:\…\graph.html`，是絕對路徑，檢查就過了，命令要到寫檔時才以 ABORT（`OSError: [WinError 123]`）結束。runner 是 3.14.10，開發機是 3.14.7。
- 修正（`fix(provenance): refuse a mistyped --out prefix on every Python`）：解析後的 Windows 路徑在 anchor 之後還有帶冒號的一段（路徑中間又出現一個磁碟機）時，一樣以 `out_not_absolute:` 拒絕。Windows 上沒有檔案或目錄能叫那種名字，所以擋不到合法的路徑：`C:graph.html`、UNC、寫對的 `\\?\C:\…` 都照舊。位置：`src/vcp/provenance/render_mermaid.py` 的 `_drive_inside` 與 `prepare_output`。
- 裁決 3：沿用 `out_not_absolute:`，不加新的 reason 字。對使用者是同一個錯（`--out` 不是一般的絕對路徑）、同一個處置（給一般的絕對路徑）。要避免的是同一個輸入因為 Python 的 patch 版本不同而一下 FAIL、一下 ABORT。
- 測試：既有的測試不動，它看到的是正在跑的那個 Python 的行為（3.14.7 以前走舊路，3.14.8 起走新路）。新增 `test_a_mistyped_prefix_is_refused_whatever_python_resolves_it_to`（兩種解析結果都餵進去，任何 Windows 的 Python 都跑兩條路）與 `test_a_drive_behind_the_anchor_is_seen_in_windows_paths_only`（用 `PureWindowsPath`，Linux 上也跑）。
- 本機裝不到 3.14.10（uv 0.12.6 的清單只到 3.14.7）。差異是比對 CPython 的 `v3.14.7` 與 `v3.14.10` 兩個 tag 的 `Lib/ntpath.py` 得到的，並把 3.14.10 的 `realpath` 原始碼載進本機的 3.14.7 跑過同一個輸入；真正的 3.14.10 由 CI 驗。

修正之後的測試：

| 環境 | passed | skipped | failed | 備註 |
|---|---|---|---|---|
| WSL（Ubuntu 26.04、系統的 Python 3.14.4、uv 0.12.6），全套含 `--cov`，只修 trace（`61cbec8`） | 3826 | 108 | 0 | 5 分 00 秒，96.26% |
| 同上，三個修正都在（`baed2bd`） | 3829 | 110 | 0 | 5 分 13 秒，96.26% |
| Windows 3.11 與 3.14（`--isolated`），`tests/unit/code`、`test_run_code.py`、`test_evidence_code.py`、`test_render_mermaid.py`、`test_cli_graph.py`（`baed2bd`） | 542 | 10 | 0 | 兩個版本數字相同 |
| Windows 3.11 與 3.14（`--isolated`），碰到 `--out` 檢查的 16 個 provenance 測試檔（`80863db`） | 500 | 0 | 0 | 兩個版本數字相同 |

Windows 的全套沒有在本機重跑，由 CI 的三個 Windows job 驗。

- 審查（code-reviewer，唯讀，範圍 `64c2564..80863db`）：0 Critical、1 Important、3 Minor。Important 是第一版的 stdlib 例外用「名字」比對整條路徑，stdlib 目錄底下若有連結的目錄（把專案連進去讓它可以 import），裡面的模組會被算成 `stdlib`，藏掉真的缺口；已由 `fix(code): keep the stdlib link exception to the file's own name` 收窄（見裁決 1）。Minor：roots 排序的註解補回一行；「stdlib 的連結檔可能連到使用者寫的 hook」是裁決 1 接受的取捨，維持寫在 `cli.md`；`test_a_stdlib_link_into_a_root_is_the_roots_file` 是護欄而不是回歸測試，照舊。收窄之後的版本沒有再送審，由新增的兩個測試釘住。
- `CHANGELOG.md` 的兩行留給 W9 的 release commit（這條分支不動 CHANGELOG）。
- `main` 的必要檢查已在 2026-12-07 換成新的八個名稱（`Lint and format` 與七個 `Tests (<os>, py<版本>)`），其餘保護設定沒有動。

### 推 W4 之前的 Linux 預檢找到的（2026-12-07）

推 `feat/legacy-name-reading` 之前在 WSL 跑全套，`tests/unit/submit/test_sync.py::test_a_score_withdrawn_and_given_back_ends_scored` 失敗一次。重跑的結果：W4 的試算合併 40 次裡失敗 4 次，`main` 當時的程式碼（PR #75 的 head）60 次裡失敗 3 次。所以跟 W3、W4 無關：這兩個測試是 0.14.0 加 `errored` 事件時寫的，被它們碰到的那個比較在那之前就有。GitHub 的 CI 還沒遇過。這個修正是獨立的 PR，從 `main` 開，不在 1.0 的分支串裡。

- 原因：`assign_scores` 在同一筆上傳的兩列結果 `ts` 相同時，留下較早的那一列（`s.ts > assigned[winner].ts`）。`ts` 是毫秒。WSL 的 `/tmp` 在記憶體裡（tmpfs），兩次 `sync` 寫得夠快就落在同一毫秒。三列結果裡後兩列同毫秒、第一列較早時，結果停在第二列：「分數被收回又給回來」停在 `errored`，反方向的 `test_an_error_scored_and_then_withdrawn_again_ends_errored` 停在 `scored`。三列全在同一毫秒時留下的是第一列，這兩個測試反而會過。
- 這不只是測試的問題，但實際遇到的機會很小：要在同一毫秒內替同一筆上傳寫下兩列結果，`status`、`report`、`final` 才會讀到平台已經改掉的那一列。
- 修正（`fix(submit): give a tie on ts to the outcome row written later`）：`>` 改成 `>=`，`ts` 相同時 `scores` 裡排後面的那一列贏。台帳把自己的列照檔案順序傳進去，所以是後寫的贏。位置：`src/vcp/submit/ledger.py` 的 `assign_scores`。
- 裁決 4：`ts` 相同時照台帳順序，後寫的贏。台帳只增不改，後面那一列是後來才知道的事；`latest_score` 對同一時刻的更正分數也是這樣處理（spec 2026-09-28 §4.6），`score_for_ref`、`outcome_for_ref` 取的本來就是最後一列。沒有新的 `reason=` 字，沒有欄位變動，是 PATCH 等級的修正。
- 測試：`tests/unit/submit/test_report.py::test_assign_scores_gives_a_tie_on_ts_to_the_row_given_later`（直接給兩列 `ts` 相同的結果，兩種順序都試）與 `tests/unit/submit/test_sync.py::test_results_written_in_the_same_millisecond_end_on_the_last_one`（把 `sync` 的 `stamp` 固定住，先有分數、再被收回）。兩個在修正前都紅，都不看時鐘。

修正之後的測試（`ab7269a`）：

| 環境 | passed | skipped | failed | 備註 |
|---|---|---|---|---|
| WSL（Ubuntu 26.04、系統的 Python 3.14.4、uv 0.12.6），全套含 `--cov` | 3989 | 110 | 0 | 4 分 51 秒，96.31% |
| 同上，原本會失敗的兩個測試加新的一個，連跑 80 次 | 每次 3 | 0 | 0 | 修正前是 100 次裡 7 次失敗 |
| Windows 3.11（`--isolated`），`tests/unit/submit`、`tests/unit/gates`、`tests/unit/test_cli_next.py` | 658 | 0 | 0 | 2 分 34 秒 |

Windows 的全套沒有在本機重跑，由 CI 的三個 Windows job 驗。

- 審查（code-reviewer，唯讀，範圍 `ab7269a`）：0 Critical、0 Important。Minor：docstring 把「`scores` 是台帳順序」寫成事實，函式自己驗不了，也拿 `latest_score` 來比，但那邊比的是 `at` 不是 `ts`；已由 `docs(submit): say whose order breaks the tie in assign_scores` 改成只說函式做的事與台帳傳進來的順序。審查也確認 `src/` 裡每個呼叫端傳的都是台帳順序（只有 `SubmissionLedger.assigned_outcomes` 直接呼叫），`sync.py` 的四個 `stamp()` 都不帶參數，所以測試裡的替換是完整的。
- 審查列出、這次沒有動的同類位置：`SubmissionLedger.latest_outcome` 用 `max` 挑最新的上傳，鍵是 `(at, ts)`，沒有以位置當最後一關，兩筆上傳的 `at` 與 `ts` 都相同時挑到較早的那筆（`latest_score` 有加位置）；`src/vcp/gates/rules_final.py` 的 `_uploaded_since` 用嚴格的 `>` 比 `ts`，跟 `final` 同一毫秒寫下的上傳不算「之後」。兩處都要兩列在同一毫秒才會不同，沒有測試因此失敗，留著。
- `adopt` 合併幾份台帳時照 `ts` 做穩定排序，`ts` 相同的列照來源的順序排；`ts` 相同時誰贏因此跟著合併後的檔案順序走。修正前也是這樣，只是方向相反。
- `CHANGELOG.md` 的一行同樣留給 W9 的 release commit。

### 開放待辦

- `tests/performance/provenance/evaluate_adaptive.py` 的 `_Environment.python_version` 仍限 `3.12.x`。這是「證據只收 3.12 校準」的規則，沒有動；若要接受別的版本的量測列，是另一個決定。
- **push 之後要換 branch protection 的必要檢查。** `main` 的必要檢查綁在 job 名稱上，舊名稱 `Tests (ubuntu-latest)`、`Tests (windows-latest)` 會消失，新名稱是七個 `Tests (<os>, py<版本>)`。push 之後要到 repo 設定把必要檢查換成新名稱，否則 PR 會一直等不存在的檢查。這是 repo 設定的變更，由使用者做或先取得同意。（2026-12-07 已換，見上一節。）
- DICOM 匯入器的 `--opt glob=` 樣式若以 `**` 結尾，3.11、3.12 比對不到檔案而 FAIL，3.13、3.14 會匯入底下所有檔案（`pathlib` 的 `**` 語意在 3.13 改了）。位置 `src/vcp/data/importers/dicom.py:47-53`。這個差異原本就在，現在落在支援範圍內，要決定統一成哪一種。
- 3.11 的環境解出 numpy 2.4.6、scipy 1.17.1，3.12 以上是 2.5.2、1.18.1。兩邊算出的讀數是否逐位元相同沒有量過；只確認過 quickstart 在四個版本上的雜湊、讀數 id 與快照 id 相同。
- `data materialize --workers N` 在 Linux 的 3.14 上會用 forkserver 當預設啟動方式，沒有跑過。
- `UV_LINK_MODE=symlink` 裝的環境裡，site-packages 的每個檔都是連到 uv 快取（`<cache>/archive-v0/…`）的 symlink，解開後不在任何 site 目錄裡，所以每個套件的模組都是 `outside`、trace 永遠 `incomplete`（在 WSL 上用 pyyaml 確認過）。這是 0.18.0 就有的行為，這次沒有動。要不要讓 site 目錄裡的連結也照名字算 `distribution`，等於決定「用連結裝進來的開發中套件」算不算缺口，是另一個決定。
- CI 的 3.14 job 用的是 runner 本來就有的 Python（ubuntu 是系統的，windows 是 toolcache 的），版本跟著 runner image 走，不由 workflow 或 `uv.lock` 決定；3.11–3.13 是 uv 下載的。這次的兩個問題都是因此才找到，所以沒有改成只用 uv 下載的（`UV_PYTHON_PREFERENCE=only-managed`）。代價是 image 一更新，CI 可能在沒有人改程式碼的情況下變紅。要不要兩種都跑，是另一個決定。
- README 寫「需要 Python 3.11 以上」，但 `uv sync` 會依 `.python-version` 使用 3.12。留到重寫 README 的工作流處理。

## W3 next 指令

### 判斷規則的來源

關卡、步驟、輸入的讀法與每道關卡產生哪些待辦，見 `docs/superpowers/plans/2026-11-20-mlverify-1-0-w3-next-command.md` 的「判斷規則」一節。

### 執行期的裁決

- 模組做成套件 `src/vcp/gates/`，不是 spec 寫的單一檔案 `src/vcp/gates.py`：讀取、各道關卡與報告分開，才不會變成一個超大的檔案。
- 加了 `--plugin`（spec 沒有）：比賽自己的 metric 要先登記，`next` 才讀得懂預登記，建議的指令也要帶同一個 `--plugin`。
- 第 4 關裡 `judge` 的待辦排在 `stage` 之前：先有判決才有東西可以 stage。
- 人看的第一行用 ASCII 的 ` | ` 分隔，不用 `·`：繁體中文 Windows 的主控台（cp950）印不出 U+00B7。

整條分支審查之後的修正（F0–F7，2026-11-20）：

- F0 測試的 builder 改寫成真實命令寫下的樣子（`ingest` 的 run 卡帶雜湊過的預測檔、`train run` 的卡沒有預測、`fuse build` 的卡是 `FUSE_FRAMEWORK` 並有 `fuse.json`、讀數帶 run 卡的 sha 與子集樣本數、判決帶它引用的讀數、`final` 一定接一列 `lock`、`verify` 列沒有 `failed`）。原本的判斷規則表照理想化的紀錄寫成，下面的修正都是它與真實命令之間的落差。
- F1 好的 verify = 有 `dest`、沒有 `error`、`vcp.backup.status.local_ok`（drift、bad_stamps、incomplete 都是 0）、`copies` 沒有 missing 與 mismatch、`tier` 不低於那個目的地最新 push 的 tier；建議的 verify 帶 `--tier <push 的 tier>`。**裁決**：不用 `backup status` 的 `passed`（它要求 tier 3），tier 1 的 push 在 tier 1 驗過就算完成，與 brief 一致；`backup status` 仍會把它列成未完整驗證。**裁決**：最新的 push 有 `failed` 時建議再 push 一次（同一個 dest 與 tier），不建議 verify——那個 verify 一定會報缺檔。只有比最新 `final` 晚寫的 manifest 算數。
- F2 台帳鎖住時第 4、5 關不產生 stage 與上傳待辦（鎖住時只有決選選中的 id 能送，照 `assert_unlocked`）；`GateInputs.now` 由 `load_inputs` 以 `stamp()` 填入，過了 `deadline`（`now >= deadline`，照 `assert_before_deadline`）也不產生；`final` 之後解鎖又有新上傳時再建議一次 `final`。**裁決**：台帳鎖住卻沒有 `final`（手動 `submit lock`）時，第 6 關建議 `submit unlock --reason "<why>"`，否則每道關卡都會是 `ok`，`next` 會說「全部完成」。**裁決**：manual 平台的 `record --at` 用的是 `--at` 的時間比 deadline，所以 deadline 之前上傳、之後才記錄其實會被接受；`next` 照 brief 過期就不建議，見開放待辦。
- F3 第 6 關照 `submit final` 的檢查：重用 `vcp.submit.final.sealed_reading`（`params_hash` 是 `TestSide.sealed_params_key`，`sealed_size` 是 P 分給 sealed 子集的樣本數），沒有、過期、不完整都要重量；`errored` 的上傳跳過（`_errored`）；baseline 也要 sealed 讀數、只有 probe 不用；解封指令帶 `metric_params` 的 `--params`；run 卡沒有 sealed 子集的預測時先 ingest。決選待辦是 `submit final --dry-run`、`then` 是真正的 `submit final`。`board_rule: last` 用 `_reupload_target`，重送指令照 `resend_hint` 寫成命令（kaggle 是 `upload --force "final re-send"`，manual 是 `record --at "<YYYY-MM-DD HH:MM>"`；`resend_hint` 本身回的是給人看的句子）。`board_rule: best` 用 `_differing_selection`。**裁決**：brief 說 `selected` 要比最新 `final` 晚才算，沒有照做：`select --record` 記的集合與最新一筆相同時不寫新列，時間條件會讓已經正確的選取永遠關不掉這道關卡；`final` 自己也只比集合不比時間。這三個私有函式（`_errored`、`_reupload_target`、`_differing_selection`）是純函式，直接 import。
- F4 已經是某個主張的 candidate 或 baseline 的 run 不再建議新主張；融合 run 改建議 `fuse ablate --recipe <fuse.json 的 recipe_id> --preregister --metric M --bases E`。**裁決**：加了 `--bases E`（brief 的指令沒有）：`ablate` 預設 `valA,valB`，plan 的 eval 子集叫別的名字時沒有它就會失敗。**裁決**：`ablate` 沒有 `--preregister` 時建的變體（配方 id 是 `variant_id(別的融合配方, 成員)`）不建議，一個成員的配方也不建議（`single_member`）。判決前先確認 baseline 在每個主張的子集上都量過；融合 candidate 只在每個成員都有 component 是它的 PASS 時才 stage（照 `admit` 的 `member_not_admitted`），`fuse.json` 讀不動時不 stage。`load_inputs` 多讀 P 上每個 run 的 `fuse.json`（`GateInputs.fuse_records`）。
- F5 建議 `eval measure --run R` 之前先比對 run 卡與 `vcp.measure.measure.default_subsets`（receipts 需要讀盤，略過）；缺預測的子集改建議 ingest（既有的 run 不帶 `--trained-on`，`ingest` 會拒絕與卡上不同的值）。**裁決**：融合 run 不能 ingest（`fusion_run:`），改建議 `fuse build --run R --subsets S`。量 candidate 與 baseline 都帶主張的 `--params`。「量過」改成「最新一筆讀數是用現在的預測量的」（`vcp.measure.judge._latest` 加上 `_assert_reading_matches_card` 的比對），否則 `eval judge` 會拒絕。PASS 引用的讀數不新鮮（照 `vcp.submit.gate._assert_fresh`）時不 stage，判決待辦先重量（`then` 是 `eval judge`）再重判。
- F6 kernel 的 stage 是 `--kernel <user/notebook> --version <version>`、不帶 `--test-run`，`require_code` 是 `snapshot` 以上時加 `--code <code-snapshot-id>`；`submit init` 加 `--writer <writer>`，why 提醒先匯入測試資料集、kaggle 還要 `--competition`；plan 沒有 sealed 子集時不建議 `submit init`，改建議用新 id 重新 `data split`；稽核建議帶 `--against`。**裁決**：已經有 `submit.yaml`、但它的 `sealed_subset` 不是 P 的 sealed 子集時，stage 也會被拒絕（`sealed_subset:`），同樣改建議新的 plan。`test_every_suggested_command_uses_real_options` 多檢查幾個組合（kernel 不帶 `--test-run`、file 一定帶、`init` 帶 `--writer`、不對融合 run ingest、既有 run 不帶 `--trained-on`、第二次上傳帶 `--force`）。
- 自我審查時多修一處（另一個 commit）：沒有任何 `final` 會排名的上傳時（上傳的都是 probe，或最新上傳都 `errored`），`submit final --dry-run` 會以 `no_sealed_readings:` 拒絕，所以第 6 關不再建議它；最新上傳 `errored` 的 id 改建議重送（kaggle `upload --force "<why again>"`，manual `record`），只有 probe 時沒有待辦。第 6 關的前提隨之改成「有會被排名的上傳，或已經有 `final`」。
- 自我審查時又補一處（另一個 commit）：`eval preregister` 不檢查 baseline run 存在，主張的 baseline 沒有 run 卡也沒有讀數時，判決待辦改建議 ingest 它，而不是一定會被拒絕的 `eval measure`。
- 規則檔分成 `rules_eval.py`（第 1–3 關與共用的指令組合）、`rules_judge.py`（第 4 關的判決）、`rules_submit.py`（stage 與上傳）、`rules_final.py`（決選與備份）；N1 之後 `rules_eval.py` 是 354 行，其餘都在 300 行以內。

修正波重審之後的修正（N1、N2，2026-11-20）：

- N1 融合 run R 缺子集 S 時，照 `fuse.json`（`GateInputs.fuse_records`）的成員順序找第一個在 P 上沒有 S 的預測的成員：它有 run 卡就建議把 S ingest 進它（既有的 run，不帶 `--trained-on`），P 上沒有它的 run 卡就當成新 run ingest（帶 `--trained-on`，`fuse build` 的 `check_members` 載不到它）；why 寫出成員、子集，以及 `fuse build` 在那之後。每個成員都有 S 才建議 `fuse build --subsets S`，否則 `vcp.fuse.build.resolve_subsets` 會以 `member … has no predictions for subset …` 拒絕。第 2、4 關量測前的補預測（`measure_or_ingest`）與第 6 關的 sealed 預測（`_sealed_item`）共用 `predictions_command`，它改回傳（指令, 附註）。**裁決**：成員本身是融合 run 時往下找它自己的成員（`eval ingest` 也會以 `fusion_run:` 拒絕它），帶一個走過的集合防止循環；`fuse.json` 不存在或讀不動時找不到成員，照舊建議 `fuse build`（`<recipe-id>`）。成員以 `fuse.json` 為準：配方寫了不改，`fuse build` 讀的配方成員就是它記下的那些。`test_every_suggested_command_uses_real_options` 多檢查 `fuse build --subsets S` 時每個成員的卡都有 S，並多兩個情境（成員缺 eval 子集、成員缺 sealed 子集時上傳了的融合 run）。
- N2 判決過期只在比對得到時才算：引用的讀數不在讀數台帳，或讀數的 run 在 P 上、與讀數同一個 plan 的 run 卡現在那個子集的預測 sha 不是讀數的 `prediction_sha`（沒有預測也算不同），照 `vcp.submit.gate._assert_fresh`。讀數的 run 在 P 上沒有 run 卡（不見了、讀不動或在別的 plan）時無從比對，記成 unchecked：不建議重判（`eval judge` 載不到那張卡也會失敗），也不 stage（`submit stage` 會在載入卡時失敗）；unchecked 優先於過期。`load_inputs` 篩掉最新判決引用了讀數、而那些讀數全在別的 plan 上的主張（`eval judge` 不接受兩個 plan 的讀數，一份判決只屬於一個 plan）：它們不產生 P 的判決與 stage 待辦、不算 P 上有 PASS，第 3 關照樣建議下一個主張，第 4 關沒有 P 的主張時是 `not_yet`；沒有判決、或判決沒引用台帳裡任何讀數的主張照舊保留。`stale_judgement` 改成回傳 fresh / stale / unchecked 的 `judgement_freshness`。**裁決**：引用的讀數不在台帳時仍算過期，沒有照 brief 字面的「只有 sha 不同才算」：`_assert_fresh` 對它同樣回 `stale_judgement:`，重判會改引用台帳裡現有的讀數，不會再循環。**裁決**：篩選做在 `load_inputs`（與 run 卡只取 P 上的相同），`GateInputs.preregs` 與 `judgements` 只含 P 的主張，不必多讀別的 plan 的 run 卡；`prereg_params` 仍涵蓋每一份主張，別的 plan 上主張的 metric 沒有登記時照舊 FAIL `unknown_metric:`。`admitting` 照 `admit` 讀判決，改讀篩過的結果不變：P 上的 run 只會在 P 的讀數上被判決。

### 開放待辦

- 關卡 5 只能回報「已 stage」，`verify` 不留台帳事件，所以 `next` 分不出 stage 出來的檔驗過了沒。
- `deadline` 只用來擋 stage 與上傳；`next` 不會因為 deadline 還遠就先不建議 `submit final`（它只把決選放在 `--dry-run` 之後，並在 why 說真正的 final 屬於比賽結尾）。
- 還沒有判決的主張不依 plan 篩選（判決引用的讀數才看得出主張屬於哪個 plan）：別的 plan 上還沒判決的主張仍會讓第 3 關不建議新主張、產生第 4 關的待辦；它的 candidate 在別的 plan 上有 run 卡卻沒有讀數時，建議的 `eval ingest --plan P` 會以 plan 不同被拒絕。
- PASS 引用的讀數的 run 卡不見了（run 目錄被刪）時，那份判決是 unchecked：不重判、不 stage，也不產生任何待辦，所以有測試資料集時整份報告可能是 `gate=done step=done`，而那個 PASS 其實 stage 不了（重審在 1895861 上實測）。能用的指令其實存在：把那個 run 重新 `eval ingest` 成新 run，同樣的位元組會讓判決重新變成 fresh，不同的位元組會變成 stale、走重量重判。卡讀不動時 VERDICT 至少帶 `unreadable_runs` 而是 WARN。同一個情況下，anchor 過的 baseline 的卡不見了時第 2、3 關也顯示 `ok`（那段程式這一輪沒動）。
- 融合 run 的 `fuse.json` 不存在或讀不動時找不到成員，仍建議 `fuse build`（`<recipe-id>`）。不帶 `--replace` 時它一定被拒絕（卡上已有別的子集時，`build.py` 要 `fuse.json` 才能補建，否則 `not_found: … pass --replace`），而 `--replace` 會重建每一個子集、要每個成員都有全部子集。`tests/unit/gates/accepted.py` 的 `_fuse_build` 在 `fuse_records` 沒有那個 run 時不檢查，所以選項測試抓不到這種被拒絕的指令。
- 融合成員在 P 上沒有 run 卡時，建議的新 run ingest 用 plan 的 train 子集當 `--trained-on`；成員原本的 `trained_on`（`GateInputs.fuse_records` 裡的 `MemberRecord.trained_on`）不同時，之後的 `fuse build` 會拒絕。應該改用成員記錄的值。
- manual 平台過了 deadline 之後，deadline 之前就上傳、但還沒 `record` 的 id 不會被建議（`record --at` 比的是 `--at` 的時間，其實會接受）。
- 好的 verify 只要求 tier 不低於 push 的 tier；`backup status` 的「已驗證」要求 tier 3，兩者會不一致，直到推完三個 tier。
- `stage` 對 candidate 還檢查 provenance（`observed_sealed`、`provenance_required`）與 `code_required`，`final` 排名時也會；那些要讀 receipts 與快照，`next` 沒有照抄，所以它可能建議一個會被這些理由拒絕的 stage。
- 備份只在 `final` 之後建議；沒有測試資料集的比賽永遠到不了關卡 7。
- 關卡 6 的前提只看已 stage 的 id 的上傳；對不是 stage 出來的上傳（例如 `foreign:`）它看不到。

## W4 舊名字的讀取

計畫：`docs/superpowers/plans/2026-11-21-mlverify-1-0-w4-legacy-name-reading.md`。分支 `feat/legacy-name-reading`，疊在 `feat/next-command`（898a69f）上。

### 各版本的全套測試結果

最終審查的修正之後（2026-11-21，commit `04e859c`；數字取自 pytest 的摘要列）：

| 版本 | passed | skipped | failed | 時間 |
|---|---|---|---|---|
| 3.12（`.venv`） | 4091 | 98 | 0 | 17 分 22 秒 |
| 3.11（`--isolated`） | 4091 | 98 | 0 | 16 分 29 秒 |
| 3.13（`--isolated`） | 4091 | 98 | 0 | 16 分 48 秒 |
| 3.14（`--isolated`） | 4091 | 98 | 0 | 18 分 50 秒 |

修正前（`5e1544b`）3.12 與 3.11 各是 4084 passed、98 skipped、0 failed。W3 結束時是 3992 passed。都在 Windows 上跑；Linux 要等 12/7 之後的 CI。

### 執行期的裁決

- 讀取端為了認「另一個名字」的字面值只放在 `src/vcp/core/legacy.py`（只放常數、不 import `vcp`，W6 不改它）。寫入端現行的名字（`FUSE_FRAMEWORK`、`MARKER`、`VCP_CODE_DIR`、`ENV_*`、命令紀錄的檔名）留在原處，由 W6 改。對照表的鍵是新名字，所以改名前查不到、行為不變；改名後才生效。
- 計畫原稿的 `STAGED_ROW_0180` 改名為 `STAGE_JSON_0180`：`Staged` 是 `stage.json` 的 model，台帳的 `staged` 列沒有版本欄位。每份 0.18.0 fixture 都與 0.18.0 的寫入函式輸出逐位元相同（縮排、分隔、結尾換行）。
- 訓練子程序裡只設了舊的 trace 變數時，`renamed:` 會從 `trace.arm` 與 `Session.current` 往外拋，與只設了舊的 run id 時一樣（spec §4.3：指令 FAIL）。trace 的其他失敗仍然只跳過、印一行。判斷用共用的 `vcp.core.paths.is_renamed`；沒有另開例外類別，因為 `reason=` 是「例外類別名: 訊息」，換類別會改到 VERDICT 的文字。
- `vcp.code.schema` 的 import 守門測試多允許 `vcp.core` 與 `vcp.core.legacy` 兩個模組，不再多。`legacy` 不 import `vcp`，不會形成循環。這個回歸是 Task 2 留下的（實作者沒跑 `tests/unit/code`），在 Task 5 時發現。
- 授權比對時，名字完全相同的先比，找不到才找 `dist-vcp` 與 `dist-mlverify` 互換的那一個；`differs=` 列授權裡的名字。同時有兩個 root 時不合併。
- PostgreSQL：database 裡還有舊 schema 時，`install` 在任何 DDL 之前就以 `mismatch:` 拒絕；`validate` 只在失敗路徑上多給同樣的提示。兩種 schema 都在的 database 也會被 `install` 拒絕（一個 database 對一個 index）。`WRITER_LOCK_KEY` 不動，留給 W6。
- 最終審查（在一份副本上模擬 W6 的替換）發現產品程式碼的讀取端都經得起替換，測試卻不行：約 15 個測試在替換後會失敗或變成什麼都沒測到。修正的規則，W6 也照這條：W6 會改寫的檔案裡不寫舊名字的字面值；程式碼自己的名字從它的模組常數取；另一個名字從 `vcp.core.legacy` 取，算法是「表裡不是自己的那一個」。共用的輔助在 `tests/legacy_names.py`。修正後在副本上模擬替換，只剩 8 個是副本環境造成的失敗（`-I` 子程序找不到改名後的套件；venv 裡裝的仍是 `vcp-0.18.0.dist-info`），真正改名並 `uv sync` 之後就不會出現。
- §9 第 3 項的驗收改寫成改名前後都成立的形式：載入沒動過的舊紀錄；dump 出來的內容，只有版本欄位的名字和原文不同（把名字換回原文的那個之後，位元組相同）；dump 再載入得到相同的 model；融合 run 的卡 `is_fused`；授權裡以 `dist-vcp` 結尾的 claim 由 `twin_name` 對上。`tests/compat_v0180.py` 只剩字面值，W6 不必改它；model 的對照移到 `tests/unit/test_compat_v0180.py`。計畫第 59、68 行說的位置與「dump 等於原文」已經不準，以本節為準。
- `tests/unit/core/test_legacy.py` 多一個不受改名影響的檢查：每個寫入端常數（五個環境變數、`TOOL_DISTRIBUTION`、`SCHEMA_NAME`、預設資料根目錄的名字、`FUSE_FRAMEWORK`、`MARKER`、`VCP_CODE_DIR`、命令紀錄實際開的檔名、本專案 editable root 的 `dist-` 標籤）都在對應的對照表裡。對照表的鍵打錯字時，檢查會一直不生效，而環境變數那一項是放行方向的失敗。

### W6 要接手的事

- 手改清單（機械替換會把它們變成錯的話）：`src/vcp/artifact/authorization.py:519`、`src/vcp/code/roots.py:148-149`、`src/vcp/core/paths.py:32`、`src/vcp/train/env.py` 的 `child_tool` docstring、`src/vcp/code/bundle.py` 的 docstring 與 `not_found` 措辭、`docs/reference/cli.md` 那句 `renamed:` 的說明，以及 `src/vcp/core/legacy.py:3-6,13` 說「寫入用舊名字」「一律 dump 成 `vcp_version`」的 docstring（W6 不替換這個檔，要另外手改這兩句）。
- 契約字串要先決定：`vcp_mismatch:`、VERDICT 的 `child_vcp=`、`cli_artifact.py:246` 的 `--json` 鍵 `vcp_version`；`WRITER_LOCK_KEY`（"VCPPROV1" 的十六進位，文字替換碰不到）。
- 改名後要有一次性的檢查：每個寫入端常數現在都是新名字（W4 的測試接受新舊兩邊，所以它們不會告訴你這件事）。
- 跑全套前先重建核心 venv，每個訓練 venv 裡的 editable 也要重裝，否則探測讀到的是舊的 `vcp-0.18.0.dist-info`。
- `tests/integration/conftest.py:17-18` 寫死 `C:/vcp-data`：替換後變成 `C:/mlverify-data` 與 `MLVERIFY_REALDATA_ROOT`，這台機器上的真實資料測試會默默 skip。要寫搬移說明，或在只剩舊目錄時給明確的 skip 理由。
- 機器上全域設了 `VCP_CONFIGS_ROOT`（或 `VCP_RUN_ID`、`VCP_CODE_TRACE` 等）時，改名後幾個測試會以 `renamed:` 失敗（CI 與這台都沒設）。可以在 `tests/conftest.py` 加一個 autouse fixture，把每個自己名字的「另一個名字」都 unset。
- spec §4.3 把 `tests/backup_fixtures.py` 列為代表舊紀錄的字面值，但它是用現在的 model 組出紀錄（`vcp_version=`、`framework="vcp.fuse"`），W6 必須改它；逐行怎麼處理在 W6 計畫裡決定。
- 模擬替換的腳本留在 `%TEMP%\w4-sim\simulate_w6.py`（不在 repo、可能被清掉），可以當 W6 腳本的起點。
- `train/run.py` 給子程序設的環境變數是字面值，沒接到讀取端的常數；W6 之後兩者才對得上表，可以順便接起來。

### 開放待辦

- `Session.current` 裡把 `renamed:` 往外拋的那幾行沒有測試：沒有任何測試讓 `trace.arm` 經 `Session.current` 拋出 `renamed:`，刪掉那幾行也不會有測試失敗。
- `twin_name` 換的是 claim 名字最後一段，`input:evidence.x.dist-vcp` 這種名字也會被換；只有精確名字找不到時才走到。
- `vcp artifact authorize --free input:code_snapshot.dist-mlverify` 對上 claim 是 `…dist-vcp` 的舊 basis 時是 `invalid: --free … not among the claims`，`--free` 不做互換。寫進 1.0 的升級說明。
- 使用者自己的訓練腳本讀 `VCP_SEED` 時，vcp 看不到，不會 FAIL（vcp 自己不讀它）。
- 有 `--data-root` / `--configs-root` 時，只設了舊環境變數也不 FAIL：明確的選項優先。
- `.vcp-code` 與 `.mlverify-code` 的判斷只看 `index.jsonl` 在不在；兩邊各缺一半的混合目錄沒有測試。
- `MaterializedReader` 與 `Session.current` 改名後只設了舊 run id 會 FAIL，不再當成「不在 run 底下」；舊版 0.18 的父程序配新版的子程序也會在子程序裡失敗（照 spec）。
- 任務審查留下、最終審查判為可以等的小項目：`test_compat_v0180.py` 的註解；`coderun.py` 的 `_MINOR` 別名；`evidence.py` 重用變數名 `name`；`_is_runtime_name` 只認 `VCP_` 前綴（W6 後自然變成 `MLVERIFY_`）；`fuse` 比對的 AST 守門只抓 `==` / `!=`；`twin_name` 反方向與 `got=none` 沒有 consume 層級的測試。

## W5 候選版、發行檔與 PyPI workflow

計畫：`docs/superpowers/plans/2026-11-21-mlverify-1-0-w5-pypi-release.md`。分支 `build/pypi-release`，疊在 `feat/legacy-name-reading`（79b1693）上：W5 改的 `ci.yml` 與 `pyproject.toml` 是 W1 改寫過的，push 也照 W1 到 W5 的順序。

### 各版本的全套測試結果

最終審查的修正之後（2026-11-21，commit `ffa872d`；數字取自 pytest 的摘要列）：

| 版本 | passed | skipped | failed | 時間 |
|---|---|---|---|---|
| 3.12（`.venv`） | 4176 | 98 | 0 | 20 分 40 秒 |
| 3.11（`--isolated`） | 4176 | 98 | 0 | 20 分 27 秒 |
| 3.13（`--isolated`） | 4176 | 98 | 0 | 20 分 19 秒 |
| 3.14（`--isolated`） | 4176 | 98 | 0 | 20 分 40 秒 |

四組是兩兩同時跑的，時間比單獨跑長。

修正前（`d0b765e`）3.12 與 3.11 各是 4148 passed、98 skipped、0 failed。W4 結束時是 4091 passed。都在 Windows 上跑；Linux 與 CI 的 `package` job 要等 12/7 之後。

### 執行期的裁決

- 實作交給 Codex CLI，它只改檔：它的沙箱裡 venv 的 Python 在啟動時就失敗（給了 `disk-full-read-access` 也一樣），沒有 `uv`、沒有網路，也不能寫 git index 與 `.agents/`。所以每個 task 由一個 Claude 代理補鏡射、跑測試與 ruff、實際建置，再 commit；之後才是任務審查。沒有在寫程式之前先跑「紅燈」那一步，由審查者判斷每個新測試在修改前會不會失敗。
- `rcN` 的 `N` 從 1 起、不帶前導零。PEP 440 會把 `rc01`、`RC1`、`-rc1`、`.rc1` 正規化成別的字串，安裝的 metadata 就會跟 `__version__` 對不上，所以這些都拒絕；測試用 `packaging` 對照「收下的字串已經是 PEP 440 的正規形式」與排序。`_BUILD` 結尾的 `$` 沒改（收緊會拒絕舊紀錄可能有的值），新的 `RELEASE_VERSION` 用 `\Z`。CHANGELOG 寫明：優先順序照 SemVer，寫法照 PEP 440。
- PyPI 上的 README 在建置時由 hatch-fancy-pypi-readme 換成絕對網址：Markdown 圖片與 `<img src>` 換成 `raw.githubusercontent.com/.../main/`，其他相對連結換成 `github.com/.../blob/main/`，都指向 `main` 而不是 tag（外掛不能插入版本號）。`href`、`srcset`、單引號的 `src` 與參考式連結不換，但 `check_dist.py` 會拒絕它們，建置會失敗而不是上傳壞掉的頁面。檢查規則與替換規則是分開寫的；最初兩者用同一組正規式，最終審查指出那樣什麼也檢查不出來。
- sdist 只放 `src`、`README.md`、`LICENSE`、`CHANGELOG.md`（hatchling 另外會放 `PKG-INFO`、`pyproject.toml`、`.gitignore`），實際 520 KB。`docs/` 有 139 MB，超過 PyPI 單檔 100 MB 的上限。sdist 裡沒有測試。
- 安裝試跑用 `uv pip install`，不是 pip。
- 發行流程：推 `v*` tag → `build`（發行名必須是 `mlverify`、tag 必須是 `v<__version__>`、試跑 3.11 與 3.14、twine）→ `pypi` environment 等人核准 → 上傳。OIDC token 只給上傳的 job；publish.yml 的每個 action 都釘在 commit（checkout v4.4.0、setup-uv v6.8.0、upload-artifact v4.6.2、download-artifact v4.3.0、pypi-publish v1.14.3，2026-11-21 用 GitHub API 對過）；release 的建置不讀 uv 快取（CI 在 main 上的 job 能寫那份快取）。沒有檢查 tag 的 commit 在不在 main 上，靠 environment 只允許 `v*` tag 加上核准者把關。
- `plugin.json` 可以寫 `1.0.0rc1`：2026-11-21 `claude plugin validate` 對 `1.0.0rc1` 與 `1.0.0-rc.1` 都通過。
- 安裝說明（`pip install mlverify`、`uv tool install mlverify`）放在 W7 改寫 README 時一起寫。

### W6 與 W9 要接手的事

- W6：CHANGELOG 表頭裡 W5 新寫的句子（`vcp.core.build.release_key`、`vcp version`、`parse_build_string`）不是歷史條目，W6 的不碰清單要把表頭和條目分開。
- W6 或 W9：`pyproject.toml` 兩條 README 替換規則的網址與 `[project.urls]` 都含 repo 名 `Vision-contest-pipeline`，`vcp` → `mlverify` 的替換碰不到。repo 若改名，這幾處要手改。
- W5 合併之後、W6 之前推的任何 `v*` tag，`Publish` 都會在發行名檢查失敗，什麼都不上傳；這是設計如此。W6 之後檢查會放行，tag 推上去、核准之後就會真的上傳。
- W9 前，使用者自己做的一次性設定（對外動作）：PyPI 的 pending publisher（project `mlverify`、owner、屆時的 repo 名、workflow `publish.yml`、environment `pypi`）；GitHub 的 `pypi` environment，設必要的核准者、只允許 `v*` tag。要在 W6 之後第一個 `v*` tag 之前建好：job 第一次用到不存在的 environment 時，GitHub 會自動建一個沒有保護的。
- W9：建置相依沒有釘版本（`hatchling>=1.27`、`hatch-fancy-pypi-readme>=25.1`），rc1 與 1.0.0 可能由不同的 hatchling 建出來；可以考慮 `uv build --build-constraint`。
- W9：rc1 上傳後看一次 PyPI 頁面上的 SVG 有沒有顯示（raw.githubusercontent.com 的圖片經過 PyPI 的圖片代理）。
- push 之後：branch protection 的必要檢查要不要加 `Package (ubuntu-latest)`、`Package (windows-latest)`，跟改名後的 job 名稱一起問使用者。

### 開放待辦

- sdist 的 `PKG-INFO` 沒有檢查（同一個外掛產生、twine 會渲染它）。
- 沒有壞掉的 zip / tar、安裝失敗、`--help` 失敗的測試；`main()` 有一個測試（兩個 wheel 時 FAIL、靜態檢查失敗時不試跑）。
- `_BUILD` 仍接受結尾的換行；收緊屬於 W2「要決定」那一類。
- 沒有 `1.0.0rc1` 對 `1.0.0rc2`、`1.0.1` 的子程序版本測試（比對只看開頭的 `X.Y`，多測無益）。
- `packaging` 只經由 pytest 的相依進來（`uv.lock` 鎖在 26.3）。
- 沒有引號的 `src=` 不檢查（README 沒有）。
- `ci.yml` 的 action 仍是 tag 釘法，只有 publish.yml 釘在 commit。
