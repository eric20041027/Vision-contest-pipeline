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

都在 Windows 上跑。Linux 上的結果要等 2026-12-07 之後 push、CI 跑過才有。

### 相依套件的標記

無。`uv lock` 一次解開；核心與選用相依都不需要環境標記。lock 只多了 `tomli`（3.11 的條件相依），`numpy` 與 `scipy` 為了涵蓋 3.11 多解出一組較低版本（numpy 2.4.6、scipy 1.17.1），3.12 以上仍用原版本。

### 為了其他版本修了什麼

- `fix(provenance): resolve --out as given`：`prepare_output` 把已是 `Path` 的 `out` 又複製一次再 `resolve()`；3.11 的 pathlib 複製會把 `\?\C:...` 的筆誤重新解析成相對於 cwd 的絕對路徑，`out_not_absolute` 因此不觸發。改成不複製。位置：`src/vcp/provenance/render_mermaid.py`；測試是既有的 `test_a_path_that_resolves_drive_relative_is_refused`（3.11 紅、修後綠）。
- `test(provenance): keep the environment key test off the running Python`：`_Environment` 把 `python_version` 釘在 3.12（發表證據的校準直譯器），測試卻用實際 `runtime_environment()` 的版本。測試改為只換掉 `python_version`，仍檢查其餘鍵與鍵集合。位置：`tests/unit/provenance/test_adaptive_evaluation.py`。

### 開放待辦

- `tests/performance/provenance/evaluate_adaptive.py` 的 `_Environment.python_version` 仍限 `3.12.x`。這是「證據只收 3.12 校準」的規則，沒有動；若要接受別的版本的量測列，是另一個決定。
- **push 之後要換 branch protection 的必要檢查。** `main` 的必要檢查綁在 job 名稱上，舊名稱 `Tests (ubuntu-latest)`、`Tests (windows-latest)` 會消失，新名稱是七個 `Tests (<os>, py<版本>)`。push 之後要到 repo 設定把必要檢查換成新名稱，否則 PR 會一直等不存在的檢查。這是 repo 設定的變更，由使用者做或先取得同意。
