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
- DICOM 匯入器的 `--opt glob=` 樣式若以 `**` 結尾，3.11、3.12 比對不到檔案而 FAIL，3.13、3.14 會匯入底下所有檔案（`pathlib` 的 `**` 語意在 3.13 改了）。位置 `src/vcp/data/importers/dicom.py:47-53`。這個差異原本就在，現在落在支援範圍內，要決定統一成哪一種。**已統一（2026-12-05）**：結尾的 `**` 在每個版本都是底下所有檔案，`**` 夾在名字裡一律 FAIL；見「rc1 前補的兩項」一節。
- 3.11 的環境解出 numpy 2.4.6、scipy 1.17.1，3.12 以上是 2.5.2、1.18.1。兩邊算出的讀數是否逐位元相同沒有量過；只確認過 quickstart 在四個版本上的雜湊、讀數 id 與快照 id 相同。
- `data materialize --workers N` 在 Linux 的 3.14 上會用 forkserver 當預設啟動方式，沒有跑過。
- `UV_LINK_MODE=symlink` 裝的環境裡，site-packages 的每個檔都是連到 uv 快取（`<cache>/archive-v0/…`）的 symlink，解開後不在任何 site 目錄裡，所以每個套件的模組都是 `outside`、trace 永遠 `incomplete`（在 WSL 上用 pyyaml 確認過）。這是 0.18.0 就有的行為，這次沒有動。要不要讓 site 目錄裡的連結也照名字算 `distribution`，等於決定「用連結裝進來的開發中套件」算不算缺口，是另一個決定。
- CI 的 3.14 job 用的是 runner 本來就有的 Python（ubuntu 是系統的，windows 是 toolcache 的），版本跟著 runner image 走，不由 workflow 或 `uv.lock` 決定；3.11–3.13 是 uv 下載的。這次的兩個問題都是因此才找到，所以沒有改成只用 uv 下載的（`UV_PYTHON_PREFERENCE=only-managed`）。代價是 image 一更新，CI 可能在沒有人改程式碼的情況下變紅。要不要兩種都跑，是另一個決定。
- README 寫「需要 Python 3.11 以上」，但 `uv sync` 會依 `.python-version` 使用 3.12。留到重寫 README 的工作流處理。

## W2 契約項：使用者的裁決（2026-11-24）

附錄 A.2 的 13 項，加上 W7 查核時發現的兩類，先由三個唯讀代理對照程式碼複核。我另外親手確認了兩處：判決是最後一筆算數（`submit/gate.py:17-22`），`SealedSubsetError` 沒有自己的 status，所以落在 `VcpError` 預設的 ABORT（`core/errors.py:66`）。使用者四題都選了建議的選項。

### 承諾的範圍

1.0 不承諾「1.0 接受的輸入，1.x 不會改成拒絕」。1.x 可以新增擋捷徑的拒絕，一律帶新的 `reason=` 字；既有的 `reason=` 字、exit code 類別與欄位的意思不變。spec §4.9 已照改。

### rc1 前要做（附錄 A.1 的 19 件之外）

擋捷徑的四條路：

1. 預登記時，如果候選 run 在主張子集上的預測 sha 已經在別的 run 被量過，就 FAIL `already_measured:`（沿用既有的字）。只比對完全相同的 sha。位置在 `measure/prereg.py:107-157`。
2. 判決時，如果候選在主張的子集上出現兩種以上的 `prediction_sha`，就判 INVALID，用新的 reason 字（暫名 `prediction_replaced`），exit 0，跟 `measured_before_prereg` 一樣。正當的修正要改用新的預登記 id。位置在 `measure/judge.py:103`。
3. 同一批 `reading_ids` 用不同的 `--seed` 或 `--resamples` 重判，就 FAIL，用新的字（暫名 `already_judged:`）。參數相同的重判照舊可以。
4. 最新判決是 FAIL 或 INVALID 的 run 不能用 `--kind baseline` stage，否則 FAIL。要沿用 `not_admitted:` 還是開新字，寫計畫時決定。訊息要指向 `--kind probe`。位置在 `submit/gate.py:54-59`、`submit/stage.py:295-302`。

exit code：

5. `SealedSubsetError` 改成 FAIL（exit 1）。`RegistryError`（名字打錯與重複登記共用這個類別）、`GuardrailError`、`InvariantError`、`PlanMismatchError` 維持 ABORT。大約要改 17 個測試斷言，分布在 6 個檔案。

A.2 複核後留下來要做的：

6. 存取器拒絕空的 `subsets`，用新的字 `subsets:`，跟現有的 `roles:` 對稱。
7. `eval ingest --receipt` 拒絕用途是 measure 或 submit 的收據（`mismatch:`）。已經掛上的收據照舊載入。
8. `eval ingest` 的名稱檢查也要比對 `train.yaml` 的 evidence（`evidence_conflict:`）。現在只比對 `run.yaml`，所以同一個名字可能被掛成兩種 kind。
9. 寫入交易遇到「最後一列是完整的 JSON，但沒有換行」時 FAIL。要沿用 `bad ledger row` 還是用 `invalid:`，寫計畫時決定。現在的寫法會把兩列黏成一列，之後每次讀都 FAIL；讀取端本來就會略過這種列。
10. `submit ledger adopt --from`：來源台帳裡每個 staged id 都要在本 dataset 的 `submit/<test>/<id>/stage.json` 找得到，否則 FAIL `invalid:`。adopt 只能做一次，混進別的比賽的台帳就改不回來。
11. 台帳路徑是資料夾時，`locate` 與 `adopt` 都改報 `invalid:`。現在分別報 `not_adopted:` 與 `exists:`。
12. `record --platform-ref` 拒絕空字串、前後有空白與含控制字元的 ref（`invalid:`）；平台回應也做同樣的檢查（`platform_response:`）。只檢查寫入端，讀取端保持寬鬆，舊台帳照舊載入。
13. 讀過封存子集的 baseline，在 stage 與 final 時 WARN。
14. `rclone_conf=present` 不再讓 `backup status` 變成 WARN，欄位照舊印出。

順便做的純新增（不是契約改動）：打錯選項時也印出 VERDICT 行（`status=ABORT reason=usage:`，exit 仍是 2）。跟 W6 換 entry point 一起做。

### 移到 1.0 之後（附錄 A.3）

- 存取器檢查 gold：要讀 plan 的 `eval_gold_only`，不能寫死 `== "gold"`，因為 submit 的 profile 把它設成 False。這個檢查只抓得到手改過的 plan。
- judge 與 sigma 改走存取器。anchor 根本不讀資料集，所以這半項不成立。改走存取器時要補回 `assert_plan_invariants`，因為存取器不跑它。
- 驗證 `unseal_event_sha256`：結果只會降低等級（WARN）。做之前先用真實資料確認 Windows 換行下的 sha 一致。
- 落單台帳的 WARN；10 分鐘的綁定窗（讀取端已經是最近優先配對，寫入端還不是）；`backup pull --overwrite` 上鎖（只加鎖，不改成拒絕）；`outcome_for_ref` 平手時取哪一列。

### 留到 2.0 或不做

- `board_rule=last` 遇到 errored：要先知道平台在最後一發 errored 時算哪一發，repo 裡沒有這個證據。
- `validate` 預設解析 views：改預設會讓圖片已經搬走的舊資料集 FAIL。之後改成加選用的 `--resolve-views`（MINOR）。
- 遠端 key 的佈局（VCP-021）：push 的 key 本來就是 `data|configs|external/<相對路徑>`，不會撞名，`train upload` 的撞名已由 VCP-039 修好。剩下的「key 不含 sha、覆寫時不拒絕」搭配只寫一次的清單是合理的，不做。

### 已經修好

- VCP-016 的 `submit status`：`foreign` 已經不會讓它 WARN。`submit sync` 第一次看到 foreign 時仍然 WARN，那是刻意要人去看，留著。

### W7 要接手的事

W2 合併之後，兩份 README 有五處要跟著改：

- 開頭第二段「擋不住的只留紀錄」舉的例子（第二次判決、換掉的預測檔、在豁免下 stage 的提交）會變成被拒絕，要改寫。
- 「How it works」表格的 ABORT 列：封存子集的拒絕改成 FAIL，刪掉「A few refusals end here too」那一句。
- Status 一節的承諾：補上「minor 版本可以新增擋捷徑的拒絕，每種各帶新的 `reason=` 字」。
- `next` 的輸出多了 `held:` 的行與 `held=N` 欄位，判決全部 FAIL 之後第 4 關是 `not_yet`（以前是 `ok`）。README 引用的 `next` 輸出（quickstart 第 15 步是 PASS 的情況）不受影響，但 0.80 的 FAIL 那一版若有引用第 4 關要重跑；W7 後記裡「FAIL 之後顯示 `admission ok`」那一項已在這條分支修掉。
- 「recorded, not refused」那句話要照實際行為重寫：換 run id 重新 ingest、換掉量過的預測檔、換 seed 重判現在都被拒絕；失敗的候選當 baseline 在同一個 run id 上被拒絕（`failed_candidate:`），量過主張的子集卻沒判的候選也被拒絕（`unjudged_candidate:`）；還開著的繞道列在開放待辦（把同一份預測換個 run id 再當 baseline 等），README 要照這個說法寫 baseline 這一關。融合候選用同一個配方換個新 id、在同一個指標與子集上重新主張現在會被拒絕；位元組先前只在基準底下量過（例如 ablation 的變體）或在別的指標、子集底下量過時照常能主張。換掉量過而且有主張點名的預測檔時，換檔的那個命令當下就 WARN。

### 執行結果

實作計畫是 `docs/superpowers/plans/2026-11-24-mlverify-1-0-w2-contract-items.md`。十二個任務由子代理逐一執行，每個任務之後各有一次複核，其中四個任務經過一到兩輪修正。全部做完後整條分支再審一次，審出的問題用一輪修正處理，修正後複審通過。commit 範圍是 `970ceec..8ed38cd`，程式與測試的最後一個 commit 是 `bc60050`。

四個 Python 版本的全套測試結果（2026-11-25，commit `8ed38cd`；四個版本同時跑，都在 Windows 上）：

| 版本 | passed | skipped | failed | 時間 |
|---|---|---|---|---|
| 3.11（`--isolated`） | 4243 | 98 | 0 | 17 分 51 秒 |
| 3.12（`.venv`） | 4243 | 98 | 0 | 18 分 18 秒 |
| 3.13（`--isolated`） | 4243 | 98 | 0 | 18 分 03 秒 |
| 3.14（`--isolated`） | 4243 | 98 | 0 | 18 分 11 秒 |

W5 結束時是 4176 個，這個工作流多了 67 個測試。Linux 上的結果要等 2026-12-07 之後 push、CI 跑過才有。

### 執行期的裁決

計畫「這份計畫定下的裁決」的九條：

1. 「換預測檔」用 `history.jsonl` 的時間判斷，不用「讀數出現兩種 sha」。已被執行期的第 1 條取代（再收窄為只算改了量過的位元組）。
2. 「換 run id 重新 ingest」在預登記與判決兩處都檢查。已被執行期的第 2 條取代（判決時比的是候選自己第一次量這份預測的時間，不是主張的時間）。
3. 「換種子重判」以第一筆判決為準。
4. 判決命令開始嚴格讀判決台帳，讀不動的一列是 `bad ledger row`。
5. 失敗的候選在 `final` 也不排名（`why=failed_candidate`）。
6. `adopt` 只檢查 `--from` 帶進來的台帳。
7. A.1 第 18 項（`backed=` 把本機上傳也算進去）不在這次做。
8. A.1 第 6 項的前半（匯出目錄的 `kept` 被改只得到 WARN）不修，寫成已知限制。
9. A.3 第 19 項那 8 則筆記全部留到 1.0 之後（其中 `run-evidence:64` 就是 A.1 第 14 項，已修）。

執行時新增的八項：

1. 計畫的裁決 1 收窄：被換掉的預測檔只有在換掉了量過的位元組時才算（事件的 `old_sha256` 不同於 run 目前的 sha，而且該 run 有 `old_sha256` 的讀數）。理由：`ingest --replace` 連相同位元組都會記一個事件，照舊規則誠實的主張會永遠 INVALID。
2. 計畫的裁決 2 改寫：判決時的「換 run id 重新 ingest」比的是候選自己第一次量這份位元組的時間，不是主張寫下的時間。理由：先寫主張、再用暫時的 run id 偷看，會通過原本的寫法。
3. 新增：兩個時點的「換 run id」規則都不適用於有融合紀錄的融合候選。理由：縮減過的配方的位元組，會等於先前 `fuse ablate` 量過的變體，而成員 FAIL 之後記載的做法就是「移除 → 新配方 id → 再 ablate」。只在 `source.framework` 宣告 `vcp.fuse` 的一般 run 不豁免。
4. INVALID 的種類維持 elif 鏈：只記第一種適用的，順序 `contaminated`、`measured_before_prereg`、`measured_as_another_run`、`prediction_replaced`。
5. `drift:` 失敗的 VERDICT 欄位是 `evidence_name`，跟其他 evidence 失敗一致（計畫寫的是 `evidence`）。
6. `check_platform_ref` 放在 `src/vcp/submit/ledger.py`（否則 import 循環），並由 `actions.py` 再匯出。
7. 第一個任務多加了計畫沒列的兩處 `not_found:` 前綴（`measure/prereg.py`、`measure/converters/coco_results.py`）；第二個任務把第四個 CLI 測試處改成 exit 1，也沒有找到任何文件把封存子集的拒絕寫成 ABORT，所以沒有文件要改。
8. 全域限制「新的拒絕用新的字」的意思是：這次新引入的字只有 `subsets:`、`already_judged:`、`failed_candidate:`、`prediction_replaced`、`measured_as_another_run`、`why=failed_candidate` 與警告行的 `code_snapshot_reason=`；使用者核准、沿用既有字的拒絕仍用既有的字。

最終審查後新增的四項：

- 最終審查後：四處「修正預測檔之後怎麼辦」的說法與 `failed_candidate:` 的訊息改成實際可行的做法；`vcp next` 對過期 PASS 的提示這一輪不改，留給 W3 的修正，列為 rc1 前必修。
- 最終審查找到的四條新繞道不在這一輪加拒絕，全部列進開放待辦。
- `not_found:` 前綴還有大約 22 處沒補，留給使用者決定要不要在 rc1 前全部補上。
- 判決 `reasons` 的項目分隔維持現狀：新的兩種用「字: 項目」，跟 `missing_readings:`、`below_sigma_p:` 一致；`contaminated:<項目>` 是舊台帳已有的寫法，不動。

### `next` 提示的修正（2026-11-25）

W2 執行完之後，使用者點名先修開放待辦裡「rc1 前必修」的那一項。修正依賴 W2 的 `prediction_replaced` 規則，所以放在這條分支（`fix/pre-1.0-contract`），不放 W3 的分支。程式、測試與命令參考在 commit `1e3c511`。

改了什麼：

- 主張寫下之後、量過的預測檔被換掉時，`next` 不再建議「重量、再重判」（照做會把 PASS 變成 INVALID，還沒判的主張也一樣；量了新檔就收不回來）。待辦改成把檔放回去：一般 run 是 `eval ingest … --replace`，融合 run 是 `fuse build … --replace`，或先放回成員的檔。還沒判的主張新舊兩個檔都量過時，待辦是用來結案的 `eval judge`。換檔在主張之前、或 `history.jsonl` 沒有那筆紀錄時，照舊先重量再判。
- `next` 與 `eval judge` 用同一個純函式 `vcp.measure.judge.replaced_shas` 判斷哪些換檔算數。它從 `_replaced_after_measuring` 抽出來，判決的行為不變。`GateInputs` 多了 `claimed_at`（主張生效的時間）與 `replacements`（主張點名的 run 的換檔紀錄）。
- 新增 `held:`：沒有安全的指令可以建議時，那份主張不產生待辦，改列在 `held:`。人看的輸出一份一行，JSON 的 result 多 `held`，VERDICT 多 `held=N`（大於 0 才寫），有 held 時 `status=WARN`。
- 第 4 關的 `ok` 改成「有 candidate 是 `submit stage` 現在會准入的」。主張全部 FAIL 或 INVALID、PASS 過期或無從比對、融合 run 還有成員沒通過時，是 `not_yet`。W7 的事實查核記下的「FAIL 之後顯示 `admission ok`」就是這一項。
- 規則檔再分出兩個：`claims.py`（判決新不新鮮、哪些格子被換過）與 `rules_replaced.py`（放回去、試算、held）。

怎麼驗證的：

- 真的 CLI 走一遍（quickstart 判成 PASS 之後，用 `eval ingest --replace` 換掉 candidate 的 valB）：`next` 列出放回去的指令；在副本上照舊提示做（量、再判），`eval judge` 記下 `INVALID prediction_replaced: candidate/valB`，之後第 4 關是 `not_yet`；在原本那份把檔放回去，PASS 恢復有效，待辦回到 stage。
- `tests/unit/gates` 有一個測試直接呼叫真的 `judge_prereg`：`next` 說會 INVALID 的三種狀態，判決都是 `prediction_replaced`，格子也相同。
- 獨立審查三輪，審查者用測試的 builder 寫腳本實際重現：
  - 第一輪找到一個重要問題：兩份主張共用同一個 baseline、而 baseline 在兩份主張之間修正過時，照 `next` 放回去會讓另一份主張只剩 INVALID，兩份都 PASS 時還會輪流要求放回去、沒完沒了。另外融合 run 的 `fuse build --replace` 照字面執行不會有任何變化。
  - 第二輪確認上面兩點修好，又找到兩個中等問題：融合 run 經由成員放回去時沒有檢查成員自己的主張；`next` 決定不建議時完全不出聲，那份主張就從報告裡消失。
  - 第三輪確認這兩點修好，找到成員規則太寬（沒換過檔的成員身上有主張也被擋）。這一點修完之後只用審查者的兩支腳本與新測試確認，沒有再送審。
- 四個 Python 版本的全套測試（2026-11-25，程式與測試的最終狀態；四個版本同時跑，都在 Windows 上）：

| 版本 | passed | skipped | failed | 時間 |
|---|---|---|---|---|
| 3.11（`--isolated`） | 4263 | 98 | 0 | 18 分 25 秒 |
| 3.12（`.venv`） | 4263 | 98 | 0 | 18 分 50 秒 |
| 3.13（`--isolated`） | 4263 | 98 | 0 | 18 分 32 秒 |
| 3.14（`--isolated`） | 4263 | 98 | 0 | 18 分 42 秒 |

  比 W2 執行完時（4243）多 20 個測試。

這一輪的裁決：

1. 主要的待辦是「放回去」，不是「改用新主張」。理由：放回去是唯一能保住既有判決的指令；改用新主張要新的 run id、新的預登記，而且只在新檔沒被量過的子集上可行，寫在 why 裡。
2. 還沒判的主張新舊兩個檔都量過時，建議用 `eval judge` 結案。代價：那個 run 之後算失敗的候選，不能當 baseline stage。
3. 放回去會讓另一份主張變差時不建議，改列 `held:`。代價：那份 PASS 一直不能 stage，直到人決定保哪一份；要保哪一份 `next` 不替人選。
4. `held:` 是 `next` 輸出契約的新增（一行、一個 JSON 鍵、一個 VERDICT 欄位、WARN）。代價：把 WARN 當失敗的腳本，在有 held 時會停下來。
5. PASS 過期、卻沒有檔能救回來時也列 `held:`：`next` 不建議把 PASS 重判成 INVALID。
6. 第 4 關的 `ok` 照 `submit stage` 的准入來算。代價：只有豁免的 baseline 被 stage 時，第 4 關是 `not_yet` 而第 5 關有待辦。
7. `history.jsonl` 讀不動時，`next` 當成沒有換檔紀錄（跟 `fuse.json` 讀不動時的處理一致），不讓整個命令失敗。代價：那時它可能建議重量，而 `eval judge` 會以 `bad ledger row` 失敗、什麼都不寫。
8. 融合 run：`fuse.json` 只記最後一次 build，`next` 說不出要放回哪個成員的檔，指令裡是 `<member-run>`。對被別的主張點名、而且那個子集換過檔的成員，`next` 用它「上一個被換掉的檔」試算後果。代價：成員換過兩次以上時，試算的檔可能不是當時那一個。
9. 兩個行為（放回去與第 4 關的狀態）放在同一個 commit。理由：只做前者時，列在 `held:` 的 PASS 仍會讓第 4 關顯示 `ok`，中間狀態是錯的。

### 使用者對四個待定事項的裁決（2026-11-25）

W2 執行完時留下四件事等使用者決定。使用者四題都選了建議的選項。四項在 2026-11-26 實作完，見下面「四項的實作」。

1. 擋住換檔的代價：接受，規則不變。另外加一個警告：`eval ingest --replace` 與 `fuse build --replace` 換掉的是量過、而且有主張點名的預測檔時，當下就 WARN。理由：那時還來得及把檔放回去，等到判決或 stage 被拒絕才知道就晚了。代價：把 WARN 當失敗的腳本會停下來。沒選的：不改程式、只寫文件；加一個有紀錄的豁免（等於把 2026-11-24 關掉的路重新打開一半）。
2. 融合的豁免：rc1 前收窄。相同的位元組先前只在「從沒當過候選的 run」底下量過時才豁免。`fuse ablate` 的變體是成員準入主張的基準（`fuse/ablate.py` 的 `baseline_run`），不是候選，所以「移除失敗成員 → 新配方 id → 再 ablate」照常可用。同一個配方換個 id 重新主張會被拒絕，沿用既有的字（預登記時 `already_measured:`，判決時 `measured_as_another_run`）。沒選的：rc1 不動、1.x 再收窄；永遠不收窄。
3. `not_found:` 前綴：rc1 前補 FAIL 類的 21 處。`data/split.py:134` 屬於 ABORT 類別，不補，免得同一個字出現在兩種 exit code。實作時先確認 `src/vcp/code/snapshot.py` 把 `not_found:` 開頭的 `ValidationFailed` 當成寫不成的那個判斷，不會被新補的訊息誤觸。沒選的：22 處全補；留到 1.x。
4. 繞過 `failed_candidate:` 的路：rc1 前只關「預登記、量測之後一直不判，直接當 baseline stage」這一條。主張點名的候選在主張子集上量過、卻沒有判決時，`submit stage --kind baseline` FAIL，用新的 reason 字。代價：主張還沒判的 run 要先判，或改用 `--kind probe`。其餘三條維持開放，寫成已知限制：換 run id 再當 baseline；只有一個成員的融合配方；成員主張有 PASS 也有 FAIL 的融合 run 當 baseline。沒選的：再關「換 run id」那一條；四條全關；rc1 前都不關。

### 四項的實作（2026-11-26）

使用者說「現在實作」。四項都做在這條分支（`fix/pre-1.0-contract`）。

改了什麼：

- 第 3 項：21 處 FAIL 類的「… not found」訊息開頭加上 `not_found:`。`data/split.py` 的 `plan not found`（ABORT 類）沒動。新測試 `tests/unit/test_not_found_prefix.py` 直接讀原始碼：`ValidationFailed` 的訊息裡有「not found」、開頭卻不是 `not_found:` 就失敗，之後新增的訊息漏不掉。`code/snapshot.py` 依 `not_found:` 開頭做判斷的兩處，包住的只有 `ArtifactWriter` 與產物 store 的呼叫，這 21 處都不在裡面。
- 第 2 項：融合候選的「同一份預測在別的 run id 底下量過」，改成只在那筆讀數回答過一份主張時才算（見裁決 6）。預登記（`measured_elsewhere`）與判決（`_measured_as_another_run`）兩處都改了。
- 第 4 項：`submit stage --kind baseline` 多一個拒絕 `unjudged_candidate:`，`submit final` 的表多一個 `why=unjudged_candidate`。
- 第 1 項：`eval ingest --replace`、`fuse build --replace`、`fuse ablate --replace` 換掉量過而且有主張點名的檔時，狀態是 WARN，VERDICT 多 `prediction_replaced=<主張 id>`，每個 `<run>/<subset>` 多印一行，`--json` 的 result 多 `replaced_claims`。
- 三項共用的讀法放在 `vcp.measure.prereg`：`registered_claims`（登記過的主張）、`claimed_cells`、`claim_params_key`、`claims_measured_on`、`claims_resting_on`。
- 審查之後另外加的：`eval preregister` 與 `fuse ablate` 拒絕 `--min-bases` 比點名的子集數多的主張（裁決 12）；`vcp next` 在 plan 只有一個 eval 子集時，建議的主張指令帶 `--min-bases 1`。

實作時定下的裁決（使用者留給實作者的三點是前三條）：

1. 第 4 項的字是 `unjudged_candidate:`，跟 `failed_candidate:` 對稱。條件有三個：run 是某個登記過的主張的候選；它在主張的任何一個子集上有那個主張的指標與參數的讀數；那份主張一筆判決都沒有。量過一個子集就算，因為數字已經看到了。這個 run 的別份主張已經 PASS 時也一樣要先判。主張寫了、候選還沒量的不擋。
2. `submit final` 同樣處理：baseline 在 stage 之後才變成「量過沒判的候選」時不排名，`why=unjudged_candidate`。理由：`final` 不該排一個 `stage` 現在不收的 run，跟 W2 的裁決 5 同一個道理。有 baseline 走到這一步時才讀主張。一個都排不出來時，`no_sealed_readings:` 的訊息列出這類 baseline，不叫人去開封存子集。
3. 第 1 項的欄位是 `prediction_replaced=<主張 id，逗號分隔>`，用的是判決會記下的那個字。只當基準的 run 也算「有主張點名」：判決的 `prediction_replaced` 對基準與候選都算，警告要跟判決一致。條件跟判決用的 `replaced_shas` 相同：換上去的位元組不同，而且被換掉的檔有那份主張的指標與參數的讀數。寫回相同位元組、換掉沒量過的檔都不警告。
4. 第 1 項在寫預測檔與 `history.jsonl` 之前就查主張與讀數台帳，讀不動就 FAIL、不換檔。代價：一份壞掉的主張 yaml 會擋住所有 `--replace`，直到它修好。沒選的：讀不動就照樣換檔、不警告（警告可能悄悄不見）。
5. `fuse ablate --replace` 也帶同一個警告。使用者的裁決只點名 `eval ingest` 與 `fuse build`；`ablate` 呼叫的是同一個 build，而且成員重新 ingest 之後重跑 ablation，正是量過的融合檔被換掉的時候。build 換掉量過的檔之後命令才失敗時，失敗的 VERDICT 也帶 `prediction_replaced=`（失敗的命令不印說明行）。
6. 第 2 項以「格子」為準，不以 run 為準。這一條比使用者裁決的字面寬；使用者 2026-11-26 看過之後同意照這樣做。使用者原本的說法是「相同的位元組先前只在從沒當過候選的 run 底下量過時才豁免」；實作是：別的 run 的讀數只在它回答過一份主張時才算，也就是那個 run 是某個登記過的主張的候選，而且主張的指標、參數與子集涵蓋那筆讀數。理由：`fuse ablate` 的主張 id 固定是 `<配方>-admit-<成員>`，第二個指標或另一組 bases 只能用第二個配方 id。以 run 為準時，這兩組在量測之前就寫好的主張，量完之後第二組全部是 INVALID，而且救不回來（審查的嚴重項）。代價：同一個配方換個 id、換一個指標（或參數、子集）再主張不會被拒絕，即使那一格的數字已經在第一個 run 底下看過。這跟「沒人主張的暫時 run」那條本來就開著的路是同一類。同一個配方換個 id、在同一格上再主張照樣被拒絕。
7. 第 2 項在判決時多一個時間條件：那份主張要在候選自己第一次量這份位元組之前就已經登記。理由：否則之後有人寫一份點名變體的主張，重判舊的 PASS 就會變成 INVALID。預登記時沒有這個條件，當下所有登記過的主張都算。
8. 「登記過的主張」是 `prereg.log.jsonl` 有紀錄的主張，每一份的 yaml 都要跟紀錄的雜湊相符（跟 `load_prereg` 同一個檢查）。yaml 不見 → `not_found:`，被改過 → `mismatch:`，都帶 `prereg=`，讀主張的命令就此 FAIL。理由：略過的話，刪掉或改寫一份主張就能把規則關掉（審查實際做到了）。代價：一份有問題的主張會擋住 `--replace`、baseline 的 stage、有 baseline 走到檢查的 `final`、以及有同位元組讀數的融合候選的預登記與判決，直到那個檔放回原樣。需要時才讀：沒有同位元組讀數的融合候選、沒有 baseline 走到檢查的 `final` 都不讀。
9. 主張的指標在這次命令裡沒登記（沒帶 `--plugin`）、或參數不被指標接受時，參數照 yaml 寫的算，不讓只是要查一下的命令失敗。`create_prereg` 寫的 yaml 本來就是正規化後的參數，所以會漏掉的只有：手寫、參數沒寫全、指標又來自沒載入的 plugin 的主張。
10. `already_measured:` 裡「同一份預測在別處量過」的那個拒絕，VERDICT 多 `run=<候選>`（`eval preregister` 與 `fuse ablate` 都有），訊息結尾多一句：只點名沒被列出的子集的主張不受這一條限制。理由：`fuse ablate` 自己的 `candidate_measured` 本來就帶 `run=`，同一個命令裡的兩種拒絕要一致；成員只在一個子集重新 ingest 時，新配方 id 在沒變的子集上會被擋，訊息要說得出還能怎麼做。
11. `fuse ablate --preregister` 的完整配方若要由這次命令建出來或重建（`--replace`），位元組在建之前算不出來，所以「跟別的候選位元組相同」只能在建完之後拒絕：變體配方與 run 會留下，主張一份都不寫。run 已經在、這次也不重建時，仍然是寫入前就拒絕。
12. `--min-bases` 比主張點名的子集數多的主張，`eval preregister`（`create_prereg`）與 `fuse ablate` 都拒絕、不寫檔。理由：這種主張只會 FAIL，而候選一量過就不能再對那份預測寫別的主張；裁決 10 的提示又正好會把人引到「只點一個子集、`--min-bases` 還是預設的 2」。這個缺口原本就在。訊息沒有新的 reason 字，跟同一個函式裡「重複的子集」的拒絕一樣。代價：以前寫得下去的單一子集主張（沒帶 `--min-bases 1`）現在寫不下去。
13. 第 3 項沒有補 `train run` 的 `command not found:`。spec 附錄（`plan5:115`）已經寫明它不變。
14. 第 1、2 項放在同一個 commit，第 4 項與第 3 項各一個。理由：第 1、2 項共用 `registered_claims` 這個讀法，也改到同一批檔案（`prereg.py`、`judge.py`、`ablate.py` 與兩個測試檔），審查之後的修正又同時動到兩項；拆開要手動切 hunk，中間狀態沒有各自驗證過。

怎麼驗證的：

- 每一項先寫會失敗的測試。第 2、4、1 項另外把規則暫時關掉重跑一次，新測試分別有 3、5、3 個如預期失敗。審查找到的問題先有審查者的重現腳本，修完後各補一個回歸測試。
- 真的 CLI 走一遍（`python -m vcp`，一個有封存子集與測試資料集的小資料集，三個一般 run 加幾個融合配方），審查前後各跑一次，結果都跟預期相同：
  - `eval measure --run ghost` 與 `fuse build --recipe ghost` 的 reason 以 `not_found:` 開頭。
  - 主張寫了、候選還沒量時可以當 baseline stage；量過之後是 `unjudged_candidate:`，`next` 這時列出 `eval judge`；判成 FAIL 之後是 `failed_candidate:`；`--kind probe` 一直可以。
  - PASS 之後換掉候選的 valB：`status=WARN prediction_replaced=p-cand`，`next` 列出放回去的指令；放回去是 `status=OK`、沒有那個欄位。換掉基準的檔會列出把它當基準的兩份主張。
  - 三個成員的配方 ablate、量測、其中一個成員 FAIL；兩個成員的配方用新 id 再 ablate 可以（位元組跟先前量過的變體逐位元相同），判決是 PASS。同一個配方再換一個 id：`already_measured: … (as fuse-r2)`，主張一份都沒寫。
  - 成員重新 ingest 之後，`fuse build --replace` 與 `fuse ablate --replace` 都是 WARN，各自列出受影響的準入主張。
- 獨立審查兩輪，審查者用測試的 helper 寫腳本實際重現（腳本沒有進 repo）：
  - 第一輪找到 1 個嚴重、4 個重要、5 個次要問題。嚴重的那一個就是裁決 6 的起因：第二個指標的準入主張用第二個配方 id、在量測之前寫好，量完全部變成 INVALID。重要的四個：刪掉或改寫主張的 yaml 就能關掉三條規則（裁決 8）；一份讀不動的主張會讓原本不讀主張的命令失敗（改成需要時才讀）；成員只在一個子集重新 ingest 時新配方 id 被擋、訊息沒說還能怎麼做（裁決 10）；`fuse ablate --replace --preregister` 在 build 之後才失敗時警告不見（裁決 5）。次要的五個都修了：`ablate --replace` 的事前檢查看的是即將被換掉的位元組；`unjudged_candidate:` 在主張被改過時叫人去判（現在是 `mismatch:`）；`final` 對這類 baseline 叫人去開封存子集；警告的訊息把 INVALID 的原因說死；文件說「寫入之前」不夠精確。
  - 第二輪確認十項都修好，又找到 1 個重要、3 個次要問題。重要的是裁決 12（`--min-bases`）。次要的：`no_sealed_readings:` 對「量過沒判」的說法不對（已改成各說各的）；成員只在主張的 bases 以外重新 ingest 時文件仍叫人換配方 id（已補一句：位元組沒變就不用換）；指標參數換個寫法（`max_dets=0100`）會被當成另一格，這個不是這次造成的，列進開放待辦。第二輪之後的修正沒有再送審，只用審查者的腳本情境與新測試確認。
  - 審查者另外確認：警告與判決用 720 步的隨機操作比對，兩個方向都沒有不一致；4 → 3 → 2 個成員、融合 run 當另一個配方的成員、成員整個重新 ingest 之後換配方 id，都照常可用；用 v0.18.0 的程式寫的主張與 `rsna-knee` 的三份真實主張都讀得進來。
- 四個 Python 版本的全套測試（2026-11-26，程式與測試的最終狀態；四個版本同時跑，都在 Windows 上）：

| 版本 | passed | skipped | failed | 時間 |
|---|---|---|---|---|
| 3.11（`--isolated`） | 4293 | 98 | 0 | 18 分 46 秒 |
| 3.12（`.venv`） | 4293 | 98 | 0 | 18 分 58 秒 |
| 3.13（`--isolated`） | 4293 | 98 | 0 | 18 分 42 秒 |
| 3.14（`--isolated`） | 4293 | 98 | 0 | 19 分 18 秒 |

  比 `next` 的修正完成時（4263）多 30 個測試。Linux 上的結果要等 2026-12-07 之後 push、CI 跑過才有。

commit：第 3 項 `574f655`，第 1、2 項（含 `--min-bases` 的拒絕）`c84ff5b`，第 4 項 `52c6f56`，命令參考、`CLAUDE.md` / `AGENTS.md` 與 skill `c8ba1e0`。

### 給 W9 的變更清單

1.0.0 的 CHANGELOG 要寫明下面這些（細節見 `docs/reference/cli.md`）。

新的 `reason=` 字與值：
- `subsets:`（開存取器時 `subsets` 是空的）。
- `already_judged:`（同一批讀數換 `--resamples` 或 `--seed` 重判）。
- `failed_candidate:`（`submit stage --kind baseline` 的 run 是沒有任何 PASS 的候選）。
- `unjudged_candidate:`（`submit stage --kind baseline` 的 run 是量過主張的子集、卻從沒判過的候選）。
- 判決的 INVALID 原因 `prediction_replaced`、`measured_as_another_run`。
- `submit final` 的 `why=failed_candidate` 與 `why=unjudged_candidate`。
- VERDICT 的新欄位 `prediction_replaced=<主張 id>`（`eval ingest`、`fuse build`、`fuse ablate`，見下面「VERDICT 值的變更」）。
- 警告行的鍵 `code_snapshot_reason=<label>:<reason>`（不是 VERDICT 欄位）。

exit code 的變更：
- `SealedSubsetError`（開封存子集沒給理由）從 ABORT（exit 2）改成 FAIL（exit 1）；理由文字仍以 `SealedSubsetError:` 開頭。
- 不是 UTF-8 的 YAML 檔從 ABORT 改成 FAIL `invalid YAML`。
- `code verify --dir` 讀不動的檔從原始例外改成 ABORT `code_unavailable:`（`cause=unreadable`）。
- 沒有授權時快照寫不成，從 ABORT 改成降成 `code_snapshot=partial`（還有別的 root 有快照）或 `none`（一個都沒有）。
- `backup status`：`rclone_conf=present` 不再讓狀態變成 WARN（狀態值的改變），多一行 `info:`。

既有失敗的例外類別或前綴的變更：
- source audit 的 `audit.json` 與索引列讀不動：從 `ValidationFailed`、無前綴，改成 `IntegrityError` 加 `mismatch: bad source audit …` / `mismatch: bad index row …`（帶 `audit=`）。
- 十個訊息加上 `not_found:`：`samples file not found`（3 處）、`dataset card not found`（4 處，含 `measure/prereg.py` 與 `gates/inputs.py`）、`categories file not found`、`names file not found`、`id_map file not found`。
- 另外 21 個訊息加上 `not_found:`（2026-11-26）：`run not found`、`recipe not found`、`fusion record not found`、`training record not found`、`prediction file not found`、`materialize cache not found`、`image not found`（2 處）、`image directory not found`、`image folder root not found`、`source directory not found`、`labels directory not found`、`CSV not found`、`COCO json not found`、`instances.json not found in export dir`、`results file not found`、匯出目錄的 `manifest.json not found`（3 處：`eval ingest --export-manifest`、`yolo_txt`、`train run --export`）、`weights file not found` / `config file not found`、`--config not found`。沒有改的：`plan not found`（ABORT 類）與 `command not found:`。
- 共用台帳路徑是個目錄：`locate` 的 `not_adopted:` 與 `adopt` 的 `exists:` 都改成 `invalid:`。
- 台帳最後一列沒有換行：寫入命令 FAIL `bad ledger row`（唯讀命令仍略過那一列）。
- `code verify --id` 的 `manifest.json` 與 index 的 `identity_sha256` 不符：FAIL `mismatch:`。

VERDICT 值的變更：
- `code=`：快照或 trace 讀不動時，只要 git 是乾淨的、或未提交的差異有存成 patch，等級是 `commit`（原本是 `declared`）。
- `submit stage` / `submit final`：baseline 讀過封存子集時多一行 `observed_sealed:` 警告（狀態 WARN，不加 VERDICT 欄位）。
- `stale_judgement:` 的訊息結尾換了說法（字不變）。
- `eval ingest --replace`、`fuse build --replace`、`fuse ablate --replace`：換掉量過而且有主張點名的預測檔（位元組不同）時狀態是 WARN，多 `prediction_replaced=<主張 id，逗號分隔>` 與每個 `<run>/<subset>` 一行說明；`--json` 的 result 多 `replaced_claims`（`eval ingest` 是清單，`fuse build` 以子集為鍵，`fuse ablate` 以 `<run>/<subset>` 為鍵；沒有時是空的）。`fuse ablate` 在 build 之後才失敗時，失敗的 VERDICT 也帶這個欄位。
- `already_measured:`（同一份預測在別的 run id 底下量過）的 VERDICT 多 `run=<候選>`，訊息結尾多一句說明還能主張哪些子集。
- `submit final` 一個都排不出來時，`no_sealed_readings:` 的訊息會列出因為 `failed_candidate` / `unjudged_candidate` 不排名的 baseline；只剩這類 baseline 時不再附上開封存子集的提示。
- `backup manifest`：一個不合法的 submission id 只略過它自己，列在 `skipped=`。
- `untracked_code=`：有任何 git root 沒掃成時省略（以前印 0）。
- `train status --verify` 的 `drift` 也列出被取代、不再完好的 `code_snapshot` ref（`evidence:<名稱>`）。

改變寫下或推導出的資料的行為：
- 同一個名稱有多列 evidence 時，目前那一列改由最新的 `attached_at` 決定（以前依清單順序）；0.17 / 0.18 寫的紀錄行為不變，例外是清單順序與 `attached_at` 順序不一致的舊紀錄（合併 `train.yaml` 與 `run.yaml` 的證據時可能產生）：現在取時間最晚的那一列，這正是這次要修的情況。
- `add_ref` 改成跟現行列（`current()`）比對，不再跟清單最後一列比對。
- `replacements` 讀 `history.jsonl` 遇到非 UTF-8 位元組，是 FAIL `bad ledger row`（帶 `history.jsonl:1`），不再是原始例外。
- 0.18 的主張如果照舊提示「換檔之後重判」做過，現在讀起來仍然是 PASS，但下一次對它跑 `eval judge` 會得到 INVALID。
- `env.<n>.json` 的 `distributions` 依正規化名稱排序，探測環境不再從工作目錄 import `torch`。
- `path_key` 去掉 Windows 的 `\\?\` 前綴：只有解析後路徑帶這個前綴的 root，鎖檔名與 provenance 索引檔名會變一次。
- `vcp data labels` 的空白 `meta.<key>` 不再撞成 `duplicate_id:`。

用既有的字新增的拒絕：
- `eval preregister` 的 `already_measured:` 也涵蓋同一份預測已在別的 run id 底下量過（候選是有融合紀錄的融合 run 時，只算回答過一份主張的讀數：那個 run 是登記過的主張的候選，主張的指標、參數與子集涵蓋那筆讀數）；`fuse ablate --preregister` 也會給這個拒絕。判決的 `measured_as_another_run` 同樣適用於融合候選。0.18 判成 PASS 的融合候選如果有這樣的讀數，重判會變成 INVALID。
- `eval preregister` 與 `fuse ablate --preregister`：`--min-bases` 比主張點名的子集數多 → FAIL、不寫檔（沒有 reason 字）。
- `eval ingest --replace`、`fuse build --replace`、`submit stage --kind baseline`、有 baseline 走到檢查的 `submit final`、以及有同位元組讀數的融合候選的 `eval preregister` / `eval judge`，會讀這個 configs root 裡所有登記過的主張：yaml 不見 → `not_found:`，被改過 → `mismatch:`，解析不了 → `invalid YAML`，讀數或預登記台帳有壞掉的一列 → `bad ledger row`。
- `eval ingest --receipt` 的收據用途是 `measure` 或 `submit` → `mismatch:`。
- `eval ingest --evidence` / `--labels` / `--code` 的名稱撞到 `train.yaml` 的 evidence → `evidence_conflict:`。
- `train run --authorization` 時 `--evidence` 的檔在授權比對與複製之間變了 → `drift:`（`evidence_name=`）。
- `submit record --platform-ref` 是空字串、前後有空白或含控制字元 → `invalid:`；平台列表的 `ref` 不過同一個檢查 → `platform_response:`（`key=ref`）。
- `submit ledger adopt --from` 的台帳裡有不是這個 dataset stage 過的 `staged` id → `invalid:`（`id=`）。
- `code verify --id` 的 identity 不符 → `mismatch:`（見上）。
- `gc scan` 的 data root、configs root 或 `--root` 有符號連結迴圈 → `not_found:`。
- `eval judge` 開始嚴格讀 `judgements.jsonl`（讀不動的一列是 `bad ledger row`）；INVALID 四種原因依 `contaminated`、`measured_before_prereg`、`measured_as_another_run`、`prediction_replaced` 的順序，只記第一種適用的。
- 兩個內容逐位元相同的程式碼 root 不再誤報 `code_outside:`。
- `gc scan`：被引用的路徑有符號連結迴圈時，指到它的單元整個退回、列進 `skipped=`（狀態 WARN）；只有迴圈在 checkpoint 目錄時才記成 `unreadable`；迴圈在 data root、configs root 或 `--root` 是 `not_found:`。
- `vcp next`（1.0 新增的命令，寫它的條目時要含這些）：量過的預測檔在主張之後被換掉時，待辦是把檔放回去，不是重量或重判；沒有安全指令的主張列在 `held:`，VERDICT 多 `held=N`、狀態 WARN，JSON 的 result 多 `held`；第 4 關的 `ok` 表示有 candidate 是 `submit stage` 現在會准入的。

### 開放待辦

- 融合候選的「換 run id」規則已收窄（2026-11-26）：同一個配方換個新 id、在同一個指標、參數與子集上重新主張會被拒絕。還開著的有兩種，都是先看到數字再主張：先用一個沒人主張的暫時 run 建出同一個配方並量測，再對正式的 run 主張；或者第一個 run 在某一格（別的指標、參數或子集）量過但沒有主張，再用新的配方 id 對那一格主張。一般 run 的同一種偷看是會被擋的。
- `fuse ablate` 的主張 id 固定是 `<配方>-admit-<成員>`，同一個配方 id 寫不了第二組主張（第二個指標或另一組 bases）；要嘛換配方 id，要嘛用 `eval preregister` 手動寫在同一個 run 上。
- 成員只在一個子集重新 ingest 之後，新的配方 id 只能主張融合位元組變了的子集（沒變的子集跟舊候選位元組相同，`already_measured:`）。這是「候選量過之後才修正其中一個子集」那個已接受的代價在融合 run 上的樣子。
- 指標參數換個寫法會被當成另一格：`coco_map` 的 `max_dets=0100` 與 `100` 算出同一個數字，參數鍵卻不同，所以所有以「同一個指標與參數」比對的檢查（`already_measured`、`measured_as_another_run`、自己 run id 的 `measured_subsets`）都繞得過。`effective_params` 把參數正規化就能一次關掉，這次沒做。
- 融合 run 若是好幾個成員準入主張的候選，而其中有 PASS 也有 FAIL，就不算失敗的候選，所以可以用 baseline 身分 stage，儘管它當候選時會是 `member_not_admitted`。
- 從沒量過的基準，在候選的分數已知之後仍可被換檔，不被拒絕。
- 預測檔改一個位元組就能繞過所有 sha 比對。
- σ_p 可以換 seed 重估，`judge` 取最新一筆，這條路還沒擋。
- `vcp next` 對換過檔的主張已經照新規則改了（見上面「`next` 提示的修正」）。還沒對的 INVALID 種類：`eval judge` 依序先看 `contaminated`、`measured_before_prereg`、`measured_as_another_run`，前面任何一種成立時，`next` 仍會建議量測或判決（或在 why 裡寫 `prediction_replaced`），而真正記下的是那一種。
- `submit stage` 的 `stale_judgement:` 訊息一律建議把判決當時的檔放回去；它看不到別的主張，所以放回去會傷到另一份主張時（`next` 會列進 `held:`），這句話是錯的方向。
- `next` 放回去的待辦還缺的：`also:` 那幾行只有指令、沒有 why，待辦排在第二個以後時，人看的輸出看不到要放回哪個檔（`--json` 有）；`--format` 與 `--src` 是佔位符，`next` 只知道那個檔的 sha256，不知道原始檔在哪裡。
- `next` 的融合 run：說不出要放回哪個成員的檔；成員在 P 上沒有 run 卡時仍建議 `fuse build --replace`（會被 `check_members` 拒絕）；被換掉的成員本身是融合 run 時，`eval ingest --run <member-run>` 會被拒絕（why 有說明要用 build）；成員是融合 run 時，不會再往下檢查它的成員身上的主張；成員換過兩次以上時，試算用的是最後一個被換掉的檔。
- `next` 讀不動某個 run 的 `history.jsonl` 時當成沒有換檔紀錄，VERDICT 沒有任何欄位提到它；對放回去的試算則偏保守（可能多列一份 `held:`）。
- 過期的 PASS 在沒有測試資料集時，仍會讓 `next` 建議 `submit init`（`stage_items` 只看有沒有 PASS）。
- `submit/writers/base.py` 的 `output_ids` 可能把空白的 meta 值當成輸出 id。
- A.1 第 18 項：`train status` 加 `local_only=` 欄位（純新增）；1.0 的 `backed=` 仍把只在本機的副本算進去。
- `train run` 的 `drift:` 失敗會留下 `running` 的 attempt 與已複製的 evidence 產物（不像 `unauthorized:` 什麼都不寫）。
- 相容性測試的固定檔裡沒有 0.18 寫的 `judgements.jsonl` 列。
- kernel 的 baseline：`stage` 只看 eval run 觀測過的子集就警告，`final` 另外把權重的 run 也算進去。
- `submit final` 現在每次都讀判決台帳，連沒有 baseline 時也讀，所以判決台帳裡有一列壞掉會擋住 `final`。
- 擋住換檔的代價（使用者 2026-11-25 接受，規則不變）：候選量過之後才修正其中一個子集的檔，沒變的子集因為量過而不能重新主張；基準在候選量過之後才修正，候選就再也沒有能贏的主張；已經 PASS 的主張在基準修正後重判會變成 INVALID，接著被算成失敗的候選。
- 換檔的警告已經做了（2026-11-26）。還沒做的：警告只列出受影響的主張，放回去的指令要再跑 `vcp next` 才看得到；把檔放回去時，如果中間量過換上去的那個檔，放回去也會警告（判決這時確實會記 INVALID），訊息裡「量新檔之前先跑 `vcp next`」的說法在這個情況不貼切；`fuse ablate` 在 build 之後因為不是 `VcpError` 的例外（例如磁碟滿）中斷時，失敗的 VERDICT 不帶 `prediction_replaced=`。
- 失敗的候選繞過 `failed_candidate:` 還開著的路：把同一份預測與權重換個 run id 重新 ingest，再把新的 run 當 baseline stage。「預登記、量測之後一直不判」那一條已經關掉（`unjudged_candidate:`，2026-11-26）。相關的一個做法仍然可以：主張寫了、候選還沒量之前先當 baseline stage，之後才量。`stage` 當時沒有東西可擋；之後它變成量過沒判或失敗的候選時，`final` 不排它。
- 換檔的警告、融合的同位元組檢查與 `unjudged_candidate:` 讀的是 configs root 裡的主張，所以是每個 checkout 各看各的：共用同一個 data root、卻沒有那份主張 yaml 與紀錄的另一個 checkout 看不到，三條規則在那裡都不會發動。`failed_candidate:` 讀的是 data root 的判決台帳，沒有這個問題。
- 主張檔如果在 checkout 時被換成 CRLF，雜湊就跟紀錄不符；以前只有 `eval judge` 與 `vcp next` 會因此失敗，現在所有讀主張的命令都會。repo 的 `.gitattributes` 只保護 `docs/benchmarks/**`。
- 只有一個成員的融合配方：對一個量過的一般 run 建出來的融合 run 有融合紀錄、位元組不同、讀數相同，可以拿來主張。
- 既有的缺口：`measured_subsets` 與判決時的比對只看主張的 metric 與 params，用別的 params 量過的候選仍然可以主張。
- `not_found:` 前綴：FAIL 類的 21 處已補（2026-11-26）。刻意沒補的是 `data/split.py` 的 `plan not found`（ABORT 類）與 `train run` 的 `command not found:`。
- `vcp next` 還不知道收窄後的融合規則：融合 run 的位元組已經在別的候選底下、同一格量過時，它仍會建議 `fuse ablate --preregister`，照做會得到 `already_measured:`（什麼都不寫），而且這個建議會一直留著。一般 run 的同一種情況（同一份預測換 run id）也是這樣。
- 這一輪審查沒有涵蓋的：kernel 提交、真的 plugin 指標配上手寫且參數沒寫全的主張、同時有兩個命令在寫的情況。
- gc 的連結迴圈：`Path.resolve()` 只在 Python 3.11 丟 `RuntimeError`，3.12 以上回傳路徑，所以「單位略過」的行為只在會丟例外的版本成立；現在的測試是用 monkeypatch 假造的。等 Linux CI 能跑之後用真的 symlink 迴圈測。
- 還有三處自己算路徑鍵、沒走 `plain_path`：`src/vcp/submit/adopt.py`（約 84–86）、`src/vcp/backup/dest.py`（約 46–47）、gc 的 root（`src/vcp/gc/scan.py`）。只影響解析後帶 `\\?\` 前綴的路徑。
- 裁決 2 的代價補充：`min_bases` 小於子集數時，某個子集上跟基準逐位元相同的候選以前可能通過，現在是 `already_measured` 或 INVALID。
- 各任務審查留下、可以之後再補的小項：`source_audit.py` 的 `index.jsonl` 遇到非 UTF-8 位元組；新補前綴的幾處沒有錨定開頭的測試；`coderun.py` 匯入 `process` 的私有 `_UNAVAILABLE`；`code_snapshot_reason=` 沒有兩個 root 不同原因的測試；`train/records.py` 的 `bind_ref` 假設剛加的那列就是現行列；drift 的測試沒有檢查 `train.yaml` 留下的 attempt 狀態；`_read_run_dirs` 的逐目錄分支沒有自己的測試；`train.yaml` 名稱衝突的測試沒有檢查檔案不變、也沒涵蓋 code 名稱；預登記與判決各有一份「同一份預測在別處量過」的邏輯；沒有 metric 版本升級情境的測試；沒有直接測「先 FAIL 後 PASS」時 `failed_claims` 回傳空。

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

- 第 4 關對過期 PASS 的做法已在 W2 的分支改掉（見 W2 一節的「`next` 提示的修正」）：上面 F5、N2 寫的「先重量、再重判」現在只在沒有換檔紀錄、或換檔發生在主張之前時成立；`stale_judgement` 與 unchecked 的判斷沒變，搬到 `src/vcp/gates/claims.py`。第 4 關的前提也從「有屬於 P 的預登記」改成「有 `submit stage` 現在會准入的 candidate」。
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
- W9：rc1 上傳後看一次 PyPI 頁面上的 SVG 有沒有顯示（raw.githubusercontent.com 的圖片經過 PyPI 的圖片代理）。2026-12-09 看了，六張都顯示（W9 一節「合併、tag 與上傳」）。
- push 之後：branch protection 的必要檢查要不要加 `Package (ubuntu-latest)`、`Package (windows-latest)`，跟改名後的 job 名稱一起問使用者。

### 開放待辦

- sdist 的 `PKG-INFO` 沒有檢查（同一個外掛產生、twine 會渲染它）。
- 沒有壞掉的 zip / tar、安裝失敗、`--help` 失敗的測試；`main()` 有一個測試（兩個 wheel 時 FAIL、靜態檢查失敗時不試跑）。
- `_BUILD` 仍接受結尾的換行；收緊屬於 W2「要決定」那一類。
- 沒有 `1.0.0rc1` 對 `1.0.0rc2`、`1.0.1` 的子程序版本測試（比對只看開頭的 `X.Y`，多測無益）。
- `packaging` 只經由 pytest 的相依進來（`uv.lock` 鎖在 26.3）。
- 沒有引號的 `src=` 不檢查（README 沒有）。
- `ci.yml` 的 action 仍是 tag 釘法，只有 publish.yml 釘在 commit。

## W6 改名腳本

計畫：`docs/superpowers/plans/2026-11-27-mlverify-1-0-w6-rename.md`。分支 `chore/rename-mlverify`，疊在 `fix/pre-1.0-contract`（`b8e10f9`）上。本節寫在改名之後；`docs/superpowers/` 是「不碰」區，所以這裡照實寫新舊兩個名字，路徑寫改名後的。

### 分支上有什麼

依序三種 commit：

1. **改名前的準備**（一般的 commit，用舊名字寫，改名前後都成立）：
   - 打錯選項時的 VERDICT 行，entry point 改成 `cli:main`。
   - 會被替換弄錯的 docstring 改成指向對照表；`train run` 給子程序的環境變數名從常數取；測試 fixture 與 `tests/backup_fixtures.py` 不再寫字面值；PostgreSQL lock key 的兩個測試改讀常數；一行介紹不再展開舊縮寫。
   - 三個「留空間」的 commit：改名後會超過 100 字元的註解、docstring、訊息先重排；第一次上手那張圖的指令標籤縮小字級。
   - `projects/rsna-knee` 的膠水測試在套件改名後 skip。
   - 審查後的修正：訓練 venv 裡的舊版一律拒絕；無法解析資料根目錄時不印 traceback。
2. **腳本與規則**：`scripts/rename_to_mlverify.py` 與 `tests/unit/test_rename_to_mlverify.py`（39 個測試）。
3. **腳本的輸出**：`c3a330d`，`chore: rename vcp to mlverify (generated by scripts/rename_to_mlverify.py)`，555 個檔案。它前一個 commit 是 `5efb56f`。這個 commit 不手改；要改就改前面的 commit 或腳本，再重新產生。

### 12/7 之後怎麼重跑

W1 到 W5 與 W2 合併進 main 之後：

1. 把本分支「腳本的輸出」那個 commit 與它之後的文件 commit 拿掉，其餘的 rebase 到最新的 main。
2. `uv run --no-project python scripts/rename_to_mlverify.py`。要用專案環境以外的 Python 跑，因為腳本會重建那個環境。它依序做：搬路徑、替換、套用手寫的改動、複製 `.agents/skills` 與 `AGENTS.md`、`uv lock`、`uv sync`、ruff 排 import 與格式，最後自己再檢查一次「第二次跑沒有差異」。
3. 腳本報錯時：
   - `patch for …: expected once, found 0`：那一句在 main 上被改過。改腳本裡那一條 patch 的原文。
   - `old name(s) no rule explains`：出現了替換規則換不掉的寫法。逐一決定要加替換規則、要遮（`masks`），還是手寫（patch）。
   - `… cannot move: … already exists`：新路徑上已經有別的檔。自己處理那個檔。
   - `left in a directory the rename moved away`：舊目錄裡有沒進 git 的檔。自己搬走。
4. `uv run ruff check .` 若報 `E501`：那幾行是 main 上新寫的、改名後超過 100 字元。回到改名前的狀態把它改短（一個 `style:` commit），再重跑第 2 步。不要在腳本的輸出上手改。注意 ruff 會把「改名前放得下」的兩段字串併回一行，所以拆字串沒用，要改寫句子或先放進變數。
5. `git add -u`，再把 `git ls-files --others --exclude-standard` 列出的新路徑加進去（先看過清單，應該只有 `src/mlverify/`、兩個 skills 目錄與 `docs/guides/` 底下的），commit。
6. `uv run --no-project python scripts/rename_to_mlverify.py --check` 要是 exit 0；然後 `uv run pytest`、四個版本、`uv build` 與 `scripts/check_dist.py`、`examples/quickstart.py`、`claude plugin validate`。
7. 本節的文件 commit 重新套上。

### 2026-12-08 重新產生的結果

#73 到 #79 都合併之後，照上面的步驟做了一次。推上去的分支是這一次產生的；本節其他地方的 hash（`c3a330d`、`5efb56f`、`d99ce66`、`048e44f`）屬於 11/27 那條沒有 push 的本機分支，在 GitHub 上找不到。

- **基底**：main `af994f5`（#79 的合併 commit）。18 個手寫的 commit 搬過去沒有衝突。
- **腳本一次跑完**（exit 0）：12 條 patch 都對得上，沒有規則解釋不了的舊名字，`ruff check .` 沒有 `E501`。第 3、4 步這次都沒用到。
- **腳本的輸出**：`db4b40c`，555 個檔；它前一個 commit 是 `9977542`。
- **與 11/27 的結果比**：整棵樹只差 9 個檔（+257 / −24），正好是 main 上有、11/27 的本機分支沒有的那些：#74 的三個修正（`61cbec8`、`80863db`、`baed2bd`）、#76 的同分修正與它的說明，以及本後記。其餘逐位元相同。「腳本留下的 `vcp`」那張表只有 `docs/superpowers/` 一列不同（後記變長，8297）。
- **第 5 步的清單多了三個不該加的路徑**：工作目錄裡沒進 git、與改名無關的草稿。它們沒有進 commit。看清單時除了預期的三類，其他的一律先問。
- **驗證**（樹 `e795180`）：腳本 `--check` exit 0；`ruff check .` 與 `ruff format --check .` 乾淨；`CLAUDE.md` 與 `AGENTS.md` 相同、兩個 skills 目錄相同；`uv build` 後 `scripts/check_dist.py`（3.11 到 3.14 四個版本的 smoke）與 `twine check --strict` 通過；`examples/quickstart.py` exit 0；`claude plugin validate` 對 plugin 與 marketplace 都通過。
- **全套測試**：Linux（WSL，Ubuntu 26.04、系統的 Python 3.14.4，`--cov=mlverify`）4332 passed、124 skipped、0 failed，5 分 32 秒，覆蓋率 96.38%。這是改名後的樹第一次在 Linux 上跑全套（開放待辦第 5 項的 Linux 部分）。
- **這次沒有重做的**：Windows 四個版本與 macOS 的全套（交給 CI 的七個測試 job；11/27 的結果在下一小節）；獨立審查（與審過三輪的結果只差上面那 9 個檔，它們各自在 #74、#76 審過）。
- **push 之後補上的**：本機 Windows（3.12）的全套在同一棵樹上跑完，4338 passed、118 skipped、0 failed，覆蓋率 96.41%（與 Linux 那一輪同時跑，23 分 47 秒）。比 11/27 多的 5 個 passed 是 main 帶進來的測試。

### 各版本的全套測試結果

最終的 commit `c3a330d`（2026-11-27，數字取自 pytest 的摘要列；兩個版本同時跑）：

| 版本 | passed | skipped | failed | 時間 |
|---|---|---|---|---|
| 3.11（`--isolated`） | 4333 | 114 | 0 | 16 分 54 秒 |
| 3.12（`.venv`） | 4333 | 114 | 0 | 17 分 03 秒 |
| 3.13（`--isolated`） | 4333 | 114 | 0 | 18 分 05 秒 |
| 3.14（`--isolated`） | 4333 | 114 | 0 | 18 分 05 秒 |

W2 結束時是 4293 passed、98 skipped。多出來的 16 個 skip 是 `projects/rsna-knee` 的膠水測試（裁決 16）；passed 多 40 個：usage VERDICT、腳本的 39 個測試（守門測試改名前 skip、改名後會跑）、對照表與修正的測試，扣掉變成 skip 的 16 個。第一次產生的 commit（`d99ce66`，審查之前）四個版本各是 4319 passed、114 skipped、0 failed。都在 Windows 上跑；Linux 要等 12/7 之後的 CI。

其他驗證（都在 `c3a330d` 上，Windows）：`ruff check .` 與 `ruff format --check .` 乾淨；`CLAUDE.md` 與 `AGENTS.md` 相同、兩個 skills 目錄相同；腳本 `--check`（含 `uv lock --check` 與 ruff 的唯讀檢查）exit 0；`uv build` 後 `scripts/check_dist.py dist --smoke 3.11 --smoke 3.12` 通過（發行名檢查第一次放行）；`examples/quickstart.py` exit 0；`claude plugin validate` 對 marketplace 與 plugin 都通過；副本上以 `--cov=mlverify` 跑的覆蓋率 96.42%。

spec §9：第 3 項（0.17.0 與 0.18.0 的紀錄讀得動、舊紀錄沒被改寫）由 `tests/unit/test_compat_v0180.py` 等測試與審查者的實測支持（見下）；第 5 項（第二次沒有差異、剩下的 `vcp` 都有列名的理由）由腳本自己與 `test_a_renamed_checkout_holds_no_old_name_the_rules_do_not_explain` 檢查。Linux 上的結果要等 push 之後的 CI。

### 腳本留下的 `vcp`

腳本每次跑完印出這張表（數字是出現次數）：

| 理由 | 次數 |
|---|---|
| 不碰：`docs/benchmarks/` | 13966 |
| 不碰：`docs/superpowers/`（寫本節之前） | 8292 |
| 不碰：`projects/` | 161 |
| 不碰：`docs/audits/` | 154 |
| 不碰：`docs/reference/commit-map-2026-10.tsv` | 79 |
| 不碰：`docs/postmortems/` | 62 |
| 不碰：`configs/` | 11 |
| 不碰：`docs/skill-evals/` | 2 |
| 不碰：腳本自己與它的測試 | 155 |
| `CHANGELOG.md` 第一個條目之後 | 219 |
| 跟著搬、內容不換：`legacy.py`、兩份 `compat_v01*.py` | 61 |
| 票號 `VCP-nnn` | 131 |
| 連到不碰區檔案的檔名 | 29 |
| `vcp-code/1`（`IDENTITY_PREFIX`） | 6 |
| 機器上的名字與路徑（排程工作、libpq service、分支名、備份與 database 的目錄、benchmark 的目錄、「本機」的資料根目錄） | 13 |
| 12 條手寫改動裡刻意寫的舊名字 | 10 |

`uv.lock` 重新產生後不含舊名字。

### 執行期的裁決

計畫裡的 13 條照做。執行時多出來的：

14. **手寫的改動寫成腳本裡的 patch，不是事後手改。** 一共 12 條：PostgreSQL 的 lock key（數字，替換碰不到）；`legacy.py` 的兩句 docstring；`cli.md` 那一段 `renamed:` 說明裡的兩個舊名字，加一句講 `MLVERIFY_SEED`；CHANGELOG 表頭講舊版本欄位名的那一句；`HANDOVER.md` 與 `CODEX_PROMPT.md` 的一行介紹；`CLAUDE.md` 開頭新增的一段（1.0 之前叫 `vcp`、哪些目錄保留舊名字、不要改）；release skill 與 `AGENT_SKILLS.md` 各一句（1.0 之前的 tag 仍是舊名字）。patch 的新文字裡的舊名字算「有列名的理由」，重跑時也不會被替換。
15. **連到「不碰」區檔案的連結自動保留。** 規則沒有逐一列檔名：腳本掃 git 追蹤的檔案，凡是「不碰」區裡檔名含 `vcp` 的，主檔名整個遮住。之後 `docs/superpowers/` 再多檔案也不必改規則。
16. **`projects/` 一個位元組都不動，連 import 也不改。** `projects/rsna-knee/rsna_knee/model.py` 與 `data.py` 的雜湊寫在 checkpoint 裡（`code_sha256`），改一個字，舊 checkpoint 就載不起來。代價：改名後這份比賽程式碼 import 不到套件，`tests/unit/test_rsna_knee_glue.py` 的 16 個測試與 `tests/integration/test_rsna_knee_project.py` 改成 skip 並說明原因。要再跑這場比賽，用它自己釘在 tag 的 worktree。
17. **超過 100 字元的行在改名前先處理。** 第一次試跑後 ruff 報 141 行。註解與 docstring（113 行）用一次性的小工具依「改名後的長度」重排；訊息字串 28 行手改，其中 9 處因為 ruff 會把字串併回去，改成先把一小段放進區域變數。
18. **改名後要重建環境，`uv run` 不夠。** `uv run` 的同步不移除多餘的套件，舊的 `vcp-0.18.0.dist-info` 會留在 venv 裡跟新的並存。腳本在 `uv lock` 之後跑一次 `uv sync`。
19. **一行介紹改掉了。** `vcp: vision contest pipeline` 是在展開舊縮寫。`__init__` 的 docstring 與 `--help` 的第一行改成「leak checks, sealed holdouts and pre-registered claims for image contests」，取自 W7 草稿裡 `pyproject.toml` description 的後半句。
20. **機器上的名字與路徑不改**：`VCP-PostgreSQL-17.11`（排程工作）、`vcp-pg17-evidence`（libpq service）、`codex/vcp-visual-guide`（交接文件提到的分支）、`C:/vcp-backup`、`C:/vcp-data/services/postgresql-17.11-vcp`、`C:/vcp-data/bench`，以及 `HANDOVER.md` 裡「本機 `C:/vcp-data`」那一處。它們是 repo 以外的東西，腳本改不了它們本身；使用者真的搬了目錄之後再手改這幾處與腳本的 `masks`。文件裡當成「預設值」講的 `C:/vcp-data` 照常改成 `C:/mlverify-data`。
21. **打錯選項時的 VERDICT 行**：`main` 用非獨立模式跑 `app`，自己接 Click 的例外。Typer 0.2x 起內含自己的 Click（venv 裡沒有 `click` 套件），所以例外類別從 `typer.BadParameter` 的 MRO 取，兩種安裝都適用。錯誤的顯示照 Typer 自己的做法（有 rich 就畫框）。沒給子命令時顯示的說明（exit 2）不算拒絕，不印 VERDICT。`--` 之後的 `--json` 是子程序的參數，不影響 VERDICT 印到哪裡。
22. **新增一個守住結果的測試**：`test_a_renamed_checkout_holds_no_old_name_the_rules_do_not_explain` 在改名後的 checkout 上跑腳本的檢查，之後有人寫回舊名字就失敗；改名前 skip。
23. **`tests/backup_fixtures.py` 跟著改名**（spec §4.3 把它列成代表舊紀錄的字面值，W4 的後記已指出不對）：它用現在的 model 組紀錄，唯一的字面值 `framework="vcp.fuse"` 改讀常數。
24. **訓練 venv 裡舊名字的發行版，不論版本一律是 `mlverify_mismatch:`。** 原本只比 MINOR；改名後、升 1.0 之前，舊的 `vcp 0.18.x` 與新的 `mlverify 0.18.0` MINOR 相同，檢查會放行，子程序卻讀不到 run id（審查者實測）。spec §4.3 寫的本來就是「照版本不符處理」。訊息多了要裝哪一個套件。
25. **無法解析資料根目錄時不印 traceback。** 這時沒有地方寫命令紀錄，logger 沒有 handler，Python 會把每筆紀錄連同 traceback 印到 stderr。現在給它一個不輸出的 handler；VERDICT 照樣印出原因。這是 W4 引進 `renamed:` 之後才看得到的行為。
26. **腳本的工具步驟每次都跑**（`uv lock`、`uv sync`、ruff），不是「有東西變了」才跑：上一次停在工具步驟時，樹已經改名、lock 檔還是舊的，下一次必須補做完。`--check` 在已改名的樹上跑這些工具的唯讀版本（`uv lock --check`；ruff 經 `uv run --no-sync`，否則 `uv run` 自己會先改 lock 檔、重建環境）。ruff 只拿到 git 追蹤、規則涵蓋的 `.py`，不碰沒進 git 的檔。
27. **新路徑上已經有檔案時不覆寫**，報錯並保留兩邊；唯一的例外是那個檔的內容正好是這次要寫的（腳本自己搬到一半）。舊目錄清不掉（cache 刪不掉）也報錯。

### 審查

一位獨立審查者（Fable）拿書面簡報審整個分支，要求每個發現附重現方式。第一輪：沒有 Critical；4 個 Important、9 個 Minor。處置：

| # | 發現 | 處置 |
|---|---|---|
| I1 | 工具步驟失敗後，下一次跑直接 exit 0，lock 檔與格式沒補做 | 已修（裁決 26） |
| I2 | 守門測試在有人寫回可替換的舊名字時 skip，不是失敗 | 已修（裁決 22：用套件目錄判斷是否已改名，並斷言沒有待處理的檔） |
| I3 | 還在讀 `VCP_SEED` 的訓練腳本會無聲地用預設種子，紀錄卻寫著 `--seed` 的值 | 程式不改（spec §10 裁決 6：只設新名字）；`cli.md` 原本把它列在會 FAIL 的名字裡，是錯的，已改並補一句說明；列入開放待辦，交使用者決定 |
| I4 | `HANDOVER.md` 與兩個 skill 把這台機器上實際的路徑也改了名 | 已修（裁決 20） |
| M5 | 新路徑上已有檔案時被直接覆寫 | 已修（裁決 27） |
| M6 | 工具步驟會重排沒進 git 的 `.py` | 已修（裁決 26） |
| M7 | cache 刪不掉時舊套件目錄留著，腳本仍然 exit 0 | 已修（裁決 27） |
| M8 | `.github/social-preview.png` 上還是舊名字 | 不在這裡修，交給 W7（見下） |
| M9 | 第一次上手那張圖有五個標籤超出框 | 已修：十個指令標籤字級 14 → 12，資料根目錄那一格的文字改短；量得最寬 231 / 238 px |
| M10 | 訓練 venv 裡的 `vcp 0.18.x` 通過 MINOR 檢查 | 已修（裁決 24） |
| M11 | `renamed:` 的 VERDICT 之前先印一整段 traceback | 已修（裁決 25） |
| M12 | 兩句文件把 1.0 之前的 tag 配上新名字 | 已修（兩條 patch） |
| M13 | `--` 之後的 `--json` 把 usage VERDICT 帶到 stderr | 已修（裁決 21） |

審查者確認沒問題的部分：在全新的 worktree 上跑腳本，結果與提交的 commit 逐位元相同；第二次跑、在已改名的樹上跑、`--check` 都沒有變化。484 個 Python 檔的語法樹比對，只有替換、patch、排版與 import 順序的差異。「不碰」區、兩份 compat fixture、CHANGELOG 的條目逐位元相同。用改名前的 CLI 寫出一個資料根目錄（quickstart 加上融合、產物、備份、程式碼匯出、索引、gc），改名後 21 個唯讀指令的 VERDICT 相同，寫入指令只附加或新增檔案（339 個舊檔不變）；`vcp_version`、`vcp.fuse`、`.vcp-code/`、`logs/vcp-*.jsonl`、舊的圖檔標記都讀得動。舊環境變數與舊的預設資料根目錄在九個指令上都是 FAIL `renamed:`、不建立任何東西。19 條命令列經 `app()` 與 `main()` 的 exit code 與輸出去向相同（只多了那一行 VERDICT）。

第二輪（同一位審查者，只看修正）：13 項處置都成立，另外發現修正本身帶進來的三件事，都已修：

| # | 發現 | 處置 |
|---|---|---|
| N1 | `--check` 會寫檔：ruff 經 `uv run` 執行，`uv run` 會先改 lock 檔、重建環境。把舊的 lock 檔放回去，第一次 `--check` 失敗、第二次就通過了 | 已修：檢查模式用 `uv run --no-sync`；指令清單抽成 `_tool_commands`，有測試 |
| N2 | 遮罩用中文寫的那一條，在 cp1252 的終端機上讓報表以 `UnicodeEncodeError` 結束（套用模式下發生在樹已經改完之後） | 已修：報表每一行都經過同一個輸出函式，終端機編不出的字改印跳脫 |
| N3 | 工具失敗的訊息只印出那一批 80 個檔的第一個；搬不動的檔報錯時上面還印著「nothing to do」 | 已修 |

第三輪只確認這三項：都成立；全新 worktree 上跑腳本仍與提交的 commit 逐位元相同。審查者另外指出一個細節：環境完全不存在時，`uv run --no-sync` 仍會建一個空的 venv 目錄。沒有處理，檢查模式本來就預設在開發環境裡跑。

第一輪之後我沒有先跑四個版本就送複審，而是只跑 3.12 當早期檢查（`048e44f`：4329 passed、114 skipped、0 failed）；四個版本在最後一輪審查的同時，跑在最終的 commit 上。

### 給 W7 的事

- W7 的分支要 rebase 到這個分支上；衝突時 README、`docs/assets/readme/`、`pyproject.toml` 的 description 與 keywords、兩個 plugin 檔的 description 取 W7 的版本，`name` 欄位取這裡的（plugin 與 marketplace 都是 `mlverify`）。
- W6 與 W7 之間，README 的 hero 圖是機械替換的結果：大標題從 3 個字母變成 8 個，會超出版面。兩個 PR 要接著合，或把 W7 疊在 W6 上一起看。
- `.github/social-preview.png` 還是舊名字與舊介紹（二進位檔，腳本不掃）。要重畫；換上 GitHub 的 social preview 是對外動作。
- 安裝指令是 `/plugin install mlverify@mlverify`；repo 還沒改名，所以 `marketplace add` 的參數仍是 `eric20041027/Vision-contest-pipeline`。
- `--help` 的第一行與 W7 的主句不同（裁決 19），W7 決定要不要統一。

### 給 W9 的事

升級說明要寫的（從 0.18 升到 1.0 的人要自己做，腳本不替使用者做）：

1. **指令與套件**：`vcp` → `mlverify`；`import vcp` → `import mlverify`；`python -m mlverify`。訓練腳本裡 `from vcp.train import …` 要改。
2. **資料根目錄**：預設從 `C:/vcp-data`、`~/vcp-data` 變成 `C:/mlverify-data`、`~/mlverify-data`。只剩舊目錄時指令 FAIL `renamed:`，三條路：搬目錄、設 `MLVERIFY_DATA_ROOT`、給 `--data-root`。目錄裡的舊紀錄不用改，照樣讀。
3. **環境變數**：`VCP_DATA_ROOT`、`VCP_CONFIGS_ROOT`、`VCP_RUN_ID`、`VCP_ATTEMPT`、`VCP_CODE_TRACE` 改成 `MLVERIFY_*`；只設舊的會 FAIL `renamed:`。訓練腳本讀的 `VCP_SEED` 現在是 `MLVERIFY_SEED`，這一個沒有檢查，讀舊名字只會讀到空值（開放待辦第 1 項）。
4. **訓練 venv**：每個訓練 venv 裡的 editable 重裝成 `mlverify`。留著舊的 `vcp 0.x` 會 FAIL `mlverify_mismatch:`。
5. **PostgreSQL 索引**：schema 從 `vcp_provenance` 變成 `mlverify_provenance`。舊 database 會得到 `mismatch:`；換一個乾淨的 database 再 `provenance rebuild`。
6. **Claude Code plugin**：移除 `vcp@vision-contest-pipeline`，裝 `mlverify@mlverify`；skill 的名字從 `/vcp:vcp-…` 變成 `/mlverify:mlverify-…`。
7. **打過舊比賽的人**：`projects/` 裡的比賽程式碼仍然 import `vcp`，要再跑就用那場比賽釘在 tag 的 worktree。
8. **這個 repo 的開發環境**：測試用的環境變數改成 `MLVERIFY_TEST_PG_*`、`MLVERIFY_REALDATA_ROOT`、`MLVERIFY_REALDATA_CONFIGS`；只設舊名字時，PostgreSQL 與真實資料的測試會 skip。

CHANGELOG 的 1.0.0 條目要列的（接在 W2「給 W9 的變更清單」後面）：

- 新增：命令列被拒絕時的 `VERDICT cmd=usage status=ABORT reason="usage: …"`（exit 仍是 2）。console script 的 entry point 從 `cli:app` 變成 `cli:main`。
- 改名（寫入端一律新名字，讀取端新舊都認）：紀錄的版本欄位 `mlverify_version`；融合 run 的 `framework: mlverify.fuse`；匯出目錄 `.mlverify-code/`；命令紀錄 `logs/mlverify-<日期>.jsonl` 與每列的 `logger: mlverify`；Mermaid 圖第一行的字樣；提交台帳 `source: mlverify`；root 標籤 `dist-mlverify` 與證據名 `code.dist-mlverify`。
- 改名（沒有舊名字的讀取）：`reason=` 的字 `vcp_mismatch:` → `mlverify_mismatch:`；VERDICT 欄位 `child_vcp=` → `child_mlverify=`；`disk_evidence=vcp` → `disk_evidence=mlverify`；直接丟基底例外時的 `reason=VcpError: …` → `reason=MLverifyError: …`；`artifact status --json` 的鍵 `vcp_version` → `mlverify_version`；console 與 stderr 的前綴 `[vcp]` → `[mlverify]`；PostgreSQL 的 schema、版本標記與 writer lock key。
- 行為：訓練 venv 裡舊名字的發行版一律 `mlverify_mismatch:`（訊息的最後一句也變了）；無法解析資料根目錄時 stderr 不再有 traceback。
- 不變：`IDENTITY_PREFIX`（`vcp-code/1`），所以同一份程式碼的快照 id 不變。

push 之後要問使用者的：branch protection 的必要檢查（job 名稱沒有因為改名而變，但 W1 與 W5 改過、加過 job）；GitHub repo 要不要改名（改了之後 `pyproject.toml` 的五個網址、兩條 README 替換規則、兩個 plugin 檔的 `homepage` / `repository`、`SECURITY.md` 的連結、skill 與文件裡的 `Vision-contest-pipeline` 都要手改，腳本的替換碰不到它們）。

### 開放待辦

1. **`MLVERIFY_SEED`**（審查 I3）：`train run --seed 7` 只把種子設在新名字上。還在讀 `VCP_SEED` 的訓練腳本拿到空值，照自己的預設訓練，`run.yaml` 卻記著 `seed: 7`。工具不讀這個變數，所以沒有 `renamed:` 可以擋。可能的做法：同時設舊名字（違反「只寫新名字」）；在舊名字上放一個一讀就看得出問題的值；`train run` 掃程式碼快照裡有沒有舊名字的字面值並 WARN；或只寫進升級說明（現況）。要使用者決定。
2. **文件把舊版本也叫 `mlverify`**（裁決 7）：`CLAUDE.md`、skill、交接文件與幾則訊息裡的「0.17 以前的 mlverify」「舊 mlverify」，指的其實是當時叫 `vcp` 的版本。`CLAUDE.md` 開頭的新段落說明了這件事。要更精確就得逐句加遮罩。
3. **這台機器還沒搬**：`C:/vcp-data` 還是舊名字。改名後不帶 `--data-root` 的指令在這台機器上都會 FAIL `renamed:`，直到搬目錄或設 `MLVERIFY_DATA_ROOT`；搬了之後，裁決 20 遮住的那幾處機器路徑與腳本的 `masks` 要跟著改。其他 worktree（各版本的 RSNA 工作區）仍用舊版的 `vcp`，它們的預設資料根目錄仍是 `C:/vcp-data`：兩邊共用一個目錄時，要用環境變數而不是搬目錄。
4. **`version` 這類不讀資料根目錄的指令**，只設了舊的環境變數時不會 FAIL，只是不寫命令紀錄（W4 的行為，改名後才看得到）。
5. **沒有驗證的**：Linux 與 macOS；`core.autocrlf` 的 checkout（patch 會跟著檔案的換行，只有單元測試）；真的 PostgreSQL（舊 schema 的拒絕與新的 lock key 只有假連線的測試；這台機器沒設 `MLVERIFY_TEST_PG_*`）；其他五張 visual guide 圖只估算過寬度，沒有實際算繪。
6. **腳本什麼時候刪**：它與它的測試留在 repo 裡，1.0.0 發版之後就沒有用途。刪掉時 `test_a_renamed_checkout_holds…` 這個守門測試也會一起消失；要不要留一個不依賴腳本的版本，到時再定。
7. W4 一節「W6 要接手的事」逐項的結果：手改清單七處（五處改成改名前後都成立的寫法，`cli.md` 與 `legacy.py` 用 patch）；契約字串四項（計畫裁決 1 到 3）；「寫入端常數都是新名字」的一次性檢查（`test_every_writer_name_carries_the_package_name_and_not_the_other`，含 lock key）；重建核心 venv（裁決 18；各訓練 venv 是使用者的事）；`tests/integration/conftest.py` 的 skip 理由（只剩舊目錄時說出來）；機器上設了舊環境變數時的測試（`helpers.clear_tool_env`）；`tests/backup_fixtures.py`（裁決 23）；`train/run.py` 的環境變數名接到常數。

## W7 定位、README 與 hero 圖

草稿 2026-11-24 寫在分支 `docs/agent-first-readme`（`8bcd5e7`，疊在 W5 上），用的是改名之後的名字，所以在那條分支上 README 說的命令還不存在。2026-11-27 疊到 W6 上：兩個內容 commit（`325dd0d` README、`9332c89` 套件與 plugin 的說明）cherry-pick 過來，衝突取草稿的版本；草稿的後記 commit 不搬，本節取代它。原本的草稿分支改名 `docs/agent-first-readme-draft` 留著，`docs/agent-first-readme` 指向新的一條。

12/7 之後 W6 那個「腳本的輸出」commit 會在最新的 main 上重新產生（見 W6 一節），W7 的 commit 要跟著 rebase 到新的 W6 上：衝突時 README、`docs/assets/readme/`、`.github/social-preview.png` 取 W7 的版本；改名腳本的遮罩（`e54cbe9`）跟著 W7 一起搬：改名後的守門測試靠它認得 README 裡講舊名字的那幾句。

2026-12-08，W6 重新產生並推上去之後（#80），本分支的 8 個 commit 照上一段接到新的 W6 上。沒有衝突，每個 commit 的改動與原本相同。本節引用的 hash（`8bcd5e7`、`325dd0d`、`9332c89`、`e54cbe9`、`c3a330d`）屬於沒有 push 的本機分支，在 GitHub 上找不到；遮罩那個 commit 的標題是 `chore: keep the marketplace's new name, hold the READMEs' sentences about the old name`。接上去之後重新驗的（這一段寫進來之前的那棵樹）：

- Linux 全套（WSL，Ubuntu 26.04、系統的 Python 3.14.4）：4332 passed、124 skipped、0 failed。
- Windows（3.12）：讀到這次改動的檔案（README、`pyproject.toml`、兩個 plugin 檔、改名腳本）的 16 個測試檔，439 passed、3 skipped。全套交給 CI。
- `ruff check .` 與 `ruff format --check .` 乾淨；改名腳本的 `--check` exit 0。
- `uv build`、`scripts/check_dist.py`（3.11 到 3.14 四個版本的 smoke）、`twine check --strict`；兩份 README 的 `audit_readme.py`；`claude plugin validate` 對 plugin 與 marketplace。
- 沒有重做：下面的查核（README 的內容沒有變）。

### 草稿做了什麼（2026-11-24）

- 兩份 README 依 spec §4.7 重寫：主句「Your agent trains. MLverify decides which score counts.」與副句（影像比賽、沒有 agent 也能用）；agent 的賣點移到「What you get」第一點；新增「Working with a coding agent」一節，用 quickstart 最後一步 `next` 的真實輸出；明寫目前只支援影像（`Sample.views` 至少一個、`DatasetCard.image_root` 必填），表格、文字、K-fold、時序切分在 2.0；「Try it in two minutes」先 `pip install`，clone 改成第二條路（本機實測 89 秒，標題從「60 秒」改掉）；比較表加「Claude Code competition plugins」一列，只寫四點；「Status and roadmap」寫成 1.0.0rc1 的狀態，加「Coming from vcp」一段。
- hero 圖兩個語言重畫：保留原本的配色、左側色條與底部流程列，標題換成 MLverify 與主句，右邊的終端機是「agent 說候選贏了 → `eval judge` 判 FAIL」，數字取自 `CANDIDATE_ACCURACY = 0.80` 的實際輸出。分節圖改成五張：新增 `section-02-agent.svg`，原本的 02 到 04 改名為 03 到 05。
- `pyproject.toml` 的 description 與 keywords、兩個 plugin 檔的 description 與 keywords 改成新定位。
- 草稿交給一個獨立代理逐條對程式碼查過一次：約 95 條屬實，2 條錯誤、18 條說過頭、9 條要等改名或上傳才成立、3 條無法查證；全部採納後重寫。最嚴重的是「agent 繞不過的規則」這類說法，當時改成「看得到的捷徑命令拒絕；擋不了的留紀錄」。

### 疊到 W6 之後改了什麼（2026-11-27）

1. **W2 讓五處說法過時**（W2 一節「W7 要接手的事」列的那五處，都改了）：
   - 開頭第二段：「只留紀錄」的例子大多變成拒絕了。現在列出命令拒絕的（量過才寫的主張、同一份預測換個 run id、換種子重判、沒理由開封存子集、沒通過就 stage），再說量過的預測檔被換掉時主張判無效，最後才是「擋不了的留紀錄」（判決、開封、換檔、上傳）。
   - 「Why」表格：判決那一格改成「同一批讀數不能換種子重判，第五個候選通過時前四個失敗的都在」；stage 那一格加上 `failed_candidate:` 與 `unjudged_candidate:`（主張失敗或量過沒判的 run 不能改用 baseline 身分 stage）。
   - 狀態表的 ABORT 列：拿掉「少數拒絕也在這裡，例如封存子集」（現在是 FAIL），改列實際還在 ABORT 的：等鎖逾時、磁碟快滿、缺輸入或 plugin、沒登記的名字、對不上的 plan、錨點重現不出來、預期外的例外。
   - 打錯選項那一句：現在也有 `VERDICT cmd=usage status=ABORT`。
   - Status 一節的承諾：補上「MINOR 可以新增擋捷徑的拒絕，各帶新的 `reason=` 字」。
2. **W6 的改名**：
   - 連結到視覺導覽改成 `docs/guides/MLVERIFY_VISUAL_GUIDE.md`。
   - 「Coming from vcp」補上三件事：訓練環境要把 `vcp` 換成 `mlverify`；訓練腳本要改讀 `MLVERIFY_SEED`（唯一沒有命令能檢查的名字）；plugin 現在是 `mlverify@mlverify`。
   - RSNA 那一段加一句：`projects/rsna-knee` 的程式碼 import 的是舊名字，當紀錄讀，要執行用那場比賽釘住的版本。
   - marketplace 的名字：cherry-pick 取草稿版本時把 W6 改好的 `mlverify` 蓋回 `vision-contest-pipeline`，改回 `mlverify`（README 的安裝指令 `mlverify@mlverify` 才對得上）。
   - 改名腳本多四個遮罩：兩份 README 裡講舊名字的那幾句（「Coming from vcp」一整條、RSNA 那段的「then called vcp」），讓守門測試認得它們。
3. **repo 還沒改名**：草稿把 GitHub 網址、`marketplace add` 的參數與 clone 後的目錄都寫成 `eric20041027/mlverify`。repo 改名前那些網址全是 404（改名後舊網址會轉址，反過來不會），所以改回 `eric20041027/Vision-contest-pipeline`。repo 改名時要改的地方列在「給 W9 的事」。
4. **測試數 badge**：4176 → 4333。
5. **`.github/social-preview.png` 重畫**（W6 審查的 M8）：照原圖的版面與配色（左側色條、大標題、標籤列、終端機），標題 MLverify、主句、副句、四個標籤（leak checks、pre-registered claims、sealed holdout、submission ledger），終端機是 `verdict=FAIL bases_positive=0`，與 hero 的例子一致。用 Pillow 畫的 1280×640 PNG；腳本沒進 repo（舊圖也沒有）。換成 GitHub 的 social preview 是對外動作，使用者自己做。

`docs/assets/readme/` 的圖與草稿逐位元相同，沒有再改。

### 驗證

都在 Windows 上、這條分支的最後一個 code commit 之後：

- quickstart 重跑三個版本（PASS、`CANDIDATE_ACCURACY = 0.80` 的 FAIL、最後一步的 `next`），README 引用的每一行逐字對得上（標了 `…` 的省略除外）。
- 兩份 README 各 57 個頁內錨點與相對連結全部存在；`audit_readme.py` 通過。
- `uv build` + `scripts/check_dist.py --smoke 3.12` + `twine check --strict` 通過；`claude plugin validate` 對 repo 根與 `.claude` 都通過；`mlverify --help` 的第一行是新的一行介紹。
- 改名腳本的 `--check`（含 `uv lock --check` 與 ruff 的唯讀檢查）exit 0：README 裡講舊名字的句子都有遮罩。
- 全套測試（3.12）：4333 passed、114 skipped、0 failed。只跑 3.12：W7 沒改程式，只改了 README、套件與 plugin 的說明、圖，以及改名腳本的四個遮罩（腳本的測試另跑，79 passed）；四個版本的結果沿用 W6 的 `c3a330d`。

### 查核

2026-11-27 交給一個獨立代理，用真的 CLI 在暫存的資料根目錄上逐條重演（第一次用 Fable，撞到用量上限中斷；換 Opus 從頭做完）。4 項不成立，全部採納：

| # | README 原本說的 | 實際 | 處置 |
|---|---|---|---|
| 1 | 第二段：同一份預測換個 run id 會被拒絕 | 只有「主張寫下之前就在別的 run id 量過」時預登記拒絕（`already_measured:`）；主張之後才換 run id 量的，ingest、measure 都放行，判決是 `verdict=INVALID`（`measured_as_another_run`），exit 0 | 改寫：拒絕的是「候選的預測已經量過（不論哪個 run id）才寫的主張」；主張之後換 run id 量，或量過的檔被換掉，主張判 INVALID |
| 2 | 狀態表：缺少輸入是 ABORT | 大多數缺少的東西是 FAIL `not_found:`（run、主張、預測檔、dataset card），沒有 `submit.yaml` 是 FAIL `no_profile:`；ABORT 只有缺 plan、缺 plugin；沒登記的指標是 ABORT、不存在的 run id 是 FAIL；`data split` 有兩種拒絕是 ABORT（plan id 已用過、`--group-from-audit` 之前沒跑 audit） | FAIL 列補上「指定的東西不存在（`not_found:`）」；ABORT 列改成「缺 plugin 或 plan、沒登記的名字（指標、匯入器）」，並寫出那兩種拒絕 |
| 3 | 本機 checkout 當 marketplace 是原地載入，`git pull` 就會更新 skill | marketplace 是原地讀，plugin 卻是裝成一份有版本號的複本；這台機器裝的是 `vcp@vision-contest-pipeline` 0.9.1，跟 checkout 的 12 個檔不同 | 改成「plugin 裝的是複本，`git pull` 之後要 `claude plugin update mlverify@mlverify` 並重開」 |
| 4 | 「Coming from vcp」：舊的 `VCP_*` 會讓命令停下；只有 `VCP_SEED` 沒有命令能檢查 | 只有會讀那個變數的命令才停（有 `--data-root` 時 `VCP_DATA_ROOT` 不讀；`VCP_RUN_ID` 不擋 `eval status`）；`train run` 只給子程序 `MLVERIFY_*`，訓練腳本自己讀的任何 `VCP_*` 都一樣靜靜拿到空值 | 改成「會讀到它的命令會停下」，以及「訓練腳本自己讀 `VCP_SEED` 或其他 `VCP_*` 的要改，沒有命令能替你檢查」 |

不算發現（發版時才成立）：`__version__` 與 `plugin.json` 還是 0.18.0，所以「MLverify 目前是 1.0.0rc1」與「changelog 的 1.0.0 條目」現在還不成立。

查核者確認屬實的：README 引用的輸出逐字相同；`already_measured:`、`already_judged:`（換 `--seed` 或 `--resamples`）exit 1，同樣參數再判是附加一列；封存子集沒有 `--unseal` 或沒有理由是 FAIL，每次開封記在 `splits/<plan>.unseal.jsonl`，`final` 報 `holdout_unseals=`；stage 的 `not_admitted`、`reason_required`、`failed_candidate`、`unjudged_candidate`、`past_deadline` 都 FAIL，probe 帶理由會 stage、理由在台帳裡；換掉量過的檔時 ingest WARN `prediction_replaced=`、判決 INVALID、`history.jsonl` 多一列；第 1、3、4、6、7 關與「沒 stage 就記上傳」都被命令拒絕，第 2 關與 verify 不擋（照 README 說的）；`final` 之後 stage 與 record 都是 `locked:`；`next` 只寫命令紀錄；usage VERDICT（有 `--json` 時到 stderr）；low_disk、錨點護欄、plan 不符、缺 plugin 是 ABORT；`renamed:`、舊的 `vcp-data` 預設、venv 裡的 `vcp` 都照 README 說的拒絕；plugin、marketplace、十個 skill 的名字與兩個鏡射；兩種語言說的內容一致（除了第 2 項那一處用字，已一起改）。

### 執行期的裁決

1. **README 的網址用現在的 repo 名**（上面第 3 點），不等 repo 改名。
2. **`--help` 的第一行不跟主句統一**：維持 W6 裁決 19 的「leak checks, sealed holdouts and pre-registered claims for image contests」。它與 `pyproject.toml` description 的後半句相同；主句是給人看的口號，`--help` 是說明這個工具做什麼，兩者分開。
3. **social preview 用 FAIL 的例子**，跟 hero 同一個故事；原圖是 PASS。
4. **草稿的後記不搬**：它的內容濃縮成本節「草稿做了什麼」，草稿時記下的開放待辦逐項對過現況，寫在本節最後。
5. 草稿時的裁決照舊（hero 用 FAIL、新增 agent 一節與第五張分節圖、quickstart 下載網址釘在 tag、PyPI 動態 badge、比較表不點名三個外掛）。

### 圖改成開放式排版（2026-12-08）

使用者給了兩條版面規則，要 README 照著改：

1. 不用側邊強調色卡片、圓角矩形容器、重複的網格卡片與懸浮陰影；用留白、對齊、字級與細分割線分出層級。
2. 不用沒有意義的漸層、發光、玻璃擬態、裝飾幾何、膠囊標籤與氾濫的線性圖示；每個視覺元素都要表達資訊。

改在分支 `docs/readme-open-layout`，疊在 `fix/pre-1.0-format` 上，是整疊的最後一條：`9b107f0`（圖、`<picture>`、PyPI 的替換規則、測試）與 `4dec4c8`（徽章）。

| 哪裡 | 原本 | 現在 |
|---|---|---|
| 十二張 SVG | 整張圖鋪一塊圓角底板（`rx` 20 或 24，`#F4F6FA`） | 沒有底板，字直接落在頁面上 |
| hero 右側的範例 | 白底、圓角、有邊框的終端機卡片 | 同樣七行字，沒有框；標題列下面一條細線，輸出與結論之間一條細線 |
| 分節圖 | 底板裡的編號、標題與右側的一行證據 | 上緣一條細線，右側那一行的基線對齊標題 |
| README 開頭 | 五個 shields 徽章 | 一行文字連結 |

**裁決**

1. **圖的左右邊界貼齊內文**（x 從 0 到 1200；hero 的大標題是 -4，抵掉字形左邊的空白）。有底板時 64 的內縮是卡片的內距；底板拿掉之後，內縮會讓圖裡的字比下面的內文往右偏。
2. **每張圖多一個 `-dark.svg`，README 用 `<picture>` 加 `prefers-color-scheme` 選檔。** 沒有底板的圖在深色頁面上要換顏色，`<picture>` 是 GitHub 文件記載的、依主題指定圖片的寫法（2022-08 起）。**還沒驗證的**：只在本機瀏覽器看過，沒在 GitHub 上看過。GitHub 的主題與系統設定不同時拿到哪一個檔、手機 App 的深色模式拿到哪一個檔（有一份外部說明寫 App 一律回報亮色），要等這條分支推上去之後實際看；拿錯檔的話字會跟頁面接近同色。暗色檔是亮色檔換四個顏色（`#14213D→#E6EDF3`、`#52607A→#9AA4B2`、`#1F5FBF→#6EA8FE`、`#D5DBE5→#30363D`）；`tests/unit/test_readme_assets.py` 逐字比對，改圖要兩個檔一起改。同一份測試也擋住文字與線條以外的元素。
3. **PyPI 的說明頁只留 `<img>`。** `pyproject.toml` 多一條替換規則，刪掉 `<picture>`、`</picture>` 與 `<source>` 那幾行。PyPI 的頁面是白底（查過，沒找到它有深色主題的說明）；不刪的話，`srcset` 的相對路徑會留在說明裡（`check_dist.py` 會擋），系統是深色的讀者也可能在白底頁面上拿到暗色檔。
4. **徽章改成文字**（CI、PyPI、Python 3.11+、測試數、授權），取代上面第 5 點的「PyPI 動態 badge」。代價：CI 的狀態與 PyPI 的版本要點進去才看得到；測試數與授權原本就是靜態的字。這一項獨立一個 commit（`4dec4c8`），要改回來只要 revert 它。
5. **mermaid 流程圖留著**：它表達順序與兩條回頭的分支，方框是直角的。
6. **`.github/social-preview.png` 沒動**：它還有左側色條與一排標籤，但它不在 README 裡。要不要照同樣的規則重畫，問過使用者再做。（2026-12-09 使用者說「重畫 social preview」，重畫了，見 W9 一節「合併、tag 與上傳」。那時的圖其實已經沒有左側色條、標籤也是一行字，不合規則的是終端機那個圓角白框。）
7. **產生圖的腳本沒進 repo**：十二張圖共用兩個版型，這次用草稿區的腳本產生；之後手改也行，測試會看住亮暗兩份一致。

**驗證**

- 瀏覽器以 900px 與 360px 寬預覽兩個語言、兩種主題（Windows 的字型）。每行字的寬度量過：hero 左欄最寬 616、右欄從 772 開始；分節圖的標題最寬 668，右側那一行最早從 793 開始。
- 360px 寬時 hero 右側那七行小到讀不出來，改之前也一樣；同樣的內容在「Now make it fail」一節有文字版。
- `uv build`、`scripts/check_dist.py --smoke 3.12`、`twine check --strict` 通過；wheel 的說明裡六張圖都只剩 `<img>`，沒有 `<picture>`、`<source>`。
- `audit_readme.py` 兩份 README 都通過；`ruff check` 與 `ruff format --check` 乾淨。
- 新測試先紅後綠：加規則與 `<picture>` 之前 3 個失敗（兩份 README 各一個、替換規則一個）。
- 全套測試（Linux，Ubuntu 26.04、系統 Python 3.14.4）：4441 passed、122 skipped、7 failed。7 個都是 trace 的測試（`tests/unit/train/test_run_code.py` 六個、`tests/unit/backup/test_evidence_code.py` 一個），在基底 `68ced22` 上同一個環境裡同樣是這 7 個失敗：那是 W1 一節「push 之後 CI 找到的」Ubuntu 系統 Python 的問題，修正（`61cbec8`、`80863db`、`baed2bd`）已經在 main，這一疊本機分支還沒有，搬到 main 上時會帶進來。Windows 只跑了讀 README 與 `pyproject.toml` 的六個測試檔（105 passed）。
- 交給一個獨立代理審查這兩個 commit（替換規則會不會刪到別的行、測試會不會空過、二十四張圖的結構與顏色、兩份 README 是否同步、私人資訊）：五項都沒有發現。

**接到 main 上（2026-12-08）**

- `fix/pre-1.0-format` 先以 #84 合併（main `94e16cc`），這條分支再接上去。沒有衝突，`git range-diff` 三個 commit 都沒變。上面寫的 `9b107f0`、`4dec4c8` 是搬動前的本機 hash，沒推過；推上去的是 `cd7e2ea` 與 `28d7373`。
- 裁決 4 使用者看過了：同一天被問「頂端那一行用文字連結還是徽章」，答「用文字連結」。
- 在搬動後的 head 上重跑的檢查：
  - Linux 全套（Ubuntu 26.04、系統 Python 3.14.4）：4455 passed、124 skipped、0 failed，覆蓋率 96.41%。比 #84 的 head 多 5 個，是這條分支加的測試（`test_readme_assets.py` 四個、`test_check_dist.py` 一個）。上面那 7 個 trace 的失敗不見了，修正已經在基底裡。
  - Windows 3.12：`test_readme_assets`、`test_check_dist`、`test_quickstart_example`、`test_rename_to_mlverify`、`test_public_api`、`test_package` 六個檔 95 passed。
  - `ruff check`、`ruff format --check`、改名腳本的 `--check`、`uv build`、`check_dist.py` 加四個版本的 smoke（3.11 到 3.14）、`twine check --strict`、`claude plugin validate`、`audit_readme.py` 都過；wheel 的說明裡六張圖只剩 `<img>`。`examples/quickstart.py` exit 0，17 行 VERDICT 的命令與 status 跟 #84 的 head 相同。
- 沒重做的：瀏覽器預覽與獨立審查（patch 沒變）。Windows 全套交給 CI；macOS 沒有任何地方跑過。
- 推上去之後看了裁決 2 還沒驗證的那一項（#85 的分支頁，GitHub 網頁，沒登入）：
  - 系統亮色時六張都是亮色檔，系統暗色時六張都是暗色檔。頁面開著時切換系統主題，幾秒內換檔，不用重新載入。
  - GitHub 把每個 `<picture>` 包進它自己的 `<themed-picture>` 元素，這個元素照 GitHub 的主題設定改寫 `<source>` 的 `media`。頁面設成暗色、系統仍是亮色時，`media` 變成兩種系統主題都成立，拿到暗色檔；頁面設成亮色時變成 `not all`，拿到亮色檔。這是在頁面上改 `data-color-mode` 再讓元素重新掛上去試的，沒有用真的帳號設定試。
  - 還沒驗證：手機 App。

**給 W9 的事**：上面「每次發版要改」說的測試數 badge，現在是兩份 README 開頭那一行的「4,333 tests」與「4,333 個測試」。這條分支沒改這個數字，它在 main 上已經過時（Linux 現在是 4455）。

### 給 W9 的事

- 每次發版要改：兩份 README 的 quickstart 下載網址（`v1.0.0rc1`）、「Use it in a real contest」的 `pip install "mlverify==1.0.0rc1"`、「Status and roadmap」的版本、測試數 badge。
- rc1 上傳後，在乾淨環境照 README 的三行指令實際跑一次（目前驗的是本地 wheel）。只有 rc 時 `pip install mlverify` 會裝到 rc。
- **repo 改名**（對外動作，使用者決定）時要手改的 `Vision-contest-pipeline`：兩份 README 各 5 處、`pyproject.toml` 8 處（`[project.urls]` 與兩條 README 替換規則）、`.claude-plugin/marketplace.json` 1 處、`.claude/.claude-plugin/plugin.json` 2 處、`SECURITY.md`、`CONTRIBUTING.md`、`.github/ISSUE_TEMPLATE/config.yml`、`docs/guides/AGENT_SKILLS.md`、`docs/handover/HANDOVER.md`、三個 skill（`mlverify-contest-onboarding`、`mlverify-release-and-environments`、`mlverify-running-contests/operator-guide.md`）。skill 與文件裡 `../Vision-contest-pipeline-v<XYZ>-<contest>` 這類本機 worktree 目錄名是命名慣例，不一定要跟著改。改完 clone 後的目錄名也會變（README 的 `cd Vision-contest-pipeline`）。 2026-12-08 改了，連同這份清單沒列到的幾處，見 W9 一節「repo 改名」。
- 對外動作（使用者自己做或明確同意）：GitHub 的 About 與 topics、上傳新的 social preview。
- CHANGELOG 的 1.0.0 條目：README「Coming from vcp」說「完整清單在 changelog 的 1.0.0 條目」，那份清單在 W6 一節「給 W9 的事」。

### 開放待辦

草稿時記下的四項，逐項對現況：

- **`--plugin` 從目前資料夾匯入：已修（2026-12-05），見「rc1 前補的兩項」一節；README 已改寫。** 原本的狀況：`load_plugins` 只做 `importlib.import_module`，安裝出來的 `mlverify` 指令不會把目前資料夾放進 `sys.path`，所以 `mlverify … --plugin my_contest.metrics` 是 ABORT（`cannot import plugin`）；`python -m mlverify` 或設 `PYTHONPATH` 才匯入得到。README 照這個寫了；`CLAUDE.md` 的 `--plugin projects.<contest>.metrics` 用法也只在那兩種情況成立。1.0 前要決定：修程式（例如匯入失敗時改試目前資料夾），或只改文件。
- **拒絕落在 ABORT：已處理。** 封存子集改成 FAIL（W2）；`GuardrailError`、`PlanMismatchError`、`RegistryError` 留在 ABORT（W2 的裁決：它們是「命令沒辦法做它的工作」）；打錯選項現在有 VERDICT（W6）。README 的狀態表照這個寫。
- **擋不住的四條路：大多已擋。** 換 run id、`--replace` 後重判、換種子都擋了，失敗或沒判的候選不能當 baseline stage（W2）。還開著的繞道列在 W2 一節的開放待辦。
- **FAIL 之後 `next` 顯示 `admission ok`：已修**（W2 的 `next` 修正；0.80 的 FAIL 版本現在是 `gate 4 admission not_yet`）。

- **這台機器上裝的 plugin 是舊的**：`vcp@vision-contest-pipeline` 0.9.1（查核時看到的）。這個分支合併之後要 `claude plugin uninstall vcp@vision-contest-pipeline`、`claude plugin marketplace remove vision-contest-pipeline`，再照 README 裝 `mlverify@mlverify`。這是使用者自己的環境，沒有替你做。

## W9 `1.0.0rc1` 與 `1.0.0` 的發版

計畫：`docs/superpowers/plans/2026-11-27-mlverify-1-0-w9-release.md`。分支 `chore/release-1.0.0rc1`，疊在 `docs/agent-first-readme`（W7）上。本地只做到「發版 commit 準備好」；push、打 tag、上傳都在 12/7 之後，每一步要使用者同意。

### 做了什麼（2026-11-27）

- `chore(release): v1.0.0rc1`：`__version__`、`plugin.json` 的 `version`、`test_package.py` 的 `EXPECTED_CANDIDATE_VERSION` 都是 `1.0.0rc1`。
- `CHANGELOG.md`：表頭的「版本規則」改成 1.x 的規則（承諾的契約、MAJOR、MINOR、PATCH、候選版，0.x 的規則留一條說明）；新增 `## [1.0.0rc1] - 未發版` 條目：承諾的契約、從 0.18 升上來的十步、Added / Changed（W1 到 W7 的契約變更，W2「給 W9 的變更清單」全部收進去）、讀舊紀錄、留到 1.0 之後與還開著的捷徑。
- 同一套規則寫進 `CLAUDE.md` / `AGENTS.md` 的「版本」一節與 release skill；`HANDOVER.md` 的版本表與現況、`CODEX_PROMPT.md` 的 1.0 一條；兩份 README 改指「1.0.0rc1 條目」。

### 驗證

都在 Windows 上：

- 四個版本的全套測試（`72d89b7`，兩個版本同時跑）：3.11、3.12、3.13、3.14 各 4333 passed、114 skipped、0 failed。查核之後的修正只改文件。
- `uv build` 出 `mlverify-1.0.0rc1-py3-none-any.whl` 與 `mlverify-1.0.0rc1.tar.gz`；`scripts/check_dist.py --smoke 3.11 --smoke 3.12` 與 `twine check --strict` 通過；`claude plugin validate` 對 repo 根與 `.claude` 都通過（plugin 版本 `1.0.0rc1`）。
- `mlverify version` 印 `1.0.0rc1+g<commit>`；`test_package.py`、`test_skills_plugin.py` 確認 `__version__`、安裝 metadata、CHANGELOG 最新條目、plugin 版本一致。
- 改名腳本的 `--check` exit 0（新條目在 CHANGELOG 第一個 `## [` 之後，是歷史）；`CLAUDE.md` 與 `AGENTS.md` 相同、兩個 skills 目錄相同。

### 查核

一個獨立代理（Opus）對照程式碼與真的 CLI 查 CHANGELOG 的表頭與條目，並用 v0.18.0 的程式寫出一個資料根目錄、再用 1.0.0rc1 讀。9 項不對或漏了，全部採納：

1. **升級少一步**：照 0.18 的提示換檔、重量、重判得到的 PASS，下一次 `eval judge` 會記 INVALID `prediction_replaced`（實測）。補成升級第 8 步。
2. **plugin 的步驟裝不起來**：移除舊 marketplace 之後沒有 marketplace 提供 `mlverify@mlverify`。補上 `marketplace add`。
3. **命令名寫錯**：版本鍵的改名在 `artifact show` 的 VERDICT 與 `artifact create/show/lineage --json` 的 manifest，不是 `artifact status --json`。
4. **`dist-vcp` 的互換說過頭**：只在消耗授權時成立，`authorize --free` / `--set` 不互換（W4 的後記早就要求寫進升級說明）。補成升級第 9 步。
5. **`history.jsonl` 那一句擺錯**：0.18 只寫不讀，1.0 的 `eval judge` 才開始嚴格讀它，所以是新的拒絕，不是行為改變。移過去並寫全。
6. **漏列的契約變更**：`next` 的 `reason=` 字（`ambiguous_test:`、`ambiguous_plan:`、`unknown_metric:`）與欄位（`unreadable_runs=`、`unreadable_profiles=`）；`code verify --dir` 兩個匯出目錄都在時 `invalid:`；開封存子集台帳的 `caller` 改成新名字；嚴格快照路徑的寫入拒絕改成 ABORT `code_unavailable:`（`cause=unwritable`，查核者讀程式得出，我對過 `snapshot.py` 與 W2 的 `4eda8ac`）；新字 `renamed:` 沒列。都補上。
7. **`already_measured:` 的 `run=` 說太寬**：只有「同一份預測在別的 run id」那一種帶。改窄。
8. **版本規則在不同文件不一致**：`CLAUDE.md` / `AGENTS.md` 與 release skill 的 MAJOR 少了「產物的佈局與 manifest、紀錄與台帳的形狀」；`CODEX_PROMPT.md` 仍說契約項與條目「未做」；`HANDOVER.md` 指向的 W9 一節當時還沒寫（本節就是）。都改了。
9. **「留到 1.0 之後」不完整**：漏了附錄 A.3 第 17 項（VCP-015、032、033，2.0，spec 要求寫明「現況即契約」）；「附錄 A.3」沒說是哪份文件；`--resolve-views` 是 1.x 的 MINOR，只有「改預設」是 2.0。都改了。

查核者確認屬實的：v0.18.0 寫出的資料根目錄（quickstart、融合、程式碼匯出、圖、備份 push / verify）用 1.0.0rc1 讀，`eval status/report`、`train status --verify`（與 0.18 相同）、`code verify --id/--dir`（`.vcp-code`）、`artifact status/show/verify`、`next`、`backup status/verify`、`data validate`、`gc scan` 都讀得動；新的備份清單兩種命令紀錄都收、圖的覆寫認舊字樣；0.18 建的 SQLite 索引在 1.0.0rc1 的 `status`、`verify-index`、`sync` 都過；訓練 venv 的規則、環境變數、usage VERDICT、`SealedSubsetError` 是 FAIL、`already_judged:`、σ_p 可以換 seed 重估（還開著）、`local_only=` 等還沒做——都照條目說的。沒查的：真的 PostgreSQL、Linux / macOS、PyPI 安裝、真的跑 plugin 命令、需要測試資料集的捷徑。

**查核者的越界**：它在設好防護之前跑了一次 0.18 的 `vcp version`（沒給 `--data-root`），可能在 `C:/vcp-data/logs/vcp-2026-11-27.jsonl` 附加了一行命令紀錄（它要確認時讀取被擋）。命令紀錄是只增的檔，這一行不影響任何結論；我沒有去動那個檔，留給使用者決定。

### 執行期的裁決

計畫的 5 條照做。另外：

6. **交接文件只改版本那幾行**：`HANDOVER.md` 與 `CODEX_PROMPT.md` 其餘內容仍是 0.18 時的現況（程式碼地圖、待辦），全面改寫是 1.0.0 之後的文件工作。
7. **條目裡「訊息措辭與人看的輸出不在承諾內」**：0.x 的 PATCH 規則本來就把訊息措辭當成可以改的，這裡寫明。Python API（`Session`、`MaterializedReader`、`ArtifactWriter`、各登記表的 `register_*`）在不在承諾內，spec 沒說，條目也沒寫：問了使用者，2026-11-27 決定算進來（見下一節）。

### Python API 算進承諾（2026-11-27，使用者決定）

- 清單：`docs/reference/python-api.md`，每個承諾的名稱連同參數（名稱、種類、是否必填、預設值）、欄位與 Protocol 成員。`tests/unit/test_public_api.py` 從程式碼產生同一份清單、跟文件比對；公開 API 一變就失敗，訊息說先判 MAJOR 或 MINOR、再 `--write` 重寫。故意把 `Session.note` 的參數改名、把容器預設值換掉、把 dataclass 改成 `kw_only`，測試都抓得到（試過）。3.11 到 3.14 產生的清單相同（不記型別標註，標註的字串在各版本長得不一樣）。
- CHANGELOG 表頭的「版本規則」、條目的「1.0 承諾的契約」與 Added、`CLAUDE.md` / `AGENTS.md`、release skill、兩份 README 都寫進去。
- 查核（Opus，唯讀、在 scratch 裡動手證明）找到 7 類問題，都改了：原本承諾十二個登記表，但只有六個到得了（`--plugin` 只出現在 `data diff`、`eval`、`fuse`、`submit stage` / `verify`、`next`）；Protocol 上的類別預設值到不了插件（`register_metric` 沒有 `higher_is_better` 就拒絕），清單卻寫成有預設值；`SigmaContext` 的欄位型別與命令參考的 `ArtifactWriter` 範例用的 `DatasetPaths` 沒列；容器預設值寫成 `...`、dataclass 變成只能用關鍵字給時測試看不出來；有條件的參數與回呼的呼叫方式沒寫；規則漏了「新增必填參數」與「Protocol 方法多一個框架會傳的參數」，「改呼叫的效果」跟 MINOR 的新增欄位互相矛盾。contracts.md 的任務契約漏了必填的 `pred_payload`，一併補上。複審（同一個查核者）：五項改對；「`eval` 都收 `--plugin`」誇大（`status`、`report` 不收）、`CLAUDE.md` / `AGENTS.md` 與 release skill 的 MAJOR / MINOR 漏了「新增必填欄位」「Protocol 方法多一個框架會傳的參數」與「使用者呼叫的」這個限定，都改了；分類函式只對改過的樣本呼叫、回傳空的 iterable 也交給內建判斷，寫進頁面。

裁決：

8. **承諾的範圍**：訓練腳本用的（`Session`、`MaterializedReader`、`Record` 與它們傳回的型別）、產物用的（`ArtifactWriter`、`reuse`、`ArtifactSpec` 等、`snapshot_inputs`、`authorization_input`、`DatasetPaths`）、`--plugin` 到得了的六個登記表（轉換器、指標、σ_p 方法、融合器、writer、impact policy）的 `register_*`、`get_*`、Protocol 與它們收發的型別（`Dataset`、樣本與 card、`SplitPlan`、`SigmaSpec`、預測）、`mlverify.core.errors`、`mlverify.core.time`、`__version__`。`projects/` 用到的 `mlverify.cli_common`、`load_plan`、`export_subset` 這類算內部：那是 repo 自己的比賽程式碼，跟著 repo 改。
9. **不列的**：任務、匯入器、匯出器、解碼器、稽核檢查、平台的登記表（用到它們的命令不收 `--plugin`，插件到不了；要開放就在之後的 MINOR 給那些命令加 `--plugin`、把 Protocol 列進清單）；切分策略（沒有登記函式）；`register_generated`（生成程式碼的登記表；命令參考與 train-submit-backup skill 提到它，但它不是十二軸之一，留到 rc 期間決定）；各登記表的 dict 本身；型別標註；docstring。
10. **透過類別方法取得的物件**（`Session.current()`、`DatasetAccess.open()`、`ArtifactWriter.create()`）：`__init__` 標成 internal、不承諾參數。一般類別在實例上設的屬性（`reader.ids`、`dataset.card`…）看不到，測試用一張表列出承諾的那幾個，並檢查類別的原始碼真的有設。
11. **改預設值算 MAJOR**：預設值改了，同樣的呼叫做的事就不同。容器與常數的預設值照實寫進清單（`frozenset` 依字面排序，免得隨 hash 順序變），其他物件寫成 `...`，那種改了測試看不出來、要人判。
12. **Protocol 的屬性一律必填**：插件不繼承 Protocol，類別上的值到不了它；清單上的 Protocol 屬性不寫預設值。所以 Protocol 多任何一個成員都是 MAJOR，「Protocol 的選用成員」這個 MINOR 類別拿掉了。
13. **清單看不出來的寫在頁面上**：σ_p 估計函式與 impact 分類函式被怎麼呼叫、`MaterializedReader` 的 `plan_id` 與 `subset` 要一起給、`subsets` 與 `roles` 恰好給一個。改它們算 MAJOR，測試抓不到。

### 12/7 之後的發版步驟

每一個對外動作（push、開 PR、改 repo 設定、打 tag、上傳、建 Release、貼文）都要使用者當下明確同意，或由使用者自己做。

1. **依序 push 與開 PR**（一條分支一個 PR）：`docs/mlverify-1-0-plan` → `feat/python-floor`（W1）→ `feat/next-command`（W3）→ `feat/legacy-name-reading`（W4）→ `build/pypi-release`（W5）→ `fix/pre-1.0-contract`（W2）。每個 PR 等 CI 綠再合併。W1 改了 CI job 的名稱（`Tests (<os>, py<版本>)`，七個），W5 多了 `Package (<os>)`：第一個 PR 跑起來之前，`main` 的必要檢查要在 repo 設定裡換成新名稱，否則 PR 會一直等不到舊名稱的檢查（repo 設定，使用者做或同意）。
2. **W6**：照 W6 一節「12/7 之後怎麼重跑」，把「腳本的輸出」commit 拿掉、其餘 rebase 到最新的 main、重跑腳本、commit、PR。
3. **W7**：rebase 到新的 W6 上（見 W7 一節），PR。
4. **PyPI 與 GitHub 的一次性設定**（使用者自己做，在第一個 `v*` tag 之前）：PyPI 的 pending publisher（project `mlverify`、owner `eric20041027`、屆時的 repo 名、workflow `publish.yml`、environment `pypi`）；GitHub 的 `pypi` environment（必要的核准者、只允許 `v*` tag）。
5. **W9 的發版 commit**：rebase 到 main；CHANGELOG 條目標題填上發版日（`## [1.0.0rc1] - YYYY-MM-DD`）；README 的測試數 badge 換成 CI 上的數字；PR、合併。
6. **打 tag 與上傳**：在合併 commit 上 `git tag -a v1.0.0rc1 -m "mlverify 1.0.0rc1"`、`git push origin v1.0.0rc1`。`Publish` 建置並檢查之後，在 `pypi` environment 核准（使用者），才上傳。
7. **上傳之後**：在乾淨環境照 README 的三行指令跑一次（`pip install mlverify` 在只有 rc 時會裝到 rc）；看一次 PyPI 頁面上的 SVG 有沒有顯示（W5 待辦）；`gh release create v1.0.0rc1 --verify-tag --prerelease --title "mlverify 1.0.0rc1" --notes-file <條目>`。
8. **GitHub 頁面**（使用者）：上傳新的 `.github/social-preview.png`，About 與 topics 照新定位。（2026-12-09 做完，見 W9 一節最後。）W10 的外掛清單投稿在 rc1 上傳之後。
9. **這台機器**（使用者自己的環境）：`C:/vcp-data` 要搬成 `C:/mlverify-data` 或設 `MLVERIFY_DATA_ROOT`（其他 RSNA worktree 仍用舊版，共用同一個目錄時用環境變數）；訓練 venv 重裝 `mlverify`；Claude Code plugin 換成 `mlverify@mlverify`（W7 一節）。
10. **repo 要不要改名**：使用者決定；改了之後要手改的清單在 W7 一節。2026-12-08 提前到第 6 步之前做了，改成 `eric20041027/mlverify`，見下面「repo 改名」一小節；第 4 步的「屆時的 repo 名」就是 `mlverify`。
11. **`1.0.0`**（rc 期間結束、2027-01-10 前）：`__version__`、`plugin.json`、`EXPECTED_CANDIDATE_VERSION` 改成 `1.0.0`；CHANGELOG 加 `## [1.0.0]` 條目（指向 rc1 的條目，加 rc 期間的修正）；README 的 `pip install "mlverify==…"`、quickstart 下載網址的 tag、「Status and roadmap」、「1.0.0rc1 條目」的說法；HANDOVER 的現況；同樣的 tag 與上傳步驟，GitHub Release 不加 `--prerelease`。發版當天的 Hacker News / Reddit 貼文屬於 W10。

### 發版 commit（2026-12-08）

#73 到 #84 都合併了，最後一條 #85 開著，CI 還在跑。使用者說「準備發版 commit」，先只在本機：分支 `chore/release-v1.0.0rc1`，疊在 #85 的 head（`5a5dcb1`）上，沒有 push。上面的步驟裡，第 1 到 3 步做完了，第 4 步（PyPI 的 pending publisher 與 GitHub 的 `pypi` environment）是使用者的，這是第 5 步。

`chore(release): v1.0.0rc1` 改了五個檔：

- `CHANGELOG.md`：條目標題填日期；補上 W1 一節留給這個 commit 的三行。三行放在 Changed 底下既有的分組裡，條目沒有 Fixed 一節：
  - 「新增的拒絕（用既有的字）」：`provenance graph --out` 打錯的長路徑前綴在每個 Python 版本都是 `out_not_absolute:`。
  - 「寫下或推導出的資料」：import 追蹤把 stdlib 目錄裡檔名是連結的檔算成 `stdlib`；同一毫秒寫下的兩列提交結果，後寫的算數。
- 兩份 README 開頭那一行的測試數：4,333 改成 4,459。
- `HANDOVER.md` 的「版本」與「測試」兩條、`CODEX_PROMPT.md` 第 4 條：原本寫發版 commit 還在本地分支，改成發版後的現況。
- 沒有動 `__version__`、`plugin.json` 與 `EXPECTED_CANDIDATE_VERSION`：#82 已經改成 `1.0.0rc1`。

裁決：

14. **日期填 commit 當天（2026-12-08）。** tag 要等使用者做完第 4 步。推這個 commit 的那天如果不是 12/8，先把 CHANGELOG 標題、`HANDOVER.md` 與 `CODEX_PROMPT.md` 的日期改成當天再推；commit 還在本機，改它不影響任何人。
15. **測試數取 CI 的 Linux job 通過的數目。** #85 的 head 上，`Tests (ubuntu-latest, py3.13)` 與 `py3.14` 都是 4459 passed、120 skipped（覆蓋率 96.42% 與 96.41%）；寫這一段時另外兩個 Linux job 與三個 Windows job 還在跑。本機 WSL 是 4455 passed、124 skipped：同一批測試，CI 少 skip 四個。Windows 的 skip 數不同，所以各 job 通過的數目不會全部相同；README 寫的是 Linux 的。這個 commit 沒有加測試，數字與 #85 的 head 相同。
16. **`HANDOVER.md` 寫「tag `v1.0.0rc1`」**，照以前每個版本的寫法（發版 commit 先寫，tag 打在它的合併 commit 上）。tag 還沒打。

驗證（Windows，3.12）：`ruff check` 與 `ruff format --check` 乾淨；改名腳本的 `--check` exit 0；`CLAUDE.md` 與 `AGENTS.md` 相同，兩個 skills 目錄相同；讀 CHANGELOG、README、plugin 與打包的七個測試檔 99 passed；`uv build`、`check_dist.py` 加四個版本的 smoke（3.11 到 3.14）與 `twine check --strict` 通過。Linux 的全套留到推之前跑，那時分支要先換到 #85 的合併 commit 上。

三行對過程式碼：`src/mlverify/code/trace.py` 的 `_stdlib_holds`、`src/mlverify/provenance/render_mermaid.py` 的 `_drive_inside`、`src/mlverify/submit/ledger.py` 的 `assign_scores`。沒有另外送審。

推之前要做的：#85 合併後把這條分支換到 main 的合併 commit 上；對一次其餘五個 job 的數字；跑 Linux 全套；照裁決 14 對日期。

同一天做完，使用者說「看 CI，接著推」：

- #85 合併（main `111261e`），這條分支的兩個 commit 換到它上面。兩棵樹相同，`git range-diff` 兩個 commit 都沒變。
- 七個測試 job 在 #85 的 head 上的數字：四個 Linux job（3.11 到 3.14）都是 4459 passed、120 skipped；三個 Windows job（3.11、3.12、3.14）都是 4481 passed、98 skipped。覆蓋率 96.41% 到 96.47%。README 的 4,459 是每個 job 都通過的數目。
- Linux 全套（WSL，Ubuntu 26.04、系統的 Python 3.14.4），在這條分支搬動前的 head 上：4455 passed、124 skipped、0 failed，覆蓋率 96.41%。
- 日期仍是 2026-12-08，沒有改。

### repo 改名（2026-12-08）

#86 開著時，使用者問 PyPI pending publisher 的 Repository name 該填哪個名字，並選了「先改名再發 rc1」。上面「12/7 之後的發版步驟」的第 10 步因此提前到第 6 步（打 tag）之前。

為什麼先改：

- PyPI 的 trusted publisher 比對的是推 tag 當下的 repo 名。PyPI 的文件（`docs.pypi.org/trusted-publishers/troubleshooting/`）寫明：repo 改名後設定還留著舊名字，上傳會被拒絕（`invalid-publisher`）。先改名，pending publisher 只要設一次。
- rc1 在 PyPI 頁面上的連結與圖片網址在上傳時就固定，之後改不了。

做了什麼：

- `gh repo rename mlverify`：`eric20041027/Vision-contest-pipeline` 改成 `eric20041027/mlverify`。本機的 `origin` 換成新網址（同一個 `.git` 底下的 worktree 共用這份設定）。
- `chore: point the project's URLs at the renamed repository`（`39ddba4`，加在 #86 的分支上），21 個檔。W7 一節「給 W9 的事」的清單之外，還有清單沒列到的 `.claude/README.md`、`CODE_OF_CONDUCT.md`、`docs/reference/cli.md`、`tests/unit/test_check_dist.py`、兩份 README 第 149 行的本機路徑範例，與 CHANGELOG 升級說明第 6 點的 marketplace 來源。CHANGELOG「從 0.18 升上來」加了第 15 點（repo 的名字、舊網址會轉址、`git remote set-url`）。
- 先改測試（`test_pypi_substitutions_use_raw_images_and_blob_links` 對舊的 `pyproject.toml` 失敗），再改 `pyproject.toml`。

留著舊拼法的：舊的 marketplace 名 `vision-contest-pipeline`（CHANGELOG 升級說明、`AGENT_SKILLS.md`、改名腳本的規則）、CHANGELOG 的舊條目、`HANDOVER.md` 裡現有 worktree 的目錄名 `Vision-contest-pipeline-v081-rsna`，以及 `CLAUDE.md` 列的歷史資料夾。

裁決：

17. **網址的修改加在 #86，不另開 PR。** 兩邊都改兩份 README 的第 10 行（CI 連結與測試數在同一行），分開做會衝突；`main` 的保護是 strict，分開也多一輪 CI。commit 仍然是分開的。代價：發版的 PR 不再只有發版 commit。
18. **skill 裡的 worktree 命名範例改成 `../mlverify-v<XYZ>-<contest>`，main checkout 寫成 `mlverify/`。** 新使用者 clone 下來的目錄是這個名字。這台機器上既有的目錄（`Vision-contest-pipeline/` 與各個 `Vision-contest-pipeline-v<XYZ>-<contest>`）沒有改名，也不需要改。
19. **日期仍是 2026-12-08。** 改名與這個 commit 都在同一天。這台機器的時區是 UTC−5，GitHub 上的時戳是 UTC，那邊已經是 12/9。

改名之後查到的（2026-12-08）：

- 舊網址 `github.com/eric20041027/Vision-contest-pipeline` 回 301，轉到新名字。tag `v0.18.0` 的頁面與 `exp/e5-rerun-prereg` 分支上的檔案連結（課程繳交的文件用的）都轉得過去。舊的 git 網址能 `ls-remote`。
- `raw.githubusercontent.com` 用舊名字也回 200（直接給內容，沒有轉址）；新名字回 200、`image/svg+xml`。
- `main` 的保護（strict、8 個必要檢查）、PR #86、分支 `exp/e5-rerun-prereg` 與 tag `v0.18.0` 都跟著 repo 過來。
- 打包後的 metadata（`uv build`）：`Project-URL` 與說明裡的連結都是新名字，舊名字 0 處。`check_dist.py`（3.11 與 3.14 的 smoke）與 `twine check --strict` 通過。
- 本機：`ruff check`、`ruff format --check`、改名腳本的 `--check`、`CLAUDE.md` 與 `AGENTS.md` 相同、兩份 skill 目錄相同、`claude plugin validate`（plugin 與 marketplace）、README 的稽核腳本都過。Windows 3.12 上讀這些檔的六個測試檔：98 passed。
- Linux 全套（WSL，Ubuntu 26.04、系統的 Python 3.14.4），在 `39ddba4` 上：寫這一段時還在跑。這個 commit 推上去之後，CI 的四個 Linux job 跑的是同一套測試。

之後不能做的事：這個帳號底下不要再建一個叫 `Vision-contest-pipeline` 的 repo。GitHub 的文件寫明，那樣舊網址就不再轉址，課程文件裡的連結會斷。

還沒做的（使用者的）：

- PyPI 的 pending publisher：Repository name 填 `mlverify`。先前若照舊名字建過，刪掉重建。
- GitHub 的 `pypi` environment：寫這一段時還不存在（2026-12-08 查 `environments`，改名前後都是 0 個）。同一天稍後使用者說「幫我建」，用 API 建了：必要核准者 `eric20041027`、只允許 `v*` tag。推任何 `v*` tag 之前再查一次（`gh api repos/eric20041027/mlverify/environments/pypi`）：沒有它就推 tag，GitHub 會在 job 第一次用到時自動建一個沒有保護的，上傳不會等人核准。
- About、topics 與 social preview（第 8 步）：2026-12-09 都做完了。homepage 換成 PyPI 頁、topics 18 個（W9 一節「設 About 與 topics」）；description 後來換成不含標語的那句，新的 social preview 由使用者上傳（同一節最後）。
- 這台機器上其他 clone 的 `origin` 還是舊網址，靠轉址能用。

上面那次 Linux 全套（`39ddba4`）後來的結果：4455 passed、124 skipped、0 failed，覆蓋率 96.41%。

### 發版前的資安掃描（2026-12-08）

使用者要求：推 tag 之前，用 GitHub 上的資安掃描專案把這個 repo 掃一次，掃過才發。掃的是 `bce570d`（#86 的 head）。修正在分支 `fix/pre-release-security`，疊在它上面。

用了什麼。版本都釘住；gitleaks 是 GitHub Release 的執行檔（下載後對過發行頁的 sha256），其餘從 PyPI 用 `uvx` 跑在各自的暫時環境，沒有裝進專案。沒有任何工具拿到 GitHub 的 token。

| 工具 | 版本 | 掃什麼 | 找到 |
|---|---|---|---|
| `pypa/pip-audit` | 2.10.1 | `uv.lock` 匯出的相依（含 extras 與 dev，38 個套件）與 `pyproject.toml` 重新解出來的（31 個），各對 PyPI 與 OSV 兩個資料庫 | lock 裡的 Pillow 12.3.0：PyPI 42 筆、OSV 62 筆。重新解出來的：0 |
| `PyCQA/bandit` | 1.9.4 | `src`、`scripts`、`examples`（41,343 行）與 `projects` | 109 筆：高 0、中 54、低 55 |
| `semgrep/semgrep` | 1.187.0 | 整個 tree（445 檔），規則 `p/python`、`p/security-audit`、`p/secrets`、`p/github-actions`，`--metrics=off`，跑在 WSL 的 `39ddba4`（與 `bce570d` 只差本後記） | 10 筆，其中 8 筆是沒釘的 action |
| `zizmorcore/zizmor` | 1.33.1 | 三個 workflow，`--offline --persona auditor` | 18 筆：沒釘的 action 8、checkout 把 token 留在 `.git/config` 5、其餘 5 筆是寫法 |
| `gitleaks/gitleaks` | 8.30.1 | 所有 ref 的 git 歷史（它回報掃了 1,521 個 commit；合併 commit 的差異用 `-m` 也掃），另掃工作目錄 | 歷史 0。工作目錄 6 筆，都在 `.venv` 裡 numpy 自己的測試檔 |
| `cisco-ai-defense/skill-scanner` | 2.3.2 | `.claude/skills` 的十個 skill，只跑不連網的規則分析（沒有 LLM、沒有雲端服務） | 十個都判 safe；10 筆 INFO，內容是 skill 沒寫 license 欄位 |

GitHub 自己的功能（2026-12-08 用 API 查）：secret scanning 與 push protection 開著，0 筆警示；Dependabot alerts 關著；private vulnerability reporting 關著；沒有 code scanning；Actions 的預設 token 是唯讀。

修了兩件：

- `chore(deps): lock Pillow 13.0.0`（`876a23a`）。漏洞清單裡有 JPEG、TIFF、FlashPix 解碼的堆積溢位、解壓縮炸彈檢查被繞過，與 `Image.open()` 就碰得到的 XBM 表頭 ReDoS，13.0.0 全部修掉。mlverify 的匯入器、稽核與 materialize 會用 `Image.open()` 打開資料集裡的每張圖，所以碰得到這些程式碼。從 PyPI 新裝本來就解到 13.0.0（`pillow>=10.0`）；受影響的是照 lock 裝的環境，也就是這個 repo 的 `uv sync` 與 CI。換句話說，CI 一直在測的 Pillow 比使用者新裝拿到的舊一個大版本，升 lock 之後兩邊一致。lock 裡其他套件沒有動。
- `ci: pin every workflow action to a commit and drop the persisted checkout token`（`523af67`）。`ci.yml` 與 `postgres-provenance.yml` 原本用 `actions/checkout@v4` 與 `astral-sh/setup-uv@v6`，現在釘在 `publish.yml` 已經釘的那兩個 commit（v4.4.0、v6.8.0）；三個 workflow 的 checkout 都加 `persist-credentials: false`。先改測試：`test_release_workflows.py` 原本只檢查 `publish.yml`，現在檢查三個檔，改之前兩個測試都失敗。

沒修的，與理由：

- bandit 的 B608（53 筆，SQL 用 f-string 組）：插進去的只有模組常數（`SCHEMA_NAME`、固定 tuple 與 dict 裡的表名與欄位名、依個數產生的 `?` / `%s`），值都走參數。
- bandit 的 B102 與 semgrep 的 `exec-detected`（`code/roots.py:242`）：`exec` 的是模組裡的常數原始碼，就是送進訓練 venv 跑的那一份探測程式，沒有外來輸入。
- bandit 的 B603、B607、B404（30 筆，呼叫外部程式）：都是參數清單、沒有 `shell=True`。`git`、`rclone`、`kaggle`、`nvidia-smi` 用 `shutil.which` 從 PATH 找，`taskkill` 直接寫名字。Windows 找不帶路徑的程式名時也會找目前資料夾；能在你跑 mlverify 的資料夾放執行檔的人，本來就能改你要跑的訓練程式。列進開放待辦，rc1 不改。
- bandit 的 B101（18 筆）是內部不變式的 `assert`，用來收窄型別，不是在驗外來輸入；B110（5 筆）是程式結束時沒有地方可以回報的 `except`；B311（2 筆）是範例與 `projects/` 裡帶 seed 的抽樣。
- semgrep 的 `unsafe-add-mask-workflow-command`：PostgreSQL 測試容器的密碼，每次 job 現產，容器跟著 job 結束。
- zizmor 剩下 4 筆（`auditor` 模式才報）：三個 job 沒寫 `name:`、PostgreSQL workflow 沒有 job 層級的 concurrency。
- `projects/rsna-knee/requirements-training.txt`：那場比賽訓練 venv 的凍結紀錄，41 個釘住的套件。pip-audit（OSV）列出 4 個有已知漏洞：`pillow==12.3.0`（62 筆）、`filelock==3.32.3`（39 筆）、`setuptools==78.1.0`（5 筆）、`torch==2.11.0+cu128`（1 筆）。這個檔記的是當時真的跑過的環境，`projects/` 不動；`pip install mlverify` 不會裝它。要重跑那場比賽的人自己決定要不要升。
- 另外用 grep 查過，`src` 裡沒有 `yaml.load(`、`pickle`、`allow_pickle=True`、`shell=True`、`eval(`、解壓縮（`tarfile` / `zipfile`）、`os.system`、`verify=False`、md5 或 sha1。

沒跑的：OpenSSF Scorecard（要把 GitHub token 交給下載來的執行檔）；Trivy 與 OSV-Scanner（查的資料與 pip-audit 加 OSV 相同）；TruffleHog。這一次是工具掃描加上逐筆判讀，不是人工把程式碼審一遍。

裁決：

20. **修正另開分支，不加進 #86。** 發版與資安修正是兩件事；#86 的 CI 綠了照常合併，不必等這邊。這條分支也改 CHANGELOG 與本後記，#86 同樣改這兩個檔，所以從 #86 的 head 開，不從 `main` 開。代價：多一輪 CI；tag 打在這條分支的合併 commit 上，不是 #86 的。
21. **`pillow>=10.0` 的下限不動。** 下限說的是「跟哪些版本能一起用」。訓練 venv 是把 mlverify 以 editable 裝進框架的環境，下限提到 13，框架若把 Pillow 上限設在 13 以下，mlverify 就裝不進去。查了十個常見套件的最新版（ultralytics、torchvision、albumentations、scikit-image、matplotlib、gradio、streamlit、timm、monai、open-clip-torch），都容得下 13（gradio 與 streamlit 的上限是 `<14`）；舊版不一定。代價：已經裝著舊 Pillow 的環境裝 mlverify 時不會被升級，CHANGELOG 寫了要自己升。
22. **CI 的 action 釘在與 `publish.yml` 相同的 commit。** `@v4` 與 `@v6` 今天指的就是這兩個 commit（用 API 對過），所以 CI 跑的 action 版本沒有變，而且從此發版前的 CI 跑的就是發版會用的那一份。代價：action 出新版要手動改。
23. **掃描沒有加進 CI。** 使用者要的是發版前掃一次。要持續掃，成本最低的是 GitHub 的 Dependabot alerts 與 CodeQL 預設設定，兩者都是 repo 的設定，由使用者決定。

修正之後再跑的：

- pip-audit 對新的 lock：PyPI 與 OSV 都是 0。
- zizmor：預設模式 0 筆；`auditor` 模式剩上面那 4 筆。
- Windows 3.12，Pillow 13.0.0，碰到影像的 34 個測試檔（`-W error::DeprecationWarning:PIL`）：全過。三個讀 workflow 的測試檔：26 passed、5 skipped。
- Linux 全套（WSL，Ubuntu 26.04、系統的 Python 3.14.4）：4456 passed、124 skipped、0 failed，覆蓋率 96.41%（在 `876a23a` 上；之後只多本節與 CHANGELOG 的文字）。比 `39ddba4` 多 1 個測試：workflow 的一個測試換成兩個。

要使用者決定的（都是 GitHub 的設定）：

- **private vulnerability reporting**：`SECURITY.md`、`CODE_OF_CONDUCT.md` 與 issue 範本的 `config.yml` 都叫回報的人去 `…/security/advisories/new`，這個頁面在功能關著時不能用。發版前應該打開。
- **Dependabot alerts**：開了之後 GitHub 會照 `uv.lock` 對已知漏洞發警示。這次的 Pillow 它會先抓到。
- CodeQL 預設設定（選用）。

同一天使用者說「兩個都開」：private vulnerability reporting 與 Dependabot alerts 用 API 打開，讀回確認生效。Dependabot security updates 沒有開，所以它只發通知、不開 PR。CodeQL 沒有決定。

### 合併、tag 與上傳（2026-12-08 到 12-09）

- #86 綠了合併（`b3e0492`）。`main` 併進 #87 的分支、CI 重跑全綠後合併（`c39825b`）；`main` 的樹與 #87 的 head 相同。
- 使用者說「合併後推 tag」：annotated tag `v1.0.0rc1` 打在 `c39825b` 上並推上去（UTC 2026-12-09 04:24）。推之前查過：`pypi` environment 在（核准者 `eric20041027`、只允許 `v*` tag），PyPI 上沒有 `mlverify`，沒有別的 `v1.0.0*` tag。
- `Publish`（run `48228260210`）的 build job 通過：建置、`check_dist.py`、3.11 與 3.14 的 smoke、`twine check --strict`。上傳 job 停在 `pypi` environment 等使用者核准。
- 前兩次核准後，上傳都被 PyPI 拒絕：`invalid-publisher`（`Publisher with matching claims was not found`）。原因是使用者那時還沒有 PyPI 帳號，pending publisher 不存在。PyPI 怎麼比對（warehouse 的 `GitHubPublisher.lookup_by_claims`）：owner、owner id、repo 名與 workflow 檔名都是逐字比、分大小寫；environment 轉小寫後比，publisher 沒填 environment 也算符合；不看 `sub`，所以這個 repo 用的 immutable subject 不影響。使用者註冊、驗證 email、開 2FA、加了 pending publisher 之後，第三次（`gh run rerun 48228260210 --failed`）通過。失敗的兩次什麼都沒上傳，版本號沒有被用掉。
- PyPI 上（UTC 2026-12-09 07:08）：`mlverify-1.0.0rc1-py3-none-any.whl`（638,938 bytes）與 `mlverify-1.0.0rc1.tar.gz`（565,682 bytes），sha256 與這個 run 的 `dist` artifact 相同，兩個檔都有 PEP 740 attestation。頁面有 pre-release 標示；README 的六張 SVG 都顯示（從 `main` 的 `raw.githubusercontent.com` 讀），說明裡沒有相對連結。這是第 7 步裡「PyPI 頁面上的 SVG」那一項，W5 的待辦因此結案。
- 照 README 的三行在乾淨環境跑（`pip install mlverify`、下載 tag 上的 `examples/quickstart.py`、`python quickstart.py`）：
  - Linux（WSL，Ubuntu 26.04、Python 3.14.4，新的 venv、`--no-cache-dir`）：裝到 `mlverify-1.0.0rc1` 與 `pillow-13.0.0`；`mlverify version` 是 `VERDICT cmd=version status=OK version=1.0.0rc1`；quickstart exit 0，第 11 步的判決 PASS。
  - Windows 11（Python 3.11.16，`uv venv --seed` 建的新 venv、`--no-cache-dir`，下載用 `curl.exe`）：同樣裝到 `mlverify-1.0.0rc1` 與 `pillow-13.0.0`；`mlverify version` OK；quickstart exit 0，第 11 步的判決 PASS。
  - 兩邊的 `build=` 都是 `1.0.0rc1`：從 wheel 裝的沒有 git，所以 build string 不帶 commit。
- 使用者說「Release 與 PR 都做」：GitHub Release「mlverify 1.0.0rc1」用 `gh release create v1.0.0rc1 --verify-tag --prerelease` 建立（UTC 2026-12-09 16:49），標成 pre-release，所以 Latest 仍是 `v0.18.0`。內文是 tag 上 `CHANGELOG.md` 的 `[1.0.0rc1]` 條目，逐字相同（19,901 字）；tag 指向 `c39825b`。
- 發版紀錄的 PR #88 綠了合併（`7ea78a8`）。
- 使用者說「設 About 與 topics」（UTC 2026-12-09 17:40 前後，第 8 步的前兩項）：
  - description 換成 `pyproject.toml` 的 description，與 PyPI 上的一致：「Your agent trains. MLverify decides which score counts: leak checks, sealed holdouts and pre-registered claims for image-recognition contests.」；
  - homepage 從舊的 `Vision-contest-pipeline#readme`（轉址）換成 PyPI 頁 `https://pypi.org/project/mlverify/`；repo 本身就在同一頁，連回自己沒有用；
  - topics 保留原有的 14 個，加 `ai-agents`、`claude-code`、`claude-code-plugin`、`model-evaluation`，共 18 個（上限 20）；
  - 三項都用 API 設定後讀回確認。
- 使用者說「重畫 social preview」：`.github/social-preview.png` 照 12/8 的兩條版面規則重畫（1280×640，Pillow，Segoe UI 與 Consolas）。原本的圖已經是新名字，不合規則的是終端機那個圓角白框；新圖只有字與一條細線，排法與顏色跟 hero 的亮色版相同：大標題旁邊是適用範圍，下面是主句的兩行，細線之下是 hero 的例子（agent 說兩個子集都贏、`eval judge` 的兩個分數、`verdict=FAIL`）。底色是白的，不是原本的淺灰。VERDICT 那行照 hero 寫成 `VERDICT … verdict=FAIL`：舊圖那行是 #84 改格式以前的樣子，現在中間多了 `dataset=` `prereg=`，結尾多了 `provenance=`。內容全在 1.91:1 裁切（Facebook、LinkedIn）留下的範圍裡；縮到 360 寬時大標題與主句仍讀得出來，例子只剩紋理。腳本照舊不進 repo。換上 GitHub 是使用者在 Settings → General → Social preview 上傳（沒有 API）。
- 使用者看 README 時問：「t = 多少」這類小數字真的有必要放嗎？答：讀者要看懂的是「分數變高了，判決還是 FAIL」，不知道 t 是什麼的人從 `t=0.60` 得不到東西。使用者說「圖與程式都改」：
  - 圖：hero（中英、亮暗共四個檔）的例子拿掉 `t=0.60`、`t=1.46`，分數留著；底下那行從 `t < 2.0 on both: not admitted` / 「兩個 t 都沒到 2.0：不准通過」改成 `could be noise: not admitted` / 「差距可能只是雜訊：不准通過」；`<desc>` 跟著改。第一節的標題圖（四個檔）右邊只留 `verdict=FAIL`，README 的 alt 跟著改。social preview 同樣拿掉 t。
  - 程式：`eval judge` 與 `eval report` 給人看的分數行改成四位有效數字，另一條分支 `fix/judge-readable-scores`，記在本檔最後一節「rc 期間的修正」。quickstart 的輸出區塊與解釋 t 的那句話跟著那條分支改，這條分支不動它們。
- 使用者接著說：「可以把小字盡量都拿掉嗎，我喜歡簡潔的設計，並且我只需要呈現必要的內容」。圖只留大字（取代上面兩條對圖的描述）：
  - hero（四個檔）：只剩 MLverify 與主句兩行（主句從 32 放大到 40），高度 380 → 260。拿掉的有：上方的 `CLI · IMAGE-RECOGNITION CONTESTS`、適用範圍那一行、右邊整欄例子（含兩條細線）、底下的流程線。`<desc>` 也拿掉，只留 `<title>`。
  - 五張分節圖（二十個檔）：只剩上方細線與大標題，高度 112 → 80。拿掉 `01 · SEE IT RUN` 這類小標與右邊的提示。
  - social preview：只剩 MLverify（156）與主句兩行（54），垂直置中，上下留白各 165。
  - README：hero 的 alt 只寫名字與主句，分節圖的 alt 只寫大標題；hero 正下方那行粗體主句刪掉（hero 已經是同一句）。適用範圍與例子在正文第一段與「Try it in two minutes」都有，沒有因此少掉資訊。
  - 產生這些 SVG 的腳本照舊不進 repo；`tests/unit/test_readme_assets.py` 照舊看住亮暗一致、只有字與線。
- 使用者看了 hero 與分節圖後說：「不喜歡這種標語，幫我維持專業，整篇 README 都使用專業語氣，並且參考其他知名開源專案將它重寫」。README 整份重寫（取代上面三條對圖的描述）：
  - 參考 uv、ruff、pytest、DVC、MLflow、Great Expectations 的 README：純文字的 `# MLverify` 標題、一行連結、兩段事實性的說明、Highlights（粗體開頭的條列）、Installation、Quick start、其餘細節。中英兩份同結構，中文用書面語（「競賽」「採用」「預先登記」）。
  - 拿掉的：hero 與五張分節圖、hero 下方的粗體主句、「Your agent trains. MLverify decides which score counts.」這類標語、修辭句（「A model that only looks better does not get in. That is the idea MLverify is built around.」、「Left alone, an agent can…」）、連結列的測試數（會隨每次改動漂移）。
  - 移位或改寫的：原本第二段的拒絕清單變成「How it works → Enforcement」；「Why MLverify exists」拆成「Failure modes addressed」（表格，第一欄改成中性的失敗模式名稱）與「Background」（起源與兩場競賽）；「What MLverify does not do」改名「Scope」；狀態一節拆成 Stability / Migrating from vcp / Roadmap 三個小節；安裝獨立成一節。內容與事實沒有刪，數字、命令、輸出都照舊（輸出是 `fix/judge-readable-scores` 合併進來之後的四位有效數字版）。
  - `t` 的說明改成「分數差除以標準誤（重抽子集估計），主張要求兩個子集都 t ≥ 2.0」，比上一版的「雜訊」更準確。
  - 圖：README 不再放圖。`docs/assets/readme/` 裡 1.0.0rc1 在 PyPI 上的說明頁會從 main 讀的六個檔留著（PyPI 的替換把相對路徑改寫成 `raw.githubusercontent.com/.../main/`，刪掉就會讓已發布的頁面破圖）：`hero.svg` 只剩 MLverify 字標，五張分節圖只剩一條細線。暗色版與中文版十八個檔刪掉。`tests/unit/test_readme_assets.py` 改成看住這六個檔存在、只有字與線；1.0.0 上了 PyPI 之後就可以刪。
  - social preview：MLverify（156）加一行描述「Auditable model evaluation / for image-recognition competitions」（50，灰色 `#52607A`），上下留白 173 / 172。
  - `pyproject.toml` 的 `description` 也是同一句標語，改成「Auditable model evaluation for image-recognition competitions: leakage audits, write-once splits, a sealed holdout, pre-registered model comparisons and a submission ledger.」。PyPI 要到下一次發版才會換；GitHub 的 About 是另一個對外動作，等使用者說要才改。
- PR #89 第一次 CI：三個 Windows 測試 job 都只壞一項 `test_a_renamed_checkout_holds_no_old_name_the_rules_do_not_explain`。Windows runner 以 CRLF 取出檔案，新寫的 README 遮罩在標題後面要求裸的 `\n`，在那裡對不上；改成 `\r?\n`，並加 `test_the_readme_masks_hold_with_either_line_ending`（LF 與 CRLF 各跑一次）。本機與 WSL 都是 LF，所以沒有先看到。
- PR #89 第二次 CI 十一項全過，合併（`931967e`，UTC 2026-12-09 22:35）。
- 使用者說「換 About 描述」：GitHub About 的 description 換成 `pyproject.toml` 的新 description（不含標語的那句）；homepage 與 18 個 topics 不動。用 API 設定後讀回確認。
- 使用者在 Settings → General → Social preview 上傳了新圖：GitHub 回報 `usesCustomOpenGraphImage=true`，送出的圖與 `.github/social-preview.png` 逐像素相同（1280×640）。
- 還沒做的：W10 的投稿；第 9 步（這台機器的 data root、訓練 venv、plugin）。

裁決：

24. **上傳失敗時重跑失敗的 job，不重打 tag、不改版本號。** 兩次失敗都沒有上傳任何檔，`1.0.0rc1` 在 PyPI 上還是空的；重跑用的是 build job 已經檢查過的同一份 `dist`，所以上傳的檔就是檢查過的那份。代價：GitHub 只讓 run 在建立後 30 天內重跑，過了就要重推 tag（刪掉再推同名 tag，或發 `rc2`）。

### 第 9 步：這台機器（2026-12-10）

照 `docs/superpowers/plans/2026-12-10-mlverify-1-0-0-release.md` 的 A 部分做，使用者選了計畫的建議。

- 主 checkout 從 `3312f85` 快轉到 `90d11d1`（`--ff-only`），`uv sync --frozen` 把 venv 裡的 vcp 0.18.0 換成
  mlverify；`mlverify version` 印 `1.0.0rc1`。
- 資料根目錄：使用者設了使用者層級的環境變數 `MLVERIFY_DATA_ROOT=C:/vcp-data`，目錄不搬。在主 checkout 跑
  `mlverify artifact status`：設了是 OK，沒設是 FAIL `renamed:`（照設計）。放時間戳之後，`C:/vcp-data` 底下只多了
  `logs/mlverify-2026-12-10.jsonl`：每個命令（唯讀的也一樣）都把 VERDICT 寫進 `<data_root>/logs/` 的當日日誌，所以
  計畫寫的「唯讀命令不改根目錄」不完全成立；紀錄、台帳與產物都沒有動。從這天起，RSNA 用舊版 vcp 的 worktree 不再寫
  `C:/vcp-data`（它們用自己工作區裡的 `vcp-data`）：舊版讀到 1.0 寫的紀錄會 FAIL `newer_format`。
- Claude Code plugin：使用者跑了 `claude plugin uninstall vcp@vision-contest-pipeline`、
  `claude plugin marketplace remove vision-contest-pipeline`、`claude plugin marketplace add eric20041027/mlverify`、
  `claude plugin install mlverify@mlverify`。`installed_plugins.json` 只剩 `mlverify@mlverify`（1.0.0rc1，`0e11b4e`），
  重開 app 之後 session 的 skill 清單只有十個 `mlverify:`。這台不是乾淨的電腦（先移除了舊的 plugin 與 marketplace），
  所以 W10 檢查表的「換一台乾淨的電腦照 README 的兩行裝 plugin」還不算成立。
- RSNA 工作區的 venv（讀 dist-info，沒有執行）：`.venv` 與 `projects/rsna-knee/.venv` 是 vcp 0.14.0，從
  `-v0140-rsna` worktree 以 editable 裝，不動，留著才能重現當時的紀錄。`projects/rsna-knee/.venv-sixslot` 是
  vcp 0.1.0，從主 checkout 的 `src` 以 editable 裝；主 checkout 快轉之後 `src/vcp` 只剩被忽略的 `.pyc`，這個 venv 的
  vcp 已經 import 不了。使用者決定照原樣留著（比賽 10/22 結束）；要再用時從 `-v0140-rsna` worktree 重裝。
  `projects/rsna-knee/.venv-llm` 沒有裝 vcp。四個都是 Python 3.12。下次移動主 checkout 之前，先查有沒有 editable
  安裝指著它。

### 1.0.0rc2 前的資安掃描（2026-12-10）

工具、版本與範圍同上面 2026-12-08 那一節。掃的是 #92 的 head `e1674c1`（C1 加上併進來的 `main`），也就是 #92 合併
之後的 `main`。gitleaks 用 12/8 下載的同一個壓縮檔，對過 GitHub 發行頁的 sha256 後重新解開；其餘用 `uvx` 跑在暫時
環境，沒有工具拿到 GitHub 的 token。

| 工具 | 掃什麼 | 找到 | 與 12/8 比 |
|---|---|---|---|
| `pypa/pip-audit` 2.10.1 | `uv.lock` 匯出的 38 個套件與重新解出來的 31 個，各對 PyPI 與 OSV | 0 | 相同（12/8 修正之後也是 0） |
| `PyCQA/bandit` 1.9.4 | `src`、`scripts`、`examples`（41,398 行） | 107：高 0、中 54、低 53 | 少一筆 B607（不帶路徑的 `taskkill`，C1 修掉）；其餘是同一批，只有行號移動 |
| `semgrep/semgrep` 1.187.0 | 整個 tree（464 檔），同樣四組規則，`--metrics=off`，WSL | 3 | 8 筆沒釘的 action 已在 #87 修掉；`unsafe-add-mask-workflow-command` 與 `exec-detected` 照舊；新增 1 筆（見下） |
| `zizmorcore/zizmor` 1.33.1 | 三個 workflow，`--offline` | 預設 0；`auditor` 4 | 相同 |
| `gitleaks/gitleaks` 8.30.1 | 所有 ref 的歷史（1,394 個 commit；合併 commit 用 `-m` 時 1,550）與工作目錄 | 歷史 0；工作目錄 6，都在 `.venv` 裡 numpy 自己的測試檔 | 相同 |
| `cisco-ai-defense/skill-scanner` 2.3.2 | `.claude/skills` 的十個 skill，不連網的規則分析 | 十個都 safe；10 筆 INFO（skill 沒寫 license 欄位） | 相同 |

GitHub 的設定（用 API 讀）：secret scanning 與 push protection 開著，0 筆警示；Dependabot alerts 開著，86 筆，全部在
`projects/rsna-knee/requirements-training.txt`（理由同 12/8：那是當時訓練 venv 的凍結紀錄，`projects/` 不動）；
Dependabot security updates 關著；private vulnerability reporting 開著；沒有 code scanning；Actions 的預設 token 唯讀。
`src` 的 grep 同 12/8，沒有找到。

新的一筆沒修：semgrep 的 `dangerous-subprocess-use-tainted-env-args` 指 `core/proc.py` 的 taskkill，路徑由環境變數
`SystemRoot` 組成。能替 mlverify 的程序設 `SystemRoot` 的人，也能設 `PATH` 或 `PYTHONPATH`，所以沒有多出可利用的
地方。C1 略過 `PATH` 裡的相對項目，是因為結尾多一個 `;` 是常見的設定錯誤；相對的 `SystemRoot` 不是。代價：以相對
`SystemRoot` 啟動的程序會從目前資料夾跑 taskkill。

這次沒有要修的，所以沒有開 `fix/` 分支。新加的 `.github/dependabot.yml` 在 zizmor 的 `auditor` 模式下原本有一筆
`dependabot-cooldown`（中），加了 7 天的 cooldown 之後是 0（計畫只寫了三個欄位，cooldown 是執行時加的）。

### 開放待辦

- 公開 Python API 的清單在 rc 期間若要增減（例如 notebook 用的 API、`register_generated`），在 1.0.0 之前決定；1.0.0 之後拿掉清單上的名稱就是 MAJOR。
- CHANGELOG 條目的日期要在發版 commit 填（裁決 1）。2026-12-08 填了，見上一小節的裁決 14。
- 建置相依沒有釘版本（裁決 4，W5 的待辦）。
- 測試數 badge 現在是 Windows 3.12 的 4333；發版 commit 換成 CI 的數字。2026-12-08 換了，見上一小節的裁決 15。
- `HANDOVER.md` 與 `CODEX_PROMPT.md` 只改了版本那幾行（裁決 6）。
- 資安掃描留下的（2026-12-08）：Windows 上不帶路徑的程式名（`taskkill`，與 `shutil.which` 找到的 `git`、`rclone`、`kaggle`、`nvidia-smi`）會先在目前資料夾找；要不要改成只認系統路徑，1.0.0 前決定。掃描沒有進 CI（裁決 23）；action 釘在 commit 之後要有人更新（Dependabot 的 `github-actions` 更新可以代勞，還沒設）。2026-12-10：兩件都做了，隨 1.0.0rc2 發出（本檔最後一節「rc 期間的修正」第 2 條；`.github/dependabot.yml`）。
- 從前面的工作流帶過來、1.0 之前要決定的：`--plugin` 無法從目前資料夾匯入（W7）；訓練腳本讀舊的 `VCP_SEED` 拿到空值（W6 開放待辦第 1 項，現在寫在升級說明裡）。2026-12-05：`--plugin` 已修（「rc1 前補的兩項」一節）；`VCP_SEED` 維持現況（`projects/` 與 `examples/` 都不讀它，使用者選「照建議做」，沒有要求改）。

## W10 曝光的文案

spec 第 5 節：草稿不進 repo。草稿放在開發機桌面的 `mlverify-launch/` 資料夾，共六份：總覽與檢查表、外掛清單、Kaggle 長文、Show HN 大綱、Reddit 兩篇、回留言用的事實。這一節只記會影響發版步驟的事。

### 做了什麼（2026-11-28）

- 各平台的規則從平台自己的頁面讀（2026-11-28），Reddit 與 Kaggle 讀不到原文，只有第三方資料。
- 一個 Opus 查核者對著 README、`cli.md`、程式碼與兩份賽後報告查過全部草稿：7 個錯誤、12 個誇大、14 個寫作痕跡、21 個註記，都改了。

### 改變計畫的規則

1. **HN 不收生成的文字。** `newsguidelines.html`："Please don't put generated text in HN posts." 留言也是："Don't post generated text or AI-edited text." 所以 Show HN 只給大綱與查過的數字，內文與回覆由使用者自己寫。
2. **Show HN 只貼一次，在 1.0。** `showhn.html` 說版本更新不算 Show HN，rc1 貼了，1.0 就不算新的。
3. **awesome-claude-code 的投稿要由人做**，只能用網頁上的 issue 表單，不能用 `gh` CLI 或 PR。資格是 repo 滿 14 天且持續開發，或 100 顆星；這個 repo 符合。
4. **Anthropic 官方目錄**要付費方案，從 claude.ai/directory/manage 送出，不收 PR；README 至少 40 個英文單字，並說明 plugin 執行、送出、抓取的所有東西；Plugin path 填 `.claude`。

### 裁決

1. 外掛清單的順序：Anthropic 目錄（rc1 當天就送，因為要人工審查）→ claudemarketplaces.com → awesome-claude-code；VoltAgent/awesome-agent-skills 等 2027-02 以後（它不收剛做好的 skill）；ccplugins/awesome-claude-code-plugins 與 travisvn/awesome-claude-skills 已經停更，跳過。
2. Reddit 主推 r/ClaudeAI，加 r/MachineLearning（`[P]`）或 r/Python（Showcase）擇一放到隔天；同一段文字不重貼到別的版。
3. 2027-01-10 是星期日。建議 1.0.0 排在 1/5 或 1/6，當天貼 Show HN（「平日比較好」是坊間經驗，HN 沒寫）。

### W10 找到、已改進 repo 的（2026-11-28，同一天）

- 兩份 README 第 154 行原本寫「the largest drop among the top 16 teams」，與事實不符：我們是 public 第 18、private 第 20。賽後報告指的是「最後一次 public 快照與最終榜能對上的 16 個前段隊伍」，現在照這個意思寫。同一句的「final ensemble」改成「final recipe」，因為 rescorer 是融合後的後處理，不是成員；中文版的「最終融合」也改成「最終配方」。
- `.claude-plugin/marketplace.json` 的 description 拿掉 "leakage-proof"（違反「只擋看得到的捷徑」的用語規則，外掛索引網站會直接讀它），改成「when it runs an image-recognition contest with MLverify」。
- 新增 `.claude/README.md`，寫明 plugin 只有 skill 與 manifest，沒有 hook、MCP、命令或 agent；skill 會叫 agent 執行 `mlverify`、`kaggle`、`uv` / `pip`、`git`、`gh`（後兩個只在發版 skill）；`mlverify` 只在 `submit upload` / `sync`（Kaggle CLI）、`backup push` / `verify --dest` / `pull`、`train upload`、`train run --upload`（rclone）與 `provenance --backend postgresql` 時送出或抓取資料，不讀它們的憑證。它不在 sdist 裡（sdist 只放 `src`、`README.md`、`LICENSE`、`CHANGELOG.md`），也不在 skill 的 Codex 鏡射比對範圍內。

### 開放待辦

- `mlverify` 在 PyPI 上還沒有人註冊（2026-11-28 是 404），pending publisher 不保留名字。任何貼文之前 rc1 必須已經上傳。
- Anthropic 目錄 Validate 時，看它讀的是 `.claude/README.md` 還是 repo 根的 README，以及 plugin 資料夾裡是否也要一份 LICENSE（`plugin.json` 寫了 `"license": "MIT"`，LICENSE 檔只在 repo 根）。
- 兩份 README 的測試徽章（目前 4333）在發版時改成那次 CI 實際通過的數字。

## rc1 前補的兩項（2026-12-05）

12/5 盤點開放待辦時，1.0 前還要實作的只剩 W7 的 `--plugin` 與 W1 的 DICOM `**`；使用者選「照建議做兩項」。分支 `fix/plugin-cwd-dicom-glob`，疊在 `chore/release-1.0.0rc1`（`04a117e`）上，8 個 commit（`1cae578` 到 `ac28a85`），再加這份紀錄。12/7 之後推的時候，這幾個 commit 要排在 W9 的發版 commit 之前（或把 W9 rebase 到它們上面），跟 W8（`fix/open-minors`）一樣；W6 重新產生之後也要跟著 rebase。

2026-12-08，實際的順序跟上一段不同：W9 的發版分支先推上去並合併（#82），本分支的 9 個 commit 再接到那之後的 main 上。#82 把版本改成 `1.0.0rc1`，但 CHANGELOG 條目的標題仍是「未發版」、沒有打 tag，所以這兩項修正照樣在發版日與 tag 之前；這裡加的 CHANGELOG 幾行直接落在 `1.0.0rc1` 的條目裡。前 8 個 commit 沒有衝突，每個 commit 的改動與原本相同。第 9 個（這份紀錄）在 W1 開放待辦的清單有一處要手動合併：main 上「換 branch protection 的必要檢查」那一行多了「2026-12-07 已換」，兩邊的字都留著。本節引用的 hash（`04a117e`、`1cae578` 到 `ac28a85`）屬於沒有 push 的本機分支，在 GitHub 上找不到。接上去之後重新驗的（這一段寫進來之前的那棵樹）：

- Linux 全套（WSL，Ubuntu 26.04、系統的 Python 3.14.4）：4352 passed、124 skipped、0 failed，覆蓋率 96.37%。比 #82 的 4333 多 19 個，就是這條分支加的測試。
- Windows，`tests/unit/measure`、`tests/unit/data/importers`、`tests/unit/test_cli_eval.py`，3.11、3.12、3.13、3.14：每個版本 405 passed。
- `ruff`、改名腳本的 `--check`、`uv build`、`scripts/check_dist.py`（3.11 到 3.14 四個版本的 smoke）、`twine check --strict`、`examples/quickstart.py`、`claude plugin validate` 對 plugin 與 marketplace。
- 沒有重做：審查（程式碼沒有變）。Windows 的全套沒有在本機重跑，由 CI 的三個 Windows job 驗。CI 沒有 macOS 的 job，下面「測試結果」說的 macOS 仍然沒有人跑過。

### 做了什麼

- **`--plugin`**（`src/mlverify/measure/plugins.py`，所有收 `--plugin` 的命令都經過它）：Python 找不到那個模組、或它所在的套件時，把目前資料夾加在 `sys.path` 最後再找一次；成功就留著，失敗就拿掉，訊息多一句 `(also looked in the current folder, <資料夾>)`。頂層套件已經是別處的一般套件時，再加 `'<名字>' already comes from <檔案>`。模組自己 import 的套件不存在時照報，不找第二次。目前資料夾已在 `sys.path` 上（`python -m mlverify`）時也不找。
- **DICOM `glob=`**（`find_files`）：最後一段是 `**` 時改寫成 `<樣式>/*`，四個版本都是底下所有檔案；有一段含 `**` 卻不是剛好 `**`（`**.dcm`、`***`、`a**/b`）→ `ValidationFailed`（FAIL）。
- 文件：兩份 README（不再叫人用 `python -m mlverify` 或 `PYTHONPATH`）、`docs/reference/cli.md`（plugin 一段與 DICOM 選項）、CHANGELOG 1.0.0rc1 的「匯入：」、data-pipeline skill（`.claude` 與 `.agents` 兩邊）。

### 裁決

1. 目前資料夾加在最後、不是最前面，所以不會蓋過已安裝的模組。代價：頂層名字已經是別處的一般套件時（這個 venv 裡 `iterstrat` 就帶了一個 `site-packages/tests`），資料夾裡的那一份讀不到，`python -m mlverify` 卻讀得到。所以訊息要說出那個名字從哪裡來，文件也寫明了，不再說「與 `python -m mlverify` 一樣」。
2. 只在缺的是 plugin 本身或它的上層套件時（看 `ModuleNotFoundError.name`）才找第二次；`ImportError` 與其他例外照報。
3. namespace 套件與 builtin 沒有 `__file__`，一律不說「被佔走」：namespace 套件在資料夾加進來之後會把那一份也收進來。
4. `**` 夾在名字裡改成拒絕，不改成某一種解讀：3.11、3.12 本來就丟例外，3.13 起當成 `*`，沒有一種讀法在四個版本上都成立。審查者在四個版本上試過 `**`、`sub/**`、`sub\**`、`**/**`、`**/*.dcm`、`sub/**/x.dcm`、`../**` 等，結果都相同；沒有「以前每個版本都能用、現在被拒絕」的樣式。
5. `VCP_SEED` 維持只寫在升級說明（`projects/`、`examples/` 都不讀它）。

### 審查

同一位 fable 審查者三輪，每一輪都用腳本證明。第一輪：0 Critical、1 Important（文件說安裝出來的指令與 `python -m mlverify` 一樣，名字被佔走時不成立）、3 Minor（`sys.path` 有 bytes 時變成裸的 `TypeError`；第二次失敗時匯入過的上層套件留在 `sys.modules`；`**.dcm` 依版本不同）。第二輪：0 Critical / Important，3 Minor 都在 `_taken_elsewhere`（namespace 套件被誤說成被佔走；`__path__ = None` 變成裸的 `TypeError`；位置帶 `\\?\` 前綴）。第三輪：沒有任何發現。第一輪的第 2 項 Minor 刻意不修，見下方開放待辦。

### 測試結果

| commit | 範圍 | passed | skipped | failed | 備註 |
|---|---|---|---|---|---|
| `ac28a85` | 全套，3.12（`.venv`） | 4353 | 114 | 0 | 覆蓋率 96.41%，26 分 07 秒 |
| `ac28a85` | `tests/unit/measure`、`tests/unit/data/importers`、`test_cli_eval.py`，3.11 / 3.13 / 3.14（`--isolated`） | 405 | 0 | 0 | 每個版本都是 405 |

新的測試先在舊程式上跑過：針對修正的那些都會失敗（端對端那一個是把 `plugins.py` 換回 `04a117e` 的版本跑的），守門的幾個（`json`、`sys.metrics`、`sub/**/*.txt`、缺套件不重找）本來就會過。都在 Windows 上跑；Linux 與 macOS 等 12/7 之後的 CI。

### 開放待辦

- 第二次也找不到時，過程中匯入的上層套件留在 `sys.modules`。命令接著就 ABORT，沒有影響；把 `load_plugins` 當函式重複呼叫的人才看得到。
- 名字被佔走時只說明、不設法讀到資料夾那一份：換一個沒人用的套件名，或用 `python -m mlverify`。
- 去掉 `\\?\` 前綴那一步沒有自動測試，只有審查者在 uv 管理的 Python 上實測。
- `cwd` 在命令執行中被刪掉時，`Path.cwd()` 的例外不會變成 `MLverifyError`（沒有處理，也沒有測試）。

## 凍結前的格式項（2026-12-06）

12/5 的架構審查列出 1.0 凍結格式之前要定的事，12/6 寫成計畫，第一批定成下面十四條裁決；使用者 12/6 說「開始執行」，接受了這十四條。審查報告、證據與計畫留在本機，沒有進 git；括號裡的代號（B-4、A5、C-3…）是審查報告的編號。分支 `fix/pre-1.0-format`，從 `fix/plugin-cwd-dicom-glob` 的 `1c27058`（上一節的紀錄）開出，共 17 個 commit：7 個 task 的 10 個程式 commit（`c97b333` 到 `4b51456`）、Task 7 的文件 commit `6ad13ac`、整條分支審查之後的修正波 6 個 commit（`e020fcb` 到 `34b017d`），再加收尾這一節的文件 commit。它疊在上一節的分支上，上一節講的推送順序也適用。推送與打 tag 之前要使用者決定的那件事（兩個磁碟的字怎麼拆）在 12/7 解決，見「拆字（2026-12-07）」；那之後多三個 commit：`ac19e03`、`c536b83`，與記下拆字的文件 commit。

### 做了什麼

- **判決綁住主張的文字**（`c97b333`，C-3）：判決列多四個選用欄位 `prereg_sha256`、`t_min`、`min_bases`、`plan_id`。`eval judge` 的重判規則、`eval status`、`eval report`、`submit stage` / `final` 與 `next` 都經 `bound_judgements` 讀判決，sha 與這個 configs root 的主張不同的列不算。`eval status` 以 `foreign_judgements=` 報這種列的個數，大於 0 才寫。
- **`newer_format:`**（`448a8a4`，B-4）：新模組 `mlverify.core.records` 判斷 pydantic 的錯誤是不是「不認得的欄位、不認得的事件、比 1 高的 `schema_version`」。mlverify 自己存下的紀錄（台帳列、卡、yaml、manifest、收據、split plan、`stage.json`、dataset diff 等）被解析的地方都經過它；例外類別與 `location` 不變，只換訊息。八個帶 `schema_version` 的模型都加了同一個檢查。寫入的位元組不變。
- **一個字一個 status**（`e02f35d`，D-H4）：封槍後的拒絕改成 FAIL `ledger_locked:`，`backup manifest` 走訪漏檔改成 ABORT `walk_incomplete:`。`tests/unit/test_reason_words.py` 掃原始碼裡 `mlverify.core.errors` 每個例外類別的建構呼叫，同一個字出現在兩種 status 下就失敗。
- **VERDICT 的名字**（`4d2ac26`、`228b7e5`、`694a950`，A5、D-M2）：`data` 群組的 `cmd=` 加 `data.` 前綴、`name=` 改成 `dataset=`，`--name` 另收 `--dataset`；失敗的 `submit stage` 把快照 id 放在 `snapshot=`，`code=` 只放等級。`docs/reference/cli.md` 新增「VERDICT 的文法」一節。`228b7e5` 把九個 `data` 命令在資料集不存在時的 status 逐一釘住。
- **`DatasetPaths.configs_submissions_log`**（`8ef8530`，A2）：原本的 `submissions_log` 改名，指的檔與命令讀寫的檔都不變。
- **輸入的邊界**（`e4b3523`、`f977e82`、`4b51456`，修正波的 `f36fe32`；D-M1、B-11、B-12）：例外的 `status` 不是 FAIL 或 ABORT 時當 ABORT；新建 id 或 evidence 名稱時拒絕結尾的 `.` 與 Windows 保留裝置名（`f977e82` 讀既有名字時也拒絕，`f36fe32` 改成只在建立時）；指標參數拒絕 `,`、`=`、`|` 與換行。`4b51456` 另外用測試釘住 `reading_id`、預測檔的一行與 `estimate_id` 現在的輸出。
- **承諾的文字**（`6ad13ac`）：`CHANGELOG.md` 表頭與 `[1.0.0rc1]` 的「1.0 承諾的契約」加同樣的四句（一個字一個 status、`newer_format`、VERDICT 的文法與 `--json`、內建登記名稱與外掛同名；第 2 句後來由 `34b017d` 縮窄並改寫，見下一項）；「從 0.18 升上來」加第 11 到 14 項；`[1.0.0rc1]` 的「輸入的邊界」併成一個清單。`docs/reference/python-api.md` 加選用掛鉤方法與外掛名稱前綴兩句。`cli.md` 文法第 2 條加上字與 status 的對應（`reason=` 的位置後來由 `34b017d` 改寫）。`CLAUDE.md` / `AGENTS.md` 與 orientation skill（`.claude`、`.agents` 兩邊）加 `newer_format` 的意思。
- **修正波**（`e020fcb` 到 `34b017d`，整條分支審查的 I-1 到 I-6、M-1、M-2）：對前面幾個 task 的修正。
  - 字的測試也掃命令回傳的 `reason`（`e020fcb`）：指定給 `reason` 鍵或以 `reason=` 傳入的字串、`backup verify` 的 `REASONS`。每個回傳的字列在測試的表裡、寫明 status；`low_disk`、`disk_full` 撞到兩種 status，暫時列在 `AWAITING_SPLIT`（見開放待辦第一項）。
  - 讀不動的 `label_set.json` 以前是沒有字的 ABORT，現在是 FAIL `newer_format:` 或 `invalid:`（`e5b28b5`）。
  - `history.jsonl` 裡不是 `replace` 的事件以前略過，現在 FAIL `newer_format:`；沒有 `event` 的列 FAIL `bad ledger row`（`9113428`）。發過的每一版都只寫 `replace`，所以舊資料不受影響。
  - 名字的兩種新拒絕只在建立 id 或 evidence 名稱時檢查（`f36fe32`，新的 `validate_new_name`）；`validate_name` 回到 0.18 的規則，0.17 / 0.18 寫的 run 卡（例如 evidence 叫 `aux` 的）照常讀。mlverify 從 run id 組出來的產物 id（evidence 副本、存取收據、程式碼追蹤）經內部的 `open_derived` 寫，不檢查。
  - 1.0 之前寫的判決列保有原本的 provenance entity id（`9883cf0`）：四個新欄位是 `None` 時不進雜湊，分支之前建的索引照樣 verify、sync。
  - 承諾的文字與文法縮窄成程式實際做的（`34b017d`）：`newer_format` 那一句只涵蓋解析成固定欄位的紀錄與 `history.jsonl` 的事件，寫明只列狀態的 `eval status`、`next` 以 WARN 結束，例外列在 `cli.md` 開頭；「以 `newer_format:` 開頭」改成「字是 `newer_format`」；文法定義 `reason=` 的字，第 2 條只在命令因錯誤結束時承諾 `reason=` 的位置；`cmd=` 的名字說明子群組與不在群組裡的命令；升級第 11 項提醒 `ledger_locked:` 含有 `locked:`。
- **收尾**（這一節的最後一個 commit）：`[1.0.0rc1]` 改成只有 `fuse build` 預設的 run id 是組出來的、`--run` 指定的新 id 目前不檢查；`cli.md` 的例外清單加上 `next`、`backup status`、`gc scan` 遇到讀不動的紀錄時怎麼做；文法寫明先拿掉 `<錯誤類別>: ` 前綴再讀字；這一節補上整條分支的審查、修正波、重審與全套測試。

### 裁決

計畫的十四條，使用者 12/6 以「開始執行」接受。每條附判斷錯了的代價。

1. **不替每一列加版本欄位，改成凍結讀者的規則**（B-4）。1.0 的讀者遇到不認得的欄位、不認得的事件、比自己高的 `schema_version` 一律 FAIL `newer_format:`，其他讀不動的情況用既有的字；1.0 寫出的位元組不變，0.18 也還讀得動沒用到新欄位的列。代價：一列在哪一版的規則下寫的，只能從它有哪些欄位推斷；手改 yaml 打錯欄位名也會得到 `newer_format:`（訊息說兩種可能）。
2. **`data` 群組的 `cmd=` 加 `data.` 前綴，識別欄位從 `name=` 改成 `dataset=`**（A5）。`--name` 保留，另收 `--dataset`。代價：比對 `cmd=split` 或 `name=` 的 0.x 腳本要改。
3. **別的主張文字判出的判決列「不算」，不 FAIL**（C-3）。審查建議 FAIL `mismatch:`；不採用，因為台帳只增不改，一筆外來的列會讓這個 checkout 永遠 FAIL，而候選已經量過、不能換 id 重新主張。代價：外來的列不擋任何命令，要看 `eval status` 的 `foreign_judgements=` 才知道有。
4. **兩個撞名的字分開**（D-H4）。`locked:` 只給檔案鎖的競爭（ABORT），封槍後的拒絕改成 `ledger_locked:`（FAIL）；`manifest_incomplete:` 只給「清單比 run 登記的少」（FAIL），走訪漏檔改成 `walk_incomplete:`（ABORT）。承諾加一句：同一個字永遠對應同一個 status。代價：比對 `locked:` 判斷封槍的腳本要改；沒有字的失敗在 1.x 仍然只能靠 exit code 分辨。
5. **`--json` 的 `result` 不在承諾內**（D-M2）。承諾的是 `cmd`、`status`、`fields`。代價：依賴 `result` 的腳本沒有保證；之後要承諾某幾個命令的 `result` 是 MINOR。
6. **判決列的四個新欄位是選用的**（C-3）。1.0 之前寫的列沒有它們，照舊算數。代價：1.0 之前的 PASS 仍然只靠 id 對回主張。
7. **不認得的事件不略過**（B-4）。只增不改的台帳讀到不認得的 `event` 就 FAIL `newer_format:`；略過會讓舊版少看一個事件（例如 `lock`）還繼續做決定。代價：一個 data root 的寫入者仍然要一起升級，跟以前一樣。
8. **`DatasetPaths.submissions_log` 改名為 `configs_submissions_log`**（A2）。正在用的台帳由內部函式 `mlverify.submit.location.locate` 決定，不列入承諾。代價：`ledger: shared` 時的台帳路徑，1.0 沒有公開的取法。
9. **`Metric.compute` 不加 context 物件，改寫承諾的規則**（D-M6）。MINOR 可以替 Protocol 新增選用的掛鉤方法；內建的登記名稱可以在 MINOR 新增，外掛名稱建議帶專案前綴。代價：第一個需要新輸入的指標，會有一個新入口與 `compute` 並存到 2.0。
10. **scikit-learn 留在核心相依**（D-M7）。`iterative-stratification`（`data split` 的分層用它）本來就相依 scikit-learn 與 scipy，移到 extra 不會讓安裝變輕；延後 import 是第三批的 A6。這條只記在這裡，不寫進承諾。代價：每個訓練 venv 在 1.x 都帶這兩個套件。
11. **名字只多擋兩種**（B-11）。結尾是 `.` 的，以及 Windows 的保留裝置名（不分大小寫，帶副檔名也算）。只差大小寫的兩個 id 這次不擋，之後用新的 `reason=` 字加是 MINOR。代價：Linux 上仍然能建 `Baseline` 與 `baseline` 兩個 run，這樣的 data root 搬不到 Windows 或 macOS。後來由 F5 改成只在建立時擋，寫下的理由也改了（見 F5）。
12. **`reading_id` 的格式不改，改成拒絕含分隔符的參數**（B-12）。key 或 value 含 `,`、`=`、`|` 或換行時 FAIL `invalid:`；台帳裡已有的 id 照舊。代價：參數值想放逗號的指標要換分隔符。
13. **例外的 `status` 不合法時一律當 ABORT**（D-M1）。代價：無。
14. **`submit stage` 的 `code=` 只放等級**（D-M2），由下面的 R14b 修改過。`code=` 是 `declared`、`commit`、`snapshot`、`traced` 之一；失敗時指出是哪個快照，計畫寫的是 `code_snapshot=`，實作是 `snapshot=`。代價：比對 `code=<快照 id>` 的腳本要改。

下面是執行中由控制者代使用者決定的裁決，依決定的先後排列，都還等使用者覆核。其中 R14b 改了使用者 12/6 接受的第 14 條。

- **P1**（開工前）：Task 3 的掃描把第一個參數是 `newer_format(...) or <式子>` 的 raise 也算成 `newer_format` 這個字，`test_the_two_split_words` 多斷言它只有 FAIL。理由：承諾說一個字一個 status，而這個字是這次新加的。代價：幾行測試。
- **P2**（開工前）：Task 5 在 `[1.0.0rc1]` 加一行說明改名；計畫的 `git add` 已經包含 `CHANGELOG.md`，但沒有一步寫那一行。代價：無。
- **P3**（開工前）：Task 2 的檔案清單只是指引，規則是「mlverify 自己存下的紀錄被解析成模型的地方」。命令列選項的解析不算讀紀錄，照舊。依這條，清單以外的四個讀取點也接上了：`data/split.py` 的 `load_plan`、`submit/stage.py` 的 `load_staged`、`backup/manifest.py` 的 `load_manifest`、`data/access/receipt.py` 的 `read_receipt`。代價：打錯的命令列選項仍然報 pydantic 的原文。
- **`TraceDoc` 的測試**（Task 2 審查後）：計畫要的「程式碼快照」測試寫在 `TraceDoc` 上。`snapshot.json` 是沒有模型的 dict，沒有驗證器可測；`code/schema.py` 裡帶 `schema_version` 的模型是 `TraceDoc`。代價：`snapshot.json` 的版本仍然沒有人檢查（見開放待辦）。
- **整份形狀不對的文件**（Task 2 審查後記下）：計畫要求「不認得的欄位優先」，所以一份完全對不上的文件現在也說 `newer_format:`。`artifact/authorization.py` 對這種情況不再說 `invalid:`，`test_something_that_is_not_an_authorization_is_invalid` 的斷言跟著改了。代價：把別種文件當成授權讀時，訊息說「較新的版本寫的或被手改過」，沒有說「這不是授權」。
- **P4**（Task 3）：字的掃描涵蓋 `mlverify.core.errors` 每個例外類別的建構呼叫，包括由輔助函式回傳的（例如 `code/snapshot.py` 的 `_mismatch`），不只 `raise` 敘述。代價：無，只是掃得更廣。
- **R14b**（Task 4 審查後）：失敗的 `submit stage` 把快照 id 放在 `snapshot=`，不放 `code_snapshot=`。理由：審查要的是一個鍵不帶兩種值，而 `train run` 從 0.18 起就印 `code_snapshot=ok|partial|none`；`snapshot` 當時不是任何 VERDICT 的鍵。使用者 12/6 接受第 14 條的 `code_snapshot=` 時不知道這件事，所以這條改了已接受的裁決，要在最後向使用者報告。代價：如果判斷錯了，rc1 之前要在三處程式與文件再改一次名。
- **P5**（Task 6）：Task 6 的三個行為改變各在做那個改變的 commit 裡寫一項 `[1.0.0rc1]`。理由：每個改變都要記在那個條目，而 Task 7 的清單不包含這三項。代價：無。
- **P6**（Task 7）：計畫 Task 7 Step 5 的全套測試由控制者另外跑，不由 Task 7 的實作者跑。實際跑的是：`4b51456` 上 3.12 帶覆蓋率，`6ad13ac` 上 3.11、3.13、3.14，修正波之後 `34b017d` 上四個版本；數字在測試結果，整條分支的審查結果在審查一節，都由收尾的文件 commit 寫進來。代價：多一個文件 commit。
- **P7**（Task 7）：「從 0.18 升上來」多一項指向 Task 6 的三個拒絕（第 14 項）。理由：0.18 的使用者升級時會碰到，而他們讀的是那份清單。代價：多一項重複的說明。第 14 項後來依 F5 改寫。

整條分支審查之後的裁決，同樣由控制者代使用者決定、依先後排列、等使用者覆核。其中四條改了使用者 12/6 接受的內容：F3 與 F4 縮窄並改寫了承諾的第 2 句，F2 縮窄了文法第 2 條，F5 讓計畫第 11 條只在建立時生效、並改了它寫下的理由。

- **F1**（I-1）：不是對拆字的裁決。`low_disk:` 與 `disk_full:` 各有兩種 status，開工時答應過使用者撞名的字要停下來問，所以控制者不替使用者拆。修正波只把字的測試擴到回傳的 `reason`，兩個字列在 `AWAITING_SPLIT`。代價：使用者回答之後還要一個小修正；在那之前，「同一個字永遠對應同一個 status」對這兩個字不成立，分支不能推。
- **F2**（I-2）：縮窄文法第 2 條，不改 `run_command` 的欄位順序。命令因錯誤結束時（每個 ABORT、每個丟出的 FAIL）`reason=` 在第三個；命令把 FAIL 當成自己的結果回報時可能沒有 `reason=`，要依鍵找。理由：承諾可以在 MINOR 放寬，不能縮窄。代價：回報型 FAIL 的 `reason=` 位置在 1.x 不承諾。
- **F3**（I-3）：文法定義 `reason=` 的字（拿掉可有可無的 `<錯誤類別>: ` 前綴之後，小寫識別字接 `:`，或整個只是一個識別字），前綴不在承諾內；承諾第 2 句的「以 `newer_format:` 開頭」改成「字是 `newer_format`」。理由：實際的值是 `ValidationFailed: newer_format: …`，照原句比對永遠對不到。代價：腳本要先拿掉前綴；類別名要成為承諾就得另外加。
- **F4**（I-4）：計畫第 1、7 條要求、而且改動在一處的地方加守門（`label_set.json`；`history.jsonl` 不認得的事件，前提是發過的版本只寫過 `replace`），其餘縮窄承諾第 2 句並列出例外（`train.log.jsonl` 只挑幾種事件讀、unseal log 只讀 `subset`、讀不動的程式碼追蹤讓等級降成 `snapshot`、`snapshot.json` 比位元組、只列狀態的命令把這種紀錄算成讀不動並 WARN）。代價：1.x 不能在這些例外的紀錄裡加一個會影響決定的事件，還期待 1.0 的讀者停下來。
- **F5**（I-5）：計畫第 11 條的兩種拒絕只在建立 id 或 evidence 名稱時檢查（`validate_new_name`），`validate_name` 回到 0.18 的規則，0.17 / 0.18 的紀錄全部照讀（計畫自己的全域限制要求這件事）。理由也改正：在這台 Windows 11 上，大部分保留裝置名建得起來、讀得回來，只有單獨的 `nul` 不行，結尾的點會被丟掉。代價：漏掉的建立點照舊接受這種名字，跟 0.18 一樣（N-1 就是一個）。
- **F6**（I-6）：判決的 entity id 在四個新欄位是 `None` 時不把它們放進雜湊，用起點程式算出的值釘在測試裡，分支之前建的索引照樣 verify，升級第 5 項仍然成立。代價：無；之後再加選用欄位要同樣處理（程式裡有註解）。
- **M-1 到 M-6**：M-1（`ledger_locked:` 含有 `locked:`）與 M-2（不在群組裡的命令的 `cmd=`）各在文件加一句；`ledger_locked:` 照使用者接受的留著。M-3、M-4、M-5、M-6 進開放待辦。代價：M-3 讓用外掛指標、參數含 `,`、`=`、`|` 寫下的 0.18 主張使那個 dataset 的 `next` FAIL。
- **N-1**：`fuse build --run` 自己指定的新 run id 不受新規則檢查，`[1.0.0rc1]` 卻把它算成組出來的 id。不開第二輪修正：收尾的 commit 把文字改成「預設的 id」，檢查本身進開放待辦（建立時的拒絕可以在 MINOR 加）。代價：`fuse build --run prn` 照舊建得出這種 run，跟 0.18 一樣。
- **N-2**：例外清單沒說 `next`、`backup status`、`gc scan` 遇到讀不動的紀錄會繼續做下去。收尾的 commit 在 `cli.md` 加一項。代價：無。
- **N-3**：`[1.0.0rc1]` 提到 `AWAITING_SPLIT` 的那一句留到拆字為止：拿掉它，描述測試的那一句今天就不成立。拆字的 commit 要一起拿掉它，記在開放待辦第一項。代價：如果帶著這句打了 rc 的 tag，同一個 tag 也帶著不成立的承諾句，所以拆字本來就要先做。
- **N-4**：文法把整個只是一個識別字的值也算成字，測試的 `WORD` 卻要求後面接 `:`，只從 `REASONS` 讀不帶冒號的字。收尾的 commit 在文法寫明先拿掉前綴再讀字；測試的缺口（`interrupted` 與丟出的不帶冒號的字，今天都只有一種 status）進開放待辦。代價：一個不帶冒號的字可能多出第二種 status 而測試看不到。
- **範圍外的觀察**：重審的三點（1.0 的寫入者照樣往含有不認得事件的 `history.jsonl` 追加；`backup manifest --conclusion all` 把讀不動的 run 卡當成不是這個 dataset 的而略過；子集名稱不受新規則檢查）與修正波的兩點（從 run id 組出的 id 必須經 `open_derived`；`fuse ablate` 的 id 不檢查）進開放待辦。代價：現在沒有；每一項都是 1.x 的事。

### 審查

每個 task 一位實作者、一位審查者。Task 1、2 的實作者與審查者是 opus，Task 3 到 6 是 sonnet，Task 7 的實作者是 opus。

- **Task 1**：Approved，沒有 Critical / Important。實作者改了兩個既有測試：`tests/unit/submit/test_final.py` 偽造的 `p-late` 列是抄 `p-good` 的判決，現在帶著別的主張的 sha、被正確地丟掉，所以改成經 `log_claim` 登記；`tests/unit/test_append_only_ledgers.py` 釘住的判決列多四個 null 鍵。控制者判定兩者都是這個 task 本來就會造成的。diff 裡看不出相容性測試有沒有跑，控制者在 `c97b333` 重跑 `test_compat_v0170.py` 與 `test_compat_v0180.py`（46 passed）。四個 Minor 延後；其中「升級說明沒寫 0.18 讀新判決列會 FAIL」由 `6ad13ac` 補上（「從 0.18 升上來」第 13 項），其餘三個在開放待辦。
- **Task 2**：第一次執行在中途因 API 逾時中斷，留下未 commit 的改動，同一位實作者接著做完。Approved，沒有 Critical / Important。實作者提的五點：整份形狀不對的文件變成 `newer_format:`（見裁決）；來源稽核有三種情況說 `newer_format:` 而不是 `mismatch:`，仍是 `IntegrityError`、FAIL；`snapshot.json` 不檢查版本（見 `TraceDoc` 的裁決）；`tests/unit/code/test_code_schema.py` 的 leaf-import 測試改名，允許清單多了 `mlverify.core.records`；清單外的四個讀取點依 P3 接上。控制者 grep 確認沒有地方把 `ValidationFailed` 或 `MLverifyError` 包成 ABORT 類別重丟。六個 Minor 延後。
- **Task 3**：沒有發現。掃描找到 892 個建構呼叫，472 個帶字，118 個不同的字；改名前只有 `locked` 與 `manifest_incomplete` 出現在兩種 status 下。開工時答應過使用者：掃到第三個撞名的字就停下來問怎麼分。沒有第三個，所以沒有問。審查者 grep 確認沒有文件還把 `locked:` 用在封槍、把 `manifest_incomplete` 用在走訪漏檔。三個 Minor 延後。
- **Task 4**：實作者回報 `data lineage` 在資料集不存在時是 ABORT（`PlanMismatchError` 的 `plan not found`），所以把名字測試放寬成 FAIL 或 ABORT。控制者在審查前請實作者把九個命令的 status 逐一釘住（`228b7e5`：`lineage` 是 ABORT，其他八個是 FAIL），並在最後的程式上重跑。審查結果是 Needs fixes：一個 Important（`.claude/skills/mlverify-train-submit-backup/reference.md` 與鏡射仍說失敗的 `submit stage` 的 `code=` 帶快照 id），四個 Minor（extend-registry skill 的 grep 樣式 `cmd=audit\.` 對不到新名字；沒有測試看成功的 VERDICT 帶 `dataset=`；文法第 2 條說「失敗時」，其實 FAIL 與 ABORT 都算；`code_snapshot=` 會有兩種值）。第 4 個 Minor 由 R14b 回答；Important、R14b 與前兩個 Minor 在一輪修正裡做完（`694a950`），重審沒有新的問題。第 3 個 Minor 由 `6ad13ac` 改掉（之後又由 F2 縮窄）。
- **Task 5**：Approved，沒有 Critical / Important。控制者確認 `__version__` 仍是 `1.0.0rc1`。兩個 Minor 延後。
- **Task 6**：Approved，沒有 Critical / Important。控制者在 `4b51456` 跑兩個相容性測試、`test_reason_words.py` 與 `test_public_api.py`（50 passed），並確認三個 commit 各帶自己的 CHANGELOG 項。審查者指出 `[1.0.0rc1]` 的「輸入的邊界」中間多一個空行、後面多一個空行，由 `6ad13ac` 改掉；另一個 Minor 延後。
- **Task 7**（`6ad13ac`）：沒有單獨的審查；整條分支的審查讀了它改的每一份文件。

**整條分支的審查**（`1c27058..6ad13ac`）：一位審查者，用能力最強的模型，讀整條分支的 diff、計畫與執行紀錄，每個發現都在 scratch data root 裡用腳本證明。相容性的實驗是用分支起點 `1c27058` 的原始碼寫紀錄、再用分支的程式讀。結果：0 Critical、6 Important、7 Minor，結論是修了再合併。

- **I-1**：`low_disk:` 與 `disk_full:` 各有兩種 status，承諾的「一個字一個 status」不成立；字的測試只掃錯誤類別的建構呼叫，看不到命令回傳的 `reason` 字串。審查者用自己的掃描找到。
- **I-2**：文法第 2 條說 FAIL 時第三個是 `reason=`，命令把 FAIL 當成結果回報時不成立（`eval judge --strict` 沒有 `reason=`，`artifact verify` 的 `reason=` 在第五個）。在 scratch 世界跑出的 VERDICT 行看到。
- **I-3**：承諾說 `reason=` 以 `newer_format:` 開頭，實際的值是 `ValidationFailed: newer_format: …`，文法也沒說字在哪裡。對照 `run_command` 的程式與實際的行找到。
- **I-4**：`newer_format` 的規則寫成涵蓋 mlverify 寫的每一種紀錄，但 `history.jsonl` 不認得的事件被略過、`train.log.jsonl` 與 unseal log 寬鬆地讀、讀不動的程式碼追蹤讓等級靜靜降低、`snapshot.json` 的版本沒人讀、讀不動的 `label_set.json` 是沒有字的 ABORT。在 `history.jsonl` 加一個不認得的事件之後，`eval status`、`next`、`eval measure` 都照常結束；其餘是讀程式確認。
- **I-5**：名字的兩種新拒絕在讀的時候也跑，0.18 用 `--evidence aux=<檔>` 寫的 run 卡在分支上讀不動（`eval status` WARN、`eval measure` 與 `backup manifest` FAIL）。用起點寫、分支讀找到；審查者也在 Windows 11 上試過，這些裝置名大多建得起來。
- **I-6**：判決的 provenance entity id 由整列的 dump 雜湊而來，四個新欄位讓 1.0 之前的列換了 id；起點建的 SQLite 索引在分支上 `verify-index` FAIL、`sync` FAIL `canonical_drift:`，跟升級第 5 項「SQLite 索引不受影響」矛盾。同樣用起點建、分支讀找到。
- Minor：M-1 `ledger_locked:` 含有 `locked:`；M-2 `cmd=` 的說明漏了不在群組裡的命令；M-3 到 M-6 見開放待辦；M-7 是這一節裡三句「之後的 commit 補上」，由收尾的 commit 改掉。審查者也把各 task 延後的 Minor 重新分過：要在推送前修的是回傳 `reason` 的掃描缺口、文法第 2 條、`snapshot.json` 與追蹤與 `load_label_set`、讀時的名字檢查、這三句；其他維持開放。執行期的裁決都判為合理，其中 P1、P3、P7 與 `TraceDoc` 的裁決判為不夠完整（分別對到 I-1、I-4、I-5、I-4）。

**修正波**（`e020fcb` 到 `34b017d`）：一位修正者，照 F1 到 F6 與 M-1、M-2 的裁決做了 6 個 commit。第一次執行在做完三個 commit 之後碰到用量上限，F5 的改動還沒 commit；使用者說再試，同一位修正者接著做完，先從 `git status` 與 `git diff` 確認改動完整。修正者提的五點：`AWAITING_SPLIT` 等使用者決定；`cli.md` 的例外清單比要求的多（`samples.jsonl` 與預測檔的列、`env.<n>.json`、provenance 圖，`train.log.jsonl` 其實有人讀）；升級第 5 項是看 diff 判斷的；新的內部 `open_derived` 必須給從 run id 組出的 id 用，`fuse ablate` 的 id 不檢查；F2 的釘樁測試與兩個 F5 的 writer 測試沒有先看過失敗（它們釘的是現有的行為）。

**重審**：同一位審查者在 `34b017d` 重跑實驗。中途 session 重啟過一次，重審與全套測試都重新開始。結果：
- 起點寫的、evidence 叫 `aux` 的 run 卡：`eval status` OK、`next` OK、`backup manifest --conclusion run:r1` OK（修正前是 WARN、WARN、FAIL）。
- 起點建的 SQLite 索引：`provenance status`、`verify-index`、`sync` 都 OK，hash 與重建的一樣（修正前是 WARN、FAIL、FAIL `canonical_drift:`）。
- `history.jsonl`：不認得的事件讓 `eval judge` FAIL `newer_format:`，沒有 `event` 的列 FAIL `bad ledger row`，缺 `subset` 的 `replace` 列照舊略過。
- 起點寫的 run `aux`、`aux.v1` 與帶 evidence `aux` 的 run：讀、`--replace`、加新 evidence 都 OK；九種新建的裝置名 id（run、evidence、plan、主張、產物 id、新的 kind、清單、dataset 等）都 FAIL `invalid name`，沒有建出任何目錄。
- `fuse build --run prn`：OK，建出 `runs/prn/`（N-1）。
- 字的測試的突變檢查：在 `src` 的 scratch 複本裡放一個以七種寫法回傳 reason 的模組，新寫法都被要求登記 status，回傳與丟出 status 不同的字讓兩個測試失敗。

六個 Important 都處理了（I-1 照 F1 的裁決），沒有新的 Critical / Important；新的 Minor 四個（N-1 到 N-4），範圍外的觀察三個，修正者的五點都判為不用再改。沒有跑的：對裝置名 run 的 `train run --resume`（只讀了程式）、PostgreSQL、POSIX。

### 測試結果

下表是每個 task 跑的聚焦測試，都在 Windows、Python 3.12（`.venv`）上，`--no-cov`。全套測試在後面另一張表。

| commit | 範圍 | passed | skipped | failed | 備註 |
|---|---|---|---|---|---|
| `c97b333` | `tests/unit/measure`、`submit`、`gates`、`test_cli_eval.py`、`test_cli_next.py`、兩個相容性測試 | 1105 | 0 | 0 | 兩個修正之後的最後一次 |
| `c97b333` | `tests/unit/backup`、`provenance`、`test_append_only_ledgers.py`、`test_cli_submit.py`、六個 `test_e2e_*`、`test_gc_references.py`、`test_regression_gate.py`、`test_public_api.py` | 1160 | 5 | 1 | 失敗的是釘住位元組的判決列，改了之後那兩個檔 63 passed |
| `c97b333` | `test_compat_v0170.py`、`test_compat_v0180.py`（控制者） | 46 | 0 | 0 | |
| `448a8a4` | `tests/unit/core`、`measure`、`submit`、`artifact` | 1251 | 1 | 1 | 失敗的是改了斷言的授權測試；改了之後 `test_authorization.py` 90 passed |
| `448a8a4` | `tests/unit/data`、`code`、`backup` | 978 | 6 | 0 | |
| `448a8a4` | `tests/unit/train`、`fuse`、兩個相容性測試 | 516 | 5 | 0 | |
| `448a8a4` | `tests/unit/provenance`、`test_cli_eval.py` | 895 | 5 | 0 | |
| `e02f35d` | `test_reason_words.py`、`tests/unit/submit`、`backup`、`gates`、`test_cli_submit.py`、`test_cli_backup.py`、`test_e2e_submit.py`、`test_e2e_backup.py`、`test_regression_gate.py` | 942 | 0 | 0 | |
| `228b7e5` | `test_cli.py`、`tests/unit/core`、`data`、`submit`、`provenance/test_cli_diff.py`、`test_cli_submit.py`、`test_e2e_flow.py`、`test_e2e_submit.py`、`test_quickstart_example.py` | 1209 | 1 | 0 | 在拿掉一行沒用的 `import re` 之前跑；拿掉之後 `test_cli.py` 重跑通過 |
| `694a950` | `test_cli.py`、`tests/unit/submit`、`test_cli_submit.py`、`test_e2e_submit.py`、`test_reason_words.py` | 616 | 0 | 0 | 修正那一輪 |
| `8ef8530` | `tests/unit/core`、`submit`、`backup`、`gates`、`provenance/test_index.py`、`test_public_api.py`、`test_e2e_shared_ledger.py` | 1142 | 1 | 0 | |
| `8ef8530` | `test_cli_submit.py`、`test_e2e_submit.py`、`test_e2e_code.py`、`test_e2e_backup.py` | 39 | 0 | 0 | |
| `f977e82` | `tests/unit/core`、`artifact`、`data`、`fuse`、`train`、`test_reason_words.py` | 1237 | 6 | 0 | |
| `4b51456` | `test_cli.py`、`tests/unit/core`、`measure`、`gates`、`test_cli_eval.py`、兩個相容性測試、`test_reason_words.py` | 898 | 1 | 0 | |
| `4b51456` | 兩個相容性測試、`test_reason_words.py`、`test_public_api.py`（控制者） | 50 | 0 | 0 | |
| `6ad13ac` | `test_public_api.py`、`test_skills_plugin.py`、`test_package.py`、`test_regression_gate.py`、`test_rename_to_mlverify.py`（讀這次改的文件的測試） | 74 | 0 | 0 | 只改文件 |

每個行為改變的新測試都先在舊程式上看過失敗（修正波的三個釘樁測試除外，見審查）。

修正波的聚焦測試（Windows、3.12、`--no-cov`；長的分批跑）：

| 範圍 | passed | skipped | failed | 備註 |
|---|---|---|---|---|
| `tests/unit/core`、`artifact`、`data`、`test_public_api.py`、兩個相容性測試、`test_reason_words.py` | 830 | 1 | 0 | F5 的程式上 |
| `tests/unit/train`、`fuse`、`measure` | 800 | 5 | 0 | |
| `tests/unit/submit` | 527 | 0 | 0 | |
| `tests/unit/backup`、`gates` | 343 | 0 | 0 | |
| `tests/unit/code` | 462 | 6 | 0 | |
| 最上層的 `tests/unit/test_*.py`（五批） | 683 | 17 | 0 | 291 + 91 + 141 + 71 + 89 |
| `tests/unit/provenance`（四批，F6 之後） | 859 | 5 | 0 | |
| `test_cli.py`、`test_skills_plugin.py`、`test_public_api.py`、`test_reason_words.py`、兩個相容性測試、`test_package.py` | 119 | 0 | 0 | 文件 commit `34b017d` 之後 |

重審另外跑了 204 + 57 + 2 個聚焦測試，都通過。

全套測試（Windows）：

| commit | Python 與跑法 | passed | skipped | failed | 時間 | 覆蓋率 |
|---|---|---|---|---|---|---|
| `ac28a85`（分支之前，上一節） | 3.12，`.venv`，`--cov` | 4353 | 114 | 0 | 26 分 07 秒 | 96.41% |
| `4b51456` | 3.12，`.venv`，`--cov` | 4428 | 114 | 0 | 23 分 44 秒 | 96.44% |
| `6ad13ac` | 3.11，`--isolated` | 4428 | 114 | 0 | 20 分 11 秒 | |
| `6ad13ac` | 3.13，`--isolated` | 4428 | 114 | 0 | 19 分 18 秒 | |
| `6ad13ac` | 3.14，`--isolated` | 4428 | 114 | 0 | 20 分 37 秒 | |
| `34b017d` | 3.12，`.venv`，`--cov` | 4451 | 114 | 0 | 29 分 13 秒 | 96.45% |
| `34b017d` | 3.11，`--isolated` | 4451 | 114 | 0 | 22 分 10 秒 | |
| `34b017d` | 3.13，`--isolated` | 4451 | 114 | 0 | 21 分 15 秒 | |
| `34b017d` | 3.14，`--isolated` | 4451 | 114 | 0 | 22 分 47 秒 | |

`6ad13ac` 只比 `4b51456` 多改文件。`34b017d` 的四次是在程式為 `34b017d`、工作樹裡有這個收尾 commit 還沒提交的文件改動時跑的；這些改動裡只有 `CHANGELOG.md` 被測試讀到（`tests/unit/test_package.py` 讀它的 `## [` 標題）。跟分支之前的 `ac28a85` 比，多 98 個測試通過，skipped 一樣是 114，覆蓋率高 0.04 個百分點（96.41% → 96.45%）；跟 `6ad13ac` 比多 23 個，是修正波加的測試。`34b017d` 的四次是在同一台機器上同時跑的（3.12 從 23:27:55 起，其他三個從 23:34:02 起），所以比之前的幾次久，不是變慢。 Task 6 釘住的三個值在四個版本上都成立。在 Claude 桌面 app 的 shell 裡已知會失敗的 14 個 code-trace 測試，在任何一次全套與涵蓋它們的聚焦測試裡都沒有出現。

### 拆字（2026-12-07）

使用者對兩個磁碟的字的回答是「照建議拆」。做在 `ac19e03`，兩個測試的名字在 `c536b83`。

- 訓練命令失敗後 `train run` 對磁碟的兩個診斷改用新字：console 有磁碟滿的字樣是 FAIL `child_disk_full:`，可用空間低於門檻是 FAIL `child_low_disk:`。`low_disk:` 只剩第一次寫入前可用空間不足的 ABORT，`disk_full:` 只剩 mlverify 自己的紀錄寫不下的 ABORT。字不帶 `child_` 是 mlverify 自己停下（exit 2），帶 `child_` 是訓練命令失敗後的診斷（exit 1）。
- 程式只改 `train/disk.py` 的兩個字串；`cli_train.py` 照舊把它放進 `reason=` 與人看的那一行。
- 測試先改，看過 10 個失敗才改程式。`test_reason_words.py` 的表換成兩個新字，多一個 `test_the_disk_words_say_who_stopped`：不帶前綴的字只被丟出、只對 ABORT，`child_` 的字只被回傳。
- 文件：`[1.0.0rc1]` 的「一個 `reason=` 字只對一個 status」與升級第 11 項、`cli.md`、`CLAUDE.md` 與 `AGENTS.md`、三個 skill 檔與它們的鏡射。`[1.0.0rc1]` 裡提到 `AWAITING_SPLIT` 的子句拿掉了（N-3）。

裁決：

- **S1**：`train.log.jsonl` 的 `note` 事件照舊寫 `key=disk_full` 或 `key=low_disk`，`DiskFailure.key` 不變。紀錄的 key 不是 `reason=` 的字，改它會讓 0.16 以來寫的紀錄換形狀，沒有好處。代價：log 裡的 key 與 VERDICT 的字差一個 `child_` 前綴，讀的人要知道（寫在 `cli.md` 與 skill 的 reference）。
- **S2**：`AWAITING_SPLIT` 與守著它的測試刪掉，不是留一個空的清單。空的豁免清單是下一個撞名的字可以停的地方；沒有它，回傳的字與丟出的 status 不同時測試當下就失敗。代價：以後再撞名，要先修或先問才過得了測試，這是原意。
- **S3**：新字裡含有舊字（`child_low_disk:` 含 `low_disk:`），跟 `ledger_locked:` 含 `locked:` 一樣。名字照使用者同意的不改，升級第 11 項多一句「要分辨就比整個字」。代價：用子字串比對的腳本分不出 ABORT 與 FAIL，以前也分不出。
- **S4**：審查的三個 Minor。`test_cli_train.py` 有兩個測試的名字還帶舊字，改了（`c536b83`）。`disk.py` 模組說明裡「1.0 以前」那一句留著，它說明 log 的 key 與 VERDICT 的字為什麼不同。升級第 11 項很長、磁碟這一句容易被略過，不拆：那一項就是腳本要跟著改的 VERDICT 變更，Added 那一條也單獨寫了。代價：讀升級清單的人可能漏看。

審查：一位審查者（唯讀）讀 `a060c61..ac19e03` 的 diff。結論是符合要求、品質可以，0 Critical、0 Important、3 Minor（見 S4）。它從程式確認了三件事：`reason` 的文字不落地（`note` 事件只有 `key`、`marker`、`free_bytes`），diff 裡沒有任何讀取端或 schema，現行文件裡沒有殘留的舊 FAIL 字。它沒有跑 ruff 與全套測試，也沒有檢查新的 f-string 拼錯字時掃描抓不抓得到。

測試（Windows；四個全套同時跑）：

| commit | 範圍 | passed | skipped | failed | 時間 | 覆蓋率 |
|---|---|---|---|---|---|---|
| `ac19e03` | 全套，3.12，`.venv`，`--cov` | 4451 | 114 | 0 | 29 分 59 秒 | 96.45% |
| `ac19e03` | 全套，3.11，`--isolated` | 4451 | 114 | 0 | 20 分 07 秒 | |
| `ac19e03` | 全套，3.13，`--isolated` | 4451 | 114 | 0 | 21 分 32 秒 | |
| `ac19e03` | 全套，3.14，`--isolated` | 4451 | 114 | 0 | 20 分 34 秒 | |
| `c536b83` | `test_cli_train.py`、`test_regression_gate.py`，3.12，`--no-cov` | 47 | 0 | 0 | | |

測試數跟 `34b017d` 一樣是 4451：少一個守 `AWAITING_SPLIT` 的測試，多一個 `test_the_disk_words_say_who_stopped`。`c536b83` 只改兩個測試的名字，全套沒有在它上面重跑。Linux、macOS 與 PostgreSQL 仍然沒跑。

### 接到 main 上（2026-12-08）

上一節的分支推成 #83 之後，本分支的 21 個 commit 接到它的 head 上；#83 合併後再換到 main 的合併 commit 上，兩棵樹相同。沒有衝突，每個 commit 的改動與原本相同（`git range-diff`）。本節引用的 hash（`c97b333` 到 `68ced22`、`1c27058`、`ac28a85`）屬於沒有 push 的本機分支，在 GitHub 上找不到，要找對應的 commit 用標題。接上去之後重新驗的（下面兩個修正寫進來之前的那棵樹）：

- Linux 全套（WSL，Ubuntu 26.04、系統的 Python 3.14.4）：4450 passed、124 skipped、0 failed，覆蓋率 96.41%。這條分支第一次在 Linux 上跑；比 #83 的 4352 多 98 個，跟 Windows 上多的數目一樣。
- Windows 3.12：這條分支改到的 52 個測試檔，加 `test_public_api.py`、`test_package.py`、`test_rename_to_mlverify.py`，1350 passed。Windows 的全套沒有重跑：上面 `ac19e03` 的四次是搬動前跑的，搬動沒有改任何一個 commit 的內容；由 CI 的三個 Windows job 驗。
- `ruff`、改名腳本的 `--check`、`uv build`、`scripts/check_dist.py`（3.11 到 3.14 四個版本的 smoke）、`twine check --strict`、`examples/quickstart.py`、`claude plugin validate` 對 plugin 與 marketplace。
- 沒有重做：審查。macOS 仍然沒有人跑過（CI 沒有 macOS 的 job）。PostgreSQL 的整合測試本機沒跑，CI 的 `postgres` job 在 PR 改到 `src/mlverify/` 時會跑。

搬動時找到、各用一個 commit 改掉的：

- 兩份 README 說「取自實際輸出」的 `data.split` 那一行少了 `dataset=demo`。這條分支讓它成功時也印 `dataset=`（main 上的輸出是 `cmd=split status=OK plan=…`，沒有這個欄位），README 那一行當時只改了 `cmd=`。對過 quickstart 的實際輸出，README 引的另外五行相符（其中兩行用 `…` 省略了路徑與 id）。改完之後重跑讀 README 的三個測試檔（83 passed）。
- 前面三處寫「最後一節『rc1 前補的兩項』」。這一節加進來之後它不再是最後一節，改成只說節名。

### 開放待辦

**推送與打 tag 之前要先解決的**

- 已解決（2026-12-07，見上面的「拆字」）：`low_disk:` 與 `disk_full:` 各有兩種 status。

計畫先列下的：

- 只差大小寫的兩個 id 現在建得起來（例如 `Baseline` 與 `baseline`），這樣的 data root 搬不到 Windows 或 macOS。要擋就在每個建立 id 的地方查同一層的既有名字，用新的 `reason=` 字（1.x 的 MINOR）。
- `eval judge` 與 `submit stage` 的 VERDICT 不印判決用的門檻（`t_min`、`min_bases`），`submit.yaml` 也沒有准入的下限，任何門檻判出的 PASS 都准入。要補就加 VERDICT 欄位與 `submit.yaml` 的選用欄位，都是 MINOR。
- DICOM 與 COCO 匯入缺相依套件時的失敗沒有 `reason=` 字，status 不在承諾內。給它一個新字是 MINOR。
- `WriteResult.fields` 在承諾清單上，但框架沒有讀它：`submit/stage.py` 只用 `rows`、`samples`、`missing`，writer 填的 `fields` 不會出現在任何地方。要嘛讓 `submit stage` 把它放進 VERDICT 或 `stage.json`（MINOR），要嘛在 `python-api.md` 寫明它目前沒有作用。
- `fix/open-minors`（W8，`mlverify report`）合併前要對過三件事：讀判決要經 `bound_judgements`（`submit/gate.py` 的 `latest_judgements` 已經改成經過它），台帳路徑用 `configs_submissions_log`，`data` 命令的名字帶 `data.` 前綴。rebase 之後 grep 這三個名字、跑它的測試。
- 審查報告的第二批（C-1、C-2、B-1 到 B-3、D-H1、D-H2、D-H3，以及 C-4 的措辭）還沒排程。

讀紀錄與 `newer_format`（Task 2、整條分支的審查）：

- 程式碼追蹤與 `snapshot.json` 現在是 `cli.md` 寫明的例外，但仍然是靜靜地處理：讀不動或較新版寫的追蹤讓那次嘗試的等級從 `traced` 降成 `snapshot`，不報 `newer_format`（`code/grade.py`、`train/coderun.py`）；`snapshot.json` 寫了 `schema_version`（`code/scan.py` 的 `_SNAPSHOT_SCHEMA`），沒有地方讀它，`code verify` 只比位元組。要關掉就讓讀追蹤的地方把 `newer_format` 說出來（例如 WARN 或 `code_gaps=` 裡的一個原因），並替 `snapshot.json` 加讀取時的版本檢查。
- `code/snapshot.py` 的 `_manifest` 依訊息是否以 `bad manifest:` 開頭決定要不要轉成 `IntegrityError` `mismatch:`。程式碼快照的 manifest 有不認得的欄位或更高的 `schema_version` 時，現在以 `ValidationFailed` `newer_format:` 出去（仍是 FAIL）；那段 docstring 沒寫這條路，也沒有測試。要關掉就補 docstring 與測試，或改成依例外類型分流。
- `mlverify.core.records` 處理 `union_tag_invalid` 的分支照現在的寫法不會觸發：pydantic 把 union 的位置放在 `loc`，最後一段不是 `event`。目前沒有模型用這種 union；第一個用的模型出現時，補測試並修判斷。
- `schema_version` 寫成 JSON 字串 `"2"` 時，寬鬆轉型讓它走回舊的訊息，不是 `newer_format:`。mlverify 自己不會寫字串；要一致就先拒絕非整數。
- 四行的 `schema_version` 驗證器在八個模型裡各寫一次（計畫要求這樣寫）。抽成一個共用的驗證器是 PATCH。
- 1.0 的寫入者（`eval ingest --replace` 等）照樣往一份含有它不認得的事件的 `history.jsonl` 追加，不先讀它（`submissions.jsonl` 則在鎖裡嚴格讀過才寫）。要關掉就在追加前讀一次並 FAIL `newer_format:`。
- `backup manifest --conclusion all` 建清單時，把讀不動的 run 卡當成「不是這個 dataset 的」而略過（`backup/evidence.py`），較新版寫的這個 dataset 的 run 卡會不出聲地漏掉。要關掉就把這種 run 記進 `skipped=` 或讓命令 FAIL。
- M-3：`next` 把每份主張都經過 `effective_params`，而它現在拒絕含分隔符的參數。0.18 寫下、用外掛指標、參數值含 `,`、`=` 或 `|` 的主張（0.18 預登記時不檢查值）本來就判不了，現在還讓那個 dataset 的 `next` 整個 FAIL。這是讀程式得到的，沒有跑過。要關掉就讓 `next` 把這份主張列成待辦或 `held:`，不讓整個命令 FAIL。
- M-4：0.18 使用者遇到讀不動的紀錄時，`reason=` 是多行的 pydantic 原文（例如 `2 validation errors for RunCard …`）。訊息不在承諾內；要改善就把它摺成一行、說出哪個欄位。
- M-5：provenance 圖（`provenance/graph.py`）讀的是原始的判決台帳，所以把別的 checkout 的外來判決列也畫成這個 checkout 的判決。只影響顯示；要關掉就經 `bound_judgements` 讀，或把外來的列標出來。
- M-6：手寫的 `submit.yaml`、`dataset.yaml` 打錯一個鍵時，訊息先說「較新的 mlverify 寫的（升級這一版）」，再說「或被手改過」，比較可能的原因排在後面。只是措辭；這兩種檔可以把順序反過來。

`reason=` 字（Task 3、Task 4、重審）：

- `tests/unit/test_reason_words.py` 現在也掃回傳的 `reason`，但仍看不到幾種寫法：屬性呼叫（`errors.ValidationFailed(...)`）、`as` 別名、先組在變數裡的訊息或 reason、`.format()` 與 `%`、`fields.setdefault("reason", …)`、定義在 `mlverify.core.errors` 以外的子類別。`Scan.skipped` 有計數，但沒有測試限制它。要關掉就擴充掃描，或替 `skipped` 加上限的斷言。
- N-4：測試的 `WORD` 要求字後面接 `:`，不帶冒號的字只從 `backup verify` 的 `REASONS` 讀，所以 Ctrl+C 的 `interrupted` 與丟出的不帶冒號的字（例如 `cli_provenance.py` 的 `unsupported_backend`、`pg_service_requires_postgresql`，`provenance/postgres.py`、`provenance/strategy.py` 裡的幾個）不在測試裡。今天都只有一種 status。要關掉就讓掃描在拿掉前綴之後也認整個只是識別字的值，並把 `interrupted` 加進表。
- 同一個函式裡同時有 `newer_format(...) or …` 與別的例外類別時，P1 的歸屬規則會把 `newer_format` 也算給那個類別。今天沒有這樣的函式；出現時掃描會誤報撞名，到時候把歸屬改成只看同一個 raise。
- `tests/unit/backup/test_completeness.py` 以子字串 `"walk_incomplete:" in verdict` 斷言，可以改成錨定在 `reason=` 欄位上。
- `data lineage` 在資料集不存在時是 ABORT（`PlanMismatchError` 的 `plan not found`，沒有字），其他八個 `data` 命令是 FAIL。這是審查 D-H4 的「plan not found」，不在第一批；`tests/unit/test_cli.py` 的 `test_data_commands_are_named_data_dot` 釘住這個現況，改的時候一起改。

判決綁主張（Task 1）：

- `measure/judge.py` 讀預登記台帳兩次（`bound_judgements` 與 `claim_shas` 各一次）。合成一次是 PATCH。
- `measure/judge.py` 的 tuning 分支仍然自己算 `next(iter(pairs.values()))[0].plan_id`，跟新算的 `plan_id` 重複。改成共用一個值是 PATCH。
- 沒有測試直接驗證：同 id 的外來判決列不算之後，那份主張在 `eval status` 裡過了 48 小時會變成沒有判決的主張。補一個測試即可。

名字與參數（Task 6、修正波、重審）：

- N-1：`fuse build --run` 自己指定的新 run id 不檢查新規則，`fuse build --run prn` 建得出 `runs/prn/`（`cli_fuse.py` 收下 id，`fuse/build.py` 沒有檢查）。在 run 還不存在時檢查，是 1.x 的新拒絕（MINOR，照版本規則要用新的 `reason=` 字）。
- `fuse ablate` 組出來的 id（`<配方>-minus-<run>` 的變體、`<配方>-admit-<run>` 的准入主張）不檢查新規則；組成它們的配方與 run 在建立時檢查過，檢查它們只會拒絕對 0.18 建的、像 `aux.v1` 這樣的配方做 ablate，所以沒有加。
- 從 run id 組出產物 id 的程式（evidence 副本、存取收據、程式碼追蹤）必須經內部的 `open_derived` 開產物，不能用 `ArtifactWriter.create`；否則 0.18 建的、像 `aux.v1` 這樣的 run 在 `--resume` 時會被拒絕。之後新增這類寫入點時要記得；可以加一個測試，用名字像 `aux.v1` 的 run 走過每個寫入點。
- 子集名稱只經 `validate_name`（`measure/runs.py`），不受新規則檢查，子集 `con` 會寫出 `predictions/con.jsonl`。要擋就在新子集第一次寫入時檢查，是 1.x 的新拒絕（MINOR，用新的 `reason=` 字）。
- 這台機器沒有裝 mypy，repo 也沒有設定型別檢查，`run_command` 拿掉的 `# type: ignore` 只有 ruff 看過。在裝了 mypy 的環境跑一次即可確認。
- `measure/metrics/base.py` 對 key 與 value 的檢查是一個很密的 `any(...)`，換行字元寫成 `chr(10)`、`chr(13)`（這台機器的工具會解碼跳脫字元，所以是刻意的）。拆開寫是 PATCH。

測試整理（Task 5）：

- ruff 重排之後，`tests/unit/test_cli_submit.py` 與 `tests/unit/submit/test_sync.py` 有註解掛在右括號上，只是外觀。
- 沒有測試證明 `ledger: shared` 時 configs 底下的台帳檔被忽略。補一個測試即可。

沒有跑過的與之後的做法：

- 重審沒有跑：對名字是裝置名的既有 run 做 `train run --resume`（只讀了 `train/run.py`：新檢查只在 id 還沒有紀錄的分支）、PostgreSQL 後端（I-6 只在 SQLite 上證明，圖的程式兩者共用）、POSIX（全部在 Windows 上跑，Linux 與 macOS 等推上去後的 CI）。0.17 形狀的紀錄也沒有用實驗讀過，只有單元測試裡 0.18 形狀的列。
- 審查者的建議：凍結之後，在 CI 裡保留一個由上一個發版寫的 data root，用候選版去讀它。這次兩個相容性的退步（I-5、I-6）都是這樣找到的，從新程式寫的單元測試看不到。

## rc 期間的修正（2026-12-09 起）

rc 期間只修回報的問題（W9 第 11 步）。每一件在這裡記一條；發 `1.0.0rc2` 或 `1.0.0` 時，CHANGELOG 的條目從這一節整理。

### 1. 給人看的分數行不印浮點雜訊（`fix/judge-readable-scores`）

使用者看 README 時問：「t = 多少」這類小數字真的有必要放嗎？README 的 quickstart 輸出引用了 `mlverify eval judge` 的原樣輸出，`baseline=0.6833333333333333`、`delta=0.19999999999999996` 這種長小數來自程式用 `repr` 印分數。

- `eval judge` 每個子集的那一行，與 `eval report` 的 last-vs-last 那一行，分數改成四位有效數字（`_score`，`f"{value:.4g}"`）：`valA  baseline=0.6833 candidate=0.7333 delta=0.05 t=0.60`。`t` 原本就是兩位小數，不變。
- 只改給人看的行。VERDICT 行、`--json` 的 `result`、readings、judgements 都還是完整的值。
- 兩份 README 的兩段 quickstart 輸出換成重跑 quickstart（0.93 與 0.80 兩個版本，Windows）得到的新行；「再讓它失敗一次」那段補一句白話：`t` 是分數差除以它的雜訊（重抽子集估出來的），主張要求 t ≥ 2.0，也就是差距至少是雜訊的兩倍。
- 測試：`tests/unit/test_cli_eval.py::test_judge_and_status_lines_show_scores_without_float_noise`（先寫、先失敗）。

裁決：

1. **四位有效數字，不是固定小數位。** 固定三位小數會把很小的指標或差距印成 `0.000`；有效數字對大小都適用（`812.25 → 812.2`、`0.00012345678 → 0.0001235`）。四位而不是三位：Kaggle 的榜單常到小數第四、五位，`0.98765` 與 `0.98712` 在三位時只差最後一位。代價：一萬以上的值會印成科學記號（`1.235e+04`），影像比賽的指標很少到這個量級；要看完整值用 `--json` 或台帳。
2. **算 PATCH。** 版本規則承諾的是 VERDICT 欄位與 `--json` 的 `cmd`、`status`、`fields`；這兩種行都不是 VERDICT 行，也不進 `fields`。有人用文字解析這兩行的話會看到不同的字，所以 CHANGELOG 要寫明。
3. **`submit status` 的 `public=` `delta=` 沒改。** 平台給的分數照平台的位數印才對；`delta` 也許有同樣的雜訊，沒人回報，留著。
4. **讀數照舊印完整的值**：`eval measure`、`eval anchor`、`eval sigma` 的行，與 `eval report` 上半的讀數行。讀數是量到的值本身，人會拿它跟錨點或另一台機器逐位比對；會四捨五入的只有比較（判決的分數行、report 的 last-vs-last）。代價：`eval report` 一份輸出裡上半完整、下半四位，`report` 的說明與程式註解寫明了。

審查（2026-12-09，獨立代理讀程式與 diff）：沒有 HIGH 以上。採納兩點：原本把第二種行寫成 `eval status` 的，實際是 `eval report`，紀錄與 commit 訊息已改；`report` 一份輸出兩種精度，加了註解與說明。沒採納：一萬以上改用別的格式（裁決 1 已寫明代價）、nan / inf 的測試（`.4g` 印成 `nan`、`inf`，不會丟例外）。

### 2. Windows 找外部程式時不找目前資料夾（`fix/windows-program-lookup`，#92）

12/8 的資安掃描留下的（W9 的開放待辦）：Windows 上 Python 3.12 起的 `shutil.which` 與 `CreateProcess` 都先找目前
資料夾。使用者選了計畫的建議，在 rc2 修。

- `core/proc.py` 新增 `resolve_program(name)`：帶路徑的值照原樣用；不帶路徑的名字只在 `PATH` 的絕對路徑項目裡找，
  相對與空的項目在每個平台都略過。Windows 上名字不帶 `PATHEXT` 的副檔名時只找 `<名字>.exe`。`run_as(program, runner)`
  讓啟動的是找到的完整路徑，記下的命令保留原本的名字。
- `_kill_tree` 用 `%SystemRoot%\System32\taskkill.exe` 的完整路徑；`SystemRoot` 是空值時用 `C:/Windows`；taskkill
  啟動不了時照樣 kill 子程序。
- 呼叫端：`git`（`core/build.py`、`code/roots.py`、`code/scan.py`、`train/gitstate.py`）、`nvidia-smi`（`train/env.py`）、
  `rclone`（`backup/dest.py`）、`kaggle`（`submit/platforms/kaggle.py`）。
- 測試（先寫、先失敗）：`tests/unit/core/test_proc.py` 新增的十個、
  `tests/unit/backup/test_dest_push.py::test_rclone_runs_the_program_found_on_path`、
  `tests/unit/submit/test_platforms.py::test_kaggle_runs_the_program_found_on_path`。其中
  `test_external_programs_are_found_through_resolve_program` 擋住之後在 `src` 裡直接呼叫 `shutil.which`
  （`core/proc.py` 與 `train/run.py` 除外）。Windows 3.12 全套 4476 passed、119 skipped。

裁決：

1. **只改找程式的地方，算 PATCH。** `reason=` 字與 status 不變；只有程式只放在 `PATH` 的相對項目裡的人，會從找到變成
   找不到。
2. **Windows 上不帶路徑的名字只找 `.exe`。** `.cmd` 與 `.bat` 包裝檔的每個參數都會被 cmd.exe 重新解析，提交訊息裡的
   `&`、`%` 可能被改掉或被執行。代價：只有 `kaggle.cmd` 的人會拿到 `kaggle_not_found:`，要在 `kaggle_command` 寫完整
   路徑；1.0.0rc1 在這種情況下同樣啟動不了它。
3. **`train/run.py` 找使用者的訓練命令時不改。** 那是使用者自己的命令，文件已經要求 Windows 上用 interpreter 的絕對
   路徑。代價：不帶路徑的訓練命令仍可能跑到 `--cwd` 裡同名的 `.exe`。
4. **`run_as` 只換真正的 runner 的 argv[0]**：測試注入的 runner 仍看到名字，既有測試的期望不必改。

審查（2026-12-10，獨立代理讀 diff）：沒有 Critical 或 Important。採納兩點（裁決 2，與 `SystemRoot` 是空值、taskkill
啟動不了的處理），各有先失敗的測試。沒採納、記著的：五個 backup 測試仍然 patch `shutil.which`，能過是因為模組共用；
防護測試只抓字面上的 `shutil.which(`；`resolve_program` 找 kaggle 約 67 ms，`shutil.which` 約 5 ms；`cli_submit.py`
用空白切 `kaggle_command`，路徑有空白就會壞（既有的，不是這次造成的）。
