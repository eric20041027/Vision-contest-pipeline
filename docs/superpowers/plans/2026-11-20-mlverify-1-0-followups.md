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

### 開放待辦

- `tests/performance/provenance/evaluate_adaptive.py` 的 `_Environment.python_version` 仍限 `3.12.x`。這是「證據只收 3.12 校準」的規則，沒有動；若要接受別的版本的量測列，是另一個決定。
- **push 之後要換 branch protection 的必要檢查。** `main` 的必要檢查綁在 job 名稱上，舊名稱 `Tests (ubuntu-latest)`、`Tests (windows-latest)` 會消失，新名稱是七個 `Tests (<os>, py<版本>)`。push 之後要到 repo 設定把必要檢查換成新名稱，否則 PR 會一直等不存在的檢查。這是 repo 設定的變更，由使用者做或先取得同意。
- DICOM 匯入器的 `--opt glob=` 樣式若以 `**` 結尾，3.11、3.12 比對不到檔案而 FAIL，3.13、3.14 會匯入底下所有檔案（`pathlib` 的 `**` 語意在 3.13 改了）。位置 `src/vcp/data/importers/dicom.py:47-53`。這個差異原本就在，現在落在支援範圍內，要決定統一成哪一種。
- 3.11 的環境解出 numpy 2.4.6、scipy 1.17.1，3.12 以上是 2.5.2、1.18.1。兩邊算出的讀數是否逐位元相同沒有量過；只確認過 quickstart 在四個版本上的雜湊、讀數 id 與快照 id 相同。
- `data materialize --workers N` 在 Linux 的 3.14 上會用 forkserver 當預設啟動方式，沒有跑過。
- README 寫「需要 Python 3.11 以上」，但 `uv sync` 會依 `.python-version` 使用 3.12。留到重寫 README 的工作流處理。

## W3 next 指令

### 判斷規則的來源

關卡、步驟、輸入的讀法與每道關卡產生哪些待辦，見 `docs/superpowers/plans/2026-11-20-mlverify-1-0-w3-next-command.md` 的「判斷規則」一節。

### 執行期的裁決

- 模組做成套件 `src/vcp/gates/`，不是 spec 寫的單一檔案 `src/vcp/gates.py`：讀取、各道關卡與報告分開，才不會變成一個超大的檔案。
- 加了 `--plugin`（spec 沒有）：比賽自己的 metric 要先登記，`next` 才讀得懂預登記，建議的指令也要帶同一個 `--plugin`。
- 第 4 關裡 `judge` 的待辦排在 `stage` 之前：先有判決才有東西可以 stage。
- 人看的第一行用 ASCII 的 ` | ` 分隔，不用 `·`：繁體中文 Windows 的主控台（cp950）印不出 U+00B7。

### 開放待辦

- 關卡 5 只能回報「已 stage」，`verify` 不留台帳事件，所以 `next` 分不出「驗過了沒」。
- 「比賽快結束」`next` 不知道：只要有上傳、沒有 final，就會建議 `submit final`；`deadline` 欄位目前沒有用到。
- 備份只在 `final` 之後建議；沒有測試資料集的比賽永遠到不了關卡 7。
- `board_rule: best` 的比賽，`final` 什麼都沒選（`chosen` 是空的）時 `next` 不給選取建議，雖然 `vcp submit select --none` 存在。
- 關卡 6 的前提只看已 stage 的 id 的上傳；對不是 stage 出來的上傳（例如 `foreign:`）它看不到。
