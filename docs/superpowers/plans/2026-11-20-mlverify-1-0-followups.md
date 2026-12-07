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

### 開放待辦

- `tests/performance/provenance/evaluate_adaptive.py` 的 `_Environment.python_version` 仍限 `3.12.x`。這是「證據只收 3.12 校準」的規則，沒有動；若要接受別的版本的量測列，是另一個決定。
- **push 之後要換 branch protection 的必要檢查。** `main` 的必要檢查綁在 job 名稱上，舊名稱 `Tests (ubuntu-latest)`、`Tests (windows-latest)` 會消失，新名稱是七個 `Tests (<os>, py<版本>)`。push 之後要到 repo 設定把必要檢查換成新名稱，否則 PR 會一直等不存在的檢查。這是 repo 設定的變更，由使用者做或先取得同意。（2026-12-07 已換，見上一節。）
- DICOM 匯入器的 `--opt glob=` 樣式若以 `**` 結尾，3.11、3.12 比對不到檔案而 FAIL，3.13、3.14 會匯入底下所有檔案（`pathlib` 的 `**` 語意在 3.13 改了）。位置 `src/vcp/data/importers/dicom.py:47-53`。這個差異原本就在，現在落在支援範圍內，要決定統一成哪一種。
- 3.11 的環境解出 numpy 2.4.6、scipy 1.17.1，3.12 以上是 2.5.2、1.18.1。兩邊算出的讀數是否逐位元相同沒有量過；只確認過 quickstart 在四個版本上的雜湊、讀數 id 與快照 id 相同。
- `data materialize --workers N` 在 Linux 的 3.14 上會用 forkserver 當預設啟動方式，沒有跑過。
- `UV_LINK_MODE=symlink` 裝的環境裡，site-packages 的每個檔都是連到 uv 快取（`<cache>/archive-v0/…`）的 symlink，解開後不在任何 site 目錄裡，所以每個套件的模組都是 `outside`、trace 永遠 `incomplete`（在 WSL 上用 pyyaml 確認過）。這是 0.18.0 就有的行為，這次沒有動。要不要讓 site 目錄裡的連結也照名字算 `distribution`，等於決定「用連結裝進來的開發中套件」算不算缺口，是另一個決定。
- CI 的 3.14 job 用的是 runner 本來就有的 Python（ubuntu 是系統的，windows 是 toolcache 的），版本跟著 runner image 走，不由 workflow 或 `uv.lock` 決定；3.11–3.13 是 uv 下載的。這次的兩個問題都是因此才找到，所以沒有改成只用 uv 下載的（`UV_PYTHON_PREFERENCE=only-managed`）。代價是 image 一更新，CI 可能在沒有人改程式碼的情況下變紅。要不要兩種都跑，是另一個決定。
- README 寫「需要 Python 3.11 以上」，但 `uv sync` 會依 `.python-version` 使用 3.12。留到重寫 README 的工作流處理。
