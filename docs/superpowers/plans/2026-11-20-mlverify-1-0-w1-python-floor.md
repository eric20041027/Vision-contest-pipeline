# MLverify 1.0 · W1：支援 Python 3.11 以上 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 `requires-python` 從只有 3.12 放寬成 3.11 以上、不設上限，並在 3.11 到 3.14 上實際跑過全套測試。

**Architecture:** 程式碼裡只有 9 處卡在 3.12：5 處 PEP 695 泛型語法、1 處 PEP 701 的 f-string、3 處 `os.DirEntry.is_junction()`。前 6 處改寫成 3.11 也能解析的寫法，並把 ruff 的 `target-version` 降到 `py311`，讓既有的 lint 關卡以後擋住同類語法。junction 判斷收進 `vcp.core.paths` 一個函式，3.11 走 reparse tag。之後放寬 metadata、重產 `uv.lock`、在其他版本跑全套，最後改 CI 矩陣。

**Tech Stack:** Python 3.11–3.14、uv 0.12.6、ruff 0.16.5、pytest、GitHub Actions。

**Spec:** `docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md`（§4.1）

## Global Constraints

- 2026-12-07 之前不 push、不開 PR。本計畫在本地分支 `feat/python-floor` 上做，從 `main` 開。
- 程式碼裡的名字一律還是 `vcp`。改名是 W6 的腳本最後才做，這裡不要先用 `mlverify`。
- `requires-python = ">=3.11"`，不設上限。CI 測 3.11、3.12、3.13、3.14。
- 開發預設仍是 3.12：`.python-version` 不動。
- 這一批不改任何寫入的位元組、VERDICT 欄位、`reason=` 字彙或 exit code。`__version__` 不動，`CHANGELOG.md` 的條目留給 1.0.0rc1 的發版 commit。
- 取時只用 `vcp.core.time.utc_now()` / `stamp()`；測試重寫檔案一律 `newline="\n"`。
- commit 格式 `type(scope): 說明`，一個 commit 一件事，不加 co-author trailer，不用 `git add -A`。
- commit 前跑 `uv run ruff check . && uv run ruff format --check .`。
- 全套測試在一般終端機跑。在 Claude 桌面 app 的 shell 裡有 14 個 code-trace 測試會因為路徑重導而失敗，那不是回歸。

## Review Focus

1. **Windows + Python 3.11 遇到指回上層目錄的 junction。** 走訪不能進去，否則會一路走到 reparse 上限。Task 2 的 `test_reparse_tag_route_sees_a_junction` 與 `test_is_junction_agrees_with_the_reparse_tag_route` 釘住。
2. **判斷不了的目錄項目（`lstat` 被拒）。** 應該當成連結、不進去，而不是當成一般目錄。Task 2 的 `test_an_unreadable_entry_counts_as_a_link` 釘住。
3. **訓練 venv 的 Python 比核心 venv 舊。** `vcp.train.env.PROBE` 是丟給訓練 venv 的直譯器執行的程式，它自己也要能在 3.11 解析。Task 1 的 `test_the_env_probe_parses_on_3_11` 釘住。
4. **開發或選用相依套件在 3.14 沒有 wheel**（`pycocotools`、`pylibjpeg-*`、`psycopg[binary]`）。核心相依不能因此被加上限。Task 3 的步驟 5 寫了處置。
5. **之後有人再寫進 3.12 才有的語法。** 開發機是 3.12，測試不會發現。Task 1 把 ruff 目標降到 `py311`，`ruff check` 會直接報 `invalid-syntax`；Task 4 的 CI 矩陣是第二道。

---

### Task 1：讓原始碼在 3.11 可以解析

**Files:**
- Create: `tests/unit/test_python_floor.py`
- Modify: `pyproject.toml:86`（`target-version`）
- Modify: `src/vcp/backup/verify.py:89`、`src/vcp/core/config.py:30`、`src/vcp/measure/ledger.py:29`、`src/vcp/train/env.py:221`、`src/vcp/submit/platforms/base.py:87`
- Modify: `src/vcp/provenance/render_mermaid.py:193`

**Interfaces:**
- Consumes: 無。
- Produces: 五個函式的名稱、參數與回傳型別都不變，只是泛型改用模組層的 `TypeVar`。`render_mermaid` 多一個模組私有函式 `_inline_code(value: str) -> str`。

- [ ] **Step 1: 寫失敗的測試**

```python
"""The code must parse on the oldest Python the package claims to support."""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

import vcp
from vcp.train import env

FLOOR = (3, 11)
SRC = Path(vcp.__file__).parent
PYPROJECT = Path(__file__).parents[2] / "pyproject.toml"


def test_every_source_file_parses_on_the_floor():
    broken = []
    for path in sorted(SRC.rglob("*.py")):
        try:
            ast.parse(path.read_text(encoding="utf-8"), feature_version=FLOOR)
        except SyntaxError as e:
            broken.append(f"{path.relative_to(SRC).as_posix()}:{e.lineno}")
    assert broken == []


def test_the_env_probe_parses_on_3_11():
    ast.parse(env.PROBE, feature_version=FLOOR)


def test_the_linter_targets_the_floor():
    config = tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))
    assert config["tool"]["ruff"]["target-version"] == "py311"
```

- [ ] **Step 2: 跑測試，確認失敗**

Run: `uv run pytest tests/unit/test_python_floor.py -q`
Expected: 2 failed, 1 passed。`test_every_source_file_parses_on_the_floor` 列出 `backup/verify.py:89`、`core/config.py:30`、`measure/ledger.py:29`、`submit/platforms/base.py:87`、`train/env.py:221`；`test_the_linter_targets_the_floor` 得到 `py312`。

- [ ] **Step 3: 把 `pyproject.toml:86` 改成 `target-version = "py311"`**

- [ ] **Step 4: 跑 ruff，確認它現在看得到全部 6 處**

Run: `uv run ruff check --output-format concise src tests examples`
Expected: 6 條 `invalid-syntax`，5 條是 `Cannot use type parameter lists on Python 3.11`，1 條是 `src/vcp/provenance/render_mermaid.py:193` 的 `Cannot reuse outer quote character in f-strings on Python 3.11`。`ast.parse(feature_version=…)` 抓不到最後這一條，所以它由 ruff 負責。

- [ ] **Step 5: 改寫五個泛型函式**

四個以 `BaseModel` 為界的函式，各自在模組層加 `_ModelT = TypeVar("_ModelT", bound=BaseModel)`，簽章改成：

```python
def _load_json_model(path: Path, model_cls: type[_ModelT]) -> _ModelT:           # backup/verify.py
def load_yaml_model(path: Path, model_cls: type[_ModelT]) -> _ModelT:            # core/config.py
def read_rows(path: Path, model_cls: type[_ModelT]) -> list[_ModelT]:            # measure/ledger.py
def _section(data: dict[str, Any], key: str, model: type[_ModelT]) -> _ModelT | None:  # train/env.py
```

`submit/platforms/base.py` 加 `_ErrorT = TypeVar("_ErrorT", bound=VcpError)`：

```python
def with_cli_warnings(e: _ErrorT, *groups: Iterable[str]) -> _ErrorT:
```

函式本體一個字都不動。

- [ ] **Step 6: 改寫 `render_mermaid.py:193` 的 f-string**

加模組私有函式 `_inline_code(value: str) -> str`，回傳把反引號換成單引號的字串；`_markdown` 裡的那一行改成在 f-string 內呼叫它。輸出的位元組不能變。

- [ ] **Step 7: 跑測試與 lint，確認通過**

Run: `uv run pytest tests/unit/test_python_floor.py tests/unit/provenance tests/unit/backup tests/unit/submit -q`
Expected: 全部 passed。

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!`。如果 `format --check` 只因為目標版本改了而列出檔案，對那些檔案跑 `uv run ruff format <檔案>`，另外開一個 commit `style: reformat for the py311 target`。

- [ ] **Step 8: Commit**

```bash
git add pyproject.toml tests/unit/test_python_floor.py src/vcp/backup/verify.py src/vcp/core/config.py src/vcp/measure/ledger.py src/vcp/train/env.py src/vcp/submit/platforms/base.py src/vcp/provenance/render_mermaid.py
git commit -m "refactor: drop 3.12-only syntax so the code parses on 3.11"
```

---

### Task 2：junction 判斷不依賴 `DirEntry.is_junction()`

**Files:**
- Create: `tests/unit/core/test_paths_junction.py`
- Modify: `src/vcp/core/paths.py`
- Modify: `src/vcp/code/scan.py:382`、`src/vcp/gc/scan.py:396`、`src/vcp/train/status.py:68`

**Interfaces:**
- Consumes: 無。
- Produces:
  - `vcp.core.paths.junction_by_reparse_tag(path: str | os.PathLike[str]) -> bool`：3.11 走的路，任何版本都能呼叫，所以在 3.12 的開發機上也測得到。
  - `vcp.core.paths.is_junction(entry: os.DirEntry[str]) -> bool`：三個走訪器唯一該用的入口。

行為（兩個函式都適用）：

| 情況 | 回傳 |
|---|---|
| Windows 上的 junction | `True` |
| 一般目錄、一般檔案、symlink | `False` |
| 非 Windows | `False` |
| 路徑已經不存在（`FileNotFoundError`） | `False` |
| 其他 `OSError`（例如 `PermissionError`） | `True`：判斷不了就當成連結，走訪器不會進去 |

- [ ] **Step 1: 寫失敗的測試**

junction 的建立方式照 `tests/unit/code/test_code_scan.py:227`（`_winapi.CreateJunction(str(target), str(link))`）。

```python
"""Junctions are recognised on every supported Python, not only where DirEntry has is_junction."""

from __future__ import annotations

import os
import sys

import pytest

from vcp.core import paths

windows_only = pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows thing")


def _junction(tmp_path):
    import _winapi

    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "jn"
    _winapi.CreateJunction(str(target), str(link))
    return link


@windows_only
def test_reparse_tag_route_sees_a_junction(tmp_path):
    assert paths.junction_by_reparse_tag(_junction(tmp_path)) is True


def test_reparse_tag_route_is_false_for_a_plain_directory_and_a_file(tmp_path):
    (tmp_path / "d").mkdir()
    (tmp_path / "f.txt").write_text("x", encoding="utf-8", newline="\n")
    assert paths.junction_by_reparse_tag(tmp_path / "d") is False
    assert paths.junction_by_reparse_tag(tmp_path / "f.txt") is False


def test_a_path_that_is_gone_is_not_a_junction(tmp_path):
    assert paths.junction_by_reparse_tag(tmp_path / "missing") is False


@windows_only
def test_an_unreadable_entry_counts_as_a_link(tmp_path, monkeypatch):
    (tmp_path / "d").mkdir()

    def _deny(path, *a, **k):
        raise PermissionError(13, "denied", str(path))

    monkeypatch.setattr(paths.os, "lstat", _deny)
    assert paths.junction_by_reparse_tag(tmp_path / "d") is True


@windows_only
def test_is_junction_agrees_with_the_reparse_tag_route(tmp_path):
    _junction(tmp_path)
    (tmp_path / "plain").mkdir()
    seen = {e.name: paths.is_junction(e) for e in os.scandir(tmp_path)}
    assert seen == {"target": False, "jn": True, "plain": False}
    for e in os.scandir(tmp_path):
        assert paths.is_junction(e) == paths.junction_by_reparse_tag(e.path)
```

- [ ] **Step 2: 跑測試，確認失敗**

Run: `uv run pytest tests/unit/core/test_paths_junction.py -q`
Expected: 全部 FAIL，`AttributeError: module 'vcp.core.paths' has no attribute 'junction_by_reparse_tag'`。

- [ ] **Step 3: 在 `src/vcp/core/paths.py` 實作兩個函式**

`junction_by_reparse_tag`：非 `win32` 直接 `False`；否則 `os.lstat(path)`，比對 `st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT`；例外依上面的表處理。

`is_junction`：`sys.version_info >= (3, 12)` 時回傳 `entry.is_junction()`；否則先看 `entry.is_dir(follow_symlinks=False)`（junction 會回報成目錄，一般檔案因此不必多一次系統呼叫），是目錄才呼叫 `junction_by_reparse_tag(entry.path)`。

- [ ] **Step 4: 三個走訪器改用 `paths.is_junction(entry)`**

`code/scan.py:382`、`gc/scan.py:396`、`train/status.py:68` 的 `entry.is_junction()` 換成 `is_junction(entry)`（從 `vcp.core.paths` import）。其他都不動。

- [ ] **Step 5: 跑測試，確認通過**

Run: `uv run pytest tests/unit/core/test_paths_junction.py tests/unit/code/test_code_scan.py tests/unit/test_gc_scan.py tests/unit/train/test_status.py -q`
Expected: 全部 passed。

- [ ] **Step 6: Commit**

```bash
git add src/vcp/core/paths.py src/vcp/code/scan.py src/vcp/gc/scan.py src/vcp/train/status.py tests/unit/core/test_paths_junction.py
git commit -m "fix(core): recognise junctions without DirEntry.is_junction"
```

---

### Task 3：放寬 `requires-python`，在 3.11、3.13、3.14 跑全套

**Files:**
- Modify: `pyproject.toml:6`、`pyproject.toml:19-29`（classifiers）
- Modify: `uv.lock`（由 `uv lock` 重產，不手改）
- Modify: `tests/unit/test_package.py`
- Create: `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md`

**Interfaces:**
- Consumes: Task 1、Task 2 的結果。
- Produces: 安裝 metadata 的 `Requires-Python` 是 `>=3.11`。

- [ ] **Step 1: 寫失敗的測試**（加在 `tests/unit/test_package.py`）

```python
def test_the_python_floor_is_3_11_and_there_is_no_cap():
    assert importlib.metadata.metadata("vcp")["Requires-Python"] == ">=3.11"
```

- [ ] **Step 2: 跑測試，確認失敗**

Run: `uv run pytest tests/unit/test_package.py -q -k floor`
Expected: FAIL，實際值是 `<3.13,>=3.12`。

- [ ] **Step 3: 改 `pyproject.toml`**

`requires-python = ">=3.11"`。classifiers 的 `Programming Language :: Python :: 3.12` 那一行換成四行：`3.11`、`3.12`、`3.13`、`3.14`。

- [ ] **Step 4: 重產 lock 並重裝**

Run: `uv lock`（會連網解析相依）
Run: `uv sync --reinstall-package vcp`
Run: `uv run pytest tests/unit/test_package.py -q`
Expected: 全部 passed。

- [ ] **Step 5: `uv lock` 解不出來時的處置**

如果失敗的原因是某個**開發或選用**相依（`pycocotools`、`pylibjpeg`、`pylibjpeg-libjpeg`、`pylibjpeg-openjpeg`、`psycopg[binary]`、`pydicom`）在某個 Python 版本沒有可用版本：只給那一個相依加環境標記（例如 `"pycocotools>=2.0.8; python_version < '3.14'"`），對應的測試在缺套件時本來就會 skip。核心相依（`pyproject.toml:30-39` 的八個）不能加標記，`requires-python` 不能加上限。做了哪個標記、為什麼，寫進 followups 檔。

- [ ] **Step 6: 在另外三個版本跑全套**

用隔離環境跑，才不會把開發用的 `.venv`（3.12）換掉。第一次會下載該版本的直譯器與 wheel。

Run: `uv run --isolated --python 3.11 pytest -q`
Run: `uv run --isolated --python 3.13 pytest -q`
Run: `uv run --isolated --python 3.14 pytest -q`
Expected: 每一個都跟 3.12 相同：3784 passed 加上本計畫新增的測試、97 skipped（缺選用套件的版本 skipped 會比較多）。

- [ ] **Step 7: 失敗的處置**

每一個失敗先判斷原因屬於哪一類，一類一個 commit，先寫或修測試再改程式：

| 原因 | 做法 |
|---|---|
| 程式用了該版本沒有的標準函式庫 API | 在擁有那段程式的模組補相容寫法，測試要在 3.12 也能跑到新路徑 |
| 測試替身只在 3.12 才成立（例如 `tests/unit/train/test_status.py:529-545` 的假 `DirEntry` 沒有路徑） | 改測試替身，不改產品程式 |
| 3.13 / 3.14 的行為改變或棄用警告變成錯誤 | 改成兩邊都成立的寫法 |

不能用 `skipif` 跳過失敗來讓數字好看。真的只能在某版本跳過的，理由寫進 followups 檔。

- [ ] **Step 8: 建 followups 檔，記下每個版本的結果**

`docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 開「W1 Python 版本」一節：每個版本的 passed / skipped 數字、Step 5 加的標記、Step 7 修了什麼、留下沒做的事。

- [ ] **Step 9: Commit**

```bash
git add pyproject.toml uv.lock tests/unit/test_package.py docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md
git commit -m "build: support Python 3.11 and newer"
```

---

### Task 4：CI 矩陣

**Files:**
- Create: `tests/unit/test_ci_matrix.py`
- Modify: `.github/workflows/ci.yml:31-50`（`test` job）

**Interfaces:**
- Consumes: Task 3 的 `requires-python`。
- Produces: 七個測試 job，名稱是 `Tests (<os>, py<版本>)`。

矩陣：`ubuntu-latest` × 3.11、3.12、3.13、3.14；`windows-latest` × 3.11、3.12、3.14。Windows 的 3.11 一定要有，因為 Task 2 的 reparse tag 路徑只有在 Windows + 3.11 才會真的被走到。`lint` job 不動。

- [ ] **Step 1: 寫失敗的測試**

```python
"""The CI matrix is a decision (spec 4.1); trimming it should fail a test, not pass silently."""

from __future__ import annotations

from pathlib import Path

import yaml

CI = Path(__file__).parents[2] / ".github" / "workflows" / "ci.yml"


def test_the_matrix_covers_the_floor_the_newest_and_windows_on_the_floor():
    job = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]["test"]
    pairs = {(row["os"], str(row["python"])) for row in job["strategy"]["matrix"]["include"]}
    assert pairs == {
        ("ubuntu-latest", "3.11"),
        ("ubuntu-latest", "3.12"),
        ("ubuntu-latest", "3.13"),
        ("ubuntu-latest", "3.14"),
        ("windows-latest", "3.11"),
        ("windows-latest", "3.12"),
        ("windows-latest", "3.14"),
    }
```

- [ ] **Step 2: 跑測試，確認失敗**

Run: `uv run pytest tests/unit/test_ci_matrix.py -q`
Expected: FAIL，`KeyError: 'include'`。

- [ ] **Step 3: 改 `ci.yml` 的 `test` job**

`strategy.matrix` 改成 `include:` 列出上面七組 `{os, python}`，版本寫成字串（`"3.11"`）。`name:` 改成 `Tests (${{ matrix.os }}, py${{ matrix.python }})`。`uv sync --frozen` 與兩個 `uv run` 步驟都加上 `--python ${{ matrix.python }}`。`fail-fast: false`、`timeout-minutes: 45`、uv 版本與快取設定不動。

- [ ] **Step 4: 跑測試，確認通過**

Run: `uv run pytest tests/unit/test_ci_matrix.py -q`
Expected: 1 passed。

- [ ] **Step 5: Commit**

```bash
git add .github/workflows/ci.yml tests/unit/test_ci_matrix.py
git commit -m "ci: test Python 3.11 to 3.14"
```

- [ ] **Step 6: 記下 12/7 push 之後要人做的事**

在 followups 檔的「W1」一節加一條：`main` 的 branch protection 把必要檢查綁在 job 名稱上，舊名稱 `Tests (ubuntu-latest)`、`Tests (windows-latest)` 會消失。push 之後要到 repo 設定把必要檢查換成七個新名稱，否則 PR 會一直等不存在的檢查。這是 repo 設定的變更，由使用者做或先取得同意。

---

### Task 5：文件

**Files:**
- Modify: `README.md:8`、`README.md:48`、`README.zh-TW.md:8`、`README.zh-TW.md:48`、`CONTRIBUTING.md:7`
- Modify: `docs/handover/HANDOVER.md:30`

**Interfaces:**
- Consumes: Task 3。
- Produces: 無。

- [ ] **Step 1: 改徽章與安裝前提**

徽章改成 `[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/downloads/)`（兩份 README）。

| 位置 | 新文字 |
|---|---|
| `README.md:48` | `You need Python 3.11 or newer and [uv](https://docs.astral.sh/uv/).` |
| `README.zh-TW.md:48` | `需要 Python 3.11 以上和 [uv](https://docs.astral.sh/uv/)。` |
| `CONTRIBUTING.md:7` | `Python 3.11 or newer and [uv](https://docs.astral.sh/uv/) are the only prerequisites. Development uses 3.12 (see .python-version).` |

`docs/handover/HANDOVER.md:30` 的「環境」那一條加一句：套件支援 3.11 以上，開發與 lock 的預設是 3.12，CI 測 3.11 到 3.14。

- [ ] **Step 2: 跑全套與 lint**

Run: `uv run pytest -q`
Expected: 全部 passed（有測試會核對 README 與版本的一致性）。

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!`

- [ ] **Step 3: Commit**

```bash
git add README.md README.zh-TW.md CONTRIBUTING.md docs/handover/HANDOVER.md
git commit -m "docs: say Python 3.11 or newer"
```
