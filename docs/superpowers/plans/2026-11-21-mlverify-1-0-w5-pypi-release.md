# W5：候選版的版本字串、發行檔檢查與 PyPI workflow 實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 讓 `1.0.0rc1` 這種版本字串合法，讓 `uv build` 做出的 wheel 與 sdist 可以上 PyPI，並在 CI 檢查它們；上傳的 workflow 先寫好，12/7 之後才會跑到。

**Architecture:** 版本文法集中在 `vcp.core.build`，其他地方（備份狀態的版本比較、測試）都向它要。發行檔的檢查寫成一支只用標準函式庫的 `scripts/check_dist.py`，CI 與發行 workflow 都呼叫它；名字一律從 `pyproject.toml` 讀，W6 改名後不必改它。PyPI 頁面的 README 在建置時由 `hatch-fancy-pypi-readme` 把相對路徑換成絕對網址，GitHub 上的 README 不動。

**Tech Stack:** Python 3.11+、hatchling、hatch-fancy-pypi-readme、uv 0.12.6、GitHub Actions、PyPI trusted publishing。

**Spec:** `docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md`（§4.5、§4.6、§7、§9 第 1 項、§10 第 9 與 13 項）

## Global Constraints

- 文法：`X.Y.Z`，後面可以接 `rcN`，再接既有的 `+g<40 位小寫 hex>` 與 `.dirty`。只收 `rc`，不收 `a`、`b`、`dev`、`post`。排序 `1.0.0rc1 < 1.0.0rc2 < 1.0.0`。（spec §4.5）
- `N` 是不帶前導零的正整數（`rc1`、`rc12`；不收 `rc0`、`rc01`）。PEP 440 會把 `rc01`、`RC1`、`-rc1`、`.rc1` 正規化成別的字串，裝好的 metadata 就會跟 `__version__` 對不上，所以這些一律拒絕。（本計畫的裁決）
- 發行名到 W6 之前仍是 `vcp`；上傳的 workflow 只在發行名是 `mlverify` 時才上傳，否則失敗。（spec §4.6、§5）
- 上傳走 trusted publishing（GitHub Actions OIDC），repo 裡不放 token，workflow 裡不出現 `secrets.`。（spec §4.6）
- 12/7 之前不 push、不開 PR、不上傳；PyPI 與 GitHub 上的一次性設定是使用者的對外動作，只寫進文件。（spec §7）
- CI 的新步驟：`uv build` 後把 wheel 裝進乾淨環境，跑 `--help` 與 `version`。（spec §4.6）
- `scripts/check_dist.py` 與兩個 workflow 不寫死 `vcp` 這個名字（發行名、指令名、套件目錄都從 `pyproject.toml` 讀）；唯一的例外是上傳守門的 `--name mlverify`。
- `.claude/skills/` 改了就整份複製到 `.agents/skills/`（`tests/unit/test_skills_plugin.py` 檢查逐位元相同）；`CLAUDE.md` 與 `AGENTS.md` 逐位元相同。
- 測試寫檔用 `newline="\n"` 或 `write_bytes`；commit 不用 `git add -A`、不加 co-author；commit 前 `uv run ruff check . && uv run ruff format --check .`。

## Review Focus

1. **sdist 塞進整個 repo。** `docs/` 有 139 MB，hatchling 的預設 sdist 會把它整包放進去，超過 PyPI 單檔 100 MB 的上限。sdist 只能有建置需要的檔（Task 2）。
2. **裝好的 wheel 在 checkout 之外跑 `version`。** 使用者從 PyPI 裝的 `version` 要印純版本號，不能帶 `+g`，也不能因為找不到 git 而失敗（Task 2 的 `smoke`，Task 3 的 CI）。
3. **會被 PEP 440 正規化的版本字串。** `1.0.0rc01`、`1.0.0RC1`、`1.0.0-rc1` 要被拒絕，否則 `__version__` 與安裝 metadata 不一致（Task 1，用 `packaging` 對照）。
4. **改名前或版本不符時推了 tag。** 發行名不是 `mlverify`、或 tag 不是 `v<__version__>`，workflow 要在上傳前停下（Task 2 的選項，Task 3 的 workflow）。
5. **`Typing :: Typed` 卻沒有 `py.typed`。** 分類宣告了型別，但套件裡沒有 PEP 561 的標記檔，型別檢查器不會用 vcp 的型別（Task 2）。

---

### Task 1：版本文法收 `rcN`

**Files:**
- Modify: `src/vcp/core/build.py`（`_BUILD`，新增 `RELEASE_VERSION` 與 `release_key`）
- Modify: `src/vcp/backup/status.py:32`、`:119-125`（`COMPLETE_SINCE`、`_release`）
- Modify: `tests/unit/core/test_build.py`、`tests/unit/test_package.py`、`tests/unit/backup/test_completeness.py`、`tests/unit/train/test_run_code.py`
- Modify（文件）：`CHANGELOG.md` 表頭「產物記的 `vcp_version` 是 build string」那一條、`.claude/skills/vcp-release-and-environments/SKILL.md:11`、`.claude/skills/vcp-orientation/map.md:38`，以及 `.agents/skills/` 的同名鏡射

**Interfaces:**
- Produces: `vcp.core.build.RELEASE_VERSION: re.Pattern[str]`（整個字串就是一個版本：`^\d+\.\d+\.\d+(?:rc[1-9]\d*)?$`）；`vcp.core.build.release_key(version: str) -> tuple[int, int, int, int, int]`（正式版 `(X, Y, Z, 1, 0)`，候選版 `(X, Y, Z, 0, N)`；不合 `RELEASE_VERSION` 就 `ValueError`）。`_BUILD` 的 `version` 群組改用同一段文法。

- [ ] **Step 1：寫失敗的測試**

`tests/unit/core/test_build.py`：
- 刪掉檔內的 `SEMVER`，`__version__` 的檢查改成 `RELEASE_VERSION.match(vcp.__version__)`。
- `test_build_string_round_trips` 的參數多三組：`"1.0.0rc1"` → `BuildInfo("1.0.0rc1", None, None)`；`f"1.0.0rc2+g{'a' * 40}"` → `BuildInfo("1.0.0rc2", "a" * 40, False)`；`f"1.0.0rc12+g{'b' * 40}.dirty"` → `BuildInfo("1.0.0rc12", "b" * 40, True)`。
- `test_parse_rejects_anything_that_is_not_a_build_string` 的參數多這些：`"1.0.0a1"`、`"1.0.0b1"`、`"1.0.0.dev1"`、`"1.0.0.post1"`、`"1.0.0rc"`、`"1.0.0rc0"`、`"1.0.0rc01"`、`"1.0.0-rc1"`、`"1.0.0.rc1"`、`"1.0.0RC1"`、`"1.0.0rc1.dirty"`、`f"1.0.0+g{'a' * 40}rc1"`。
- 新測試：

```python
def test_release_key_orders_candidates_before_their_release():
    versions = ["1.0.0", "1.0.0rc2", "0.18.0", "1.0.0rc1", "1.0.0rc10", "1.0.1rc1", "0.9.9"]
    assert sorted(versions, key=release_key) == [
        "0.9.9", "0.18.0", "1.0.0rc1", "1.0.0rc2", "1.0.0rc10", "1.0.0", "1.0.1rc1",
    ]


@pytest.mark.parametrize("bad", ["1.0.0rc0", "1.0.0a1", f"1.0.0+g{'a' * 40}", "", "1.0"])
def test_release_key_takes_a_version_not_a_build_string(bad):
    with pytest.raises(ValueError):
        release_key(bad)


@pytest.mark.parametrize("version", ["0.18.0", "1.0.0rc1", "1.0.0rc2", "1.0.0rc10", "1.0.0", "2.3.4rc7"])
def test_every_accepted_version_is_already_pep_440_canonical(version):
    """hatchling writes the normalized form into the installed metadata; a version PEP 440 would
    rewrite could never equal ``__version__`` there."""
    from packaging.version import Version

    assert str(Version(version)) == version


def test_release_key_agrees_with_pep_440_ordering():
    from packaging.version import Version

    versions = ["1.0.0", "1.0.0rc2", "0.18.0", "1.0.0rc1", "1.0.0rc10", "1.0.1rc1"]
    assert sorted(versions, key=release_key) == sorted(versions, key=Version)
```

`tests/unit/test_package.py`：刪掉 `SEMVER`，改用 `RELEASE_VERSION`；`test_changelog_leads_with_the_current_version` 抓標題的正規式改成能抓 `## [1.0.0rc1] - …`（建一個模組層級的 `CHANGELOG_HEAD`，由 `RELEASE_VERSION.pattern` 去掉 `^`、`$` 組成），並加一個只測這個正規式的測試：`CHANGELOG_HEAD.findall("## [1.0.0rc1] - 2026-12-20\n## [0.18.0] - 2026-11-09\n")` 等於 `["1.0.0rc1", "0.18.0"]`。`EXPECTED_CANDIDATE_VERSION` 不動。

`tests/unit/backup/test_completeness.py`：用這個檔現有的建 manifest 方式，manifest 的 `vcp_version` 是 `"1.0.0rc1"`（以及 `f"1.0.0rc1+g{'c' * 40}"`）且這台機器無法核對時，Completeness 是 `0`（不是 `NO_VERSION`）；`"0.9.0"` 仍是 `BEFORE_COMPLETE`。

`tests/unit/train/test_run_code.py`：照 `test_the_child_vcp_must_share_the_minor` 的做法，這一份 vcp 是 `1.0.0rc1`、訓練 venv 是 `1.0.0` 時 `check_child_vcp` 不丟例外；訓練 venv 是 `0.18.0` 時丟 `vcp_mismatch:`。

- [ ] **Step 2：跑測試，確認失敗**

Run：`uv run pytest tests/unit/core/test_build.py tests/unit/test_package.py tests/unit/backup/test_completeness.py tests/unit/train/test_run_code.py`
Expected：新加的 rc 參數與 `release_key` 的測試 FAIL（`ImportError` 或 `ValueError: not a vcp build string`）。

- [ ] **Step 3：實作**

`build.py`：定義 `RELEASE_VERSION`、`release_key`，`_BUILD` 的 `version` 群組用同一段文法（只寫一次，兩個正規式由它組出）。`backup/status.py`：`COMPLETE_SINCE = release_key("0.10.0")`，`_release` 回傳 `release_key(parse_build_string(build).version)`（型別跟著改）。`coderun._minor` 已經只看開頭的 `X.Y`，不改。

文件：`CHANGELOG.md` 表頭的 build string 那條寫明 `<version>` 是 `X.Y.Z` 或 `X.Y.ZrcN`（`N` 從 1 起、不帶前導零；不收 `a`、`b`、`dev`、`post`），排序 `1.0.0rc1 < 1.0.0rc2 < 1.0.0`，由 `vcp.core.build.release_key` 比較。兩個 skill 那一行的 `X.Y.Z[+g<commit>[.dirty]]` 改成 `X.Y.Z[rcN][+g<commit>[.dirty]]`（map.md 那句同義改寫），改完 `cp` 到 `.agents/skills/` 的同一路徑。

- [ ] **Step 4：跑測試，確認通過**

Run：`uv run pytest tests/unit/core tests/unit/backup tests/unit/train tests/unit/test_package.py tests/unit/test_skills_plugin.py`
Expected：全部 PASS。

- [ ] **Step 5：Commit**

```bash
git add src/vcp/core/build.py src/vcp/backup/status.py tests/unit/core/test_build.py tests/unit/test_package.py tests/unit/backup/test_completeness.py tests/unit/train/test_run_code.py CHANGELOG.md .claude/skills/vcp-release-and-environments/SKILL.md .claude/skills/vcp-orientation/map.md .agents/skills/vcp-release-and-environments/SKILL.md .agents/skills/vcp-orientation/map.md
git commit -m "feat(build): accept rcN release candidates in the build string"
```

### Task 2：發行檔的內容與 `scripts/check_dist.py`

**Files:**
- Modify: `pyproject.toml`
- Create: `src/vcp/py.typed`（空檔）
- Create: `scripts/check_dist.py`
- Create: `tests/unit/test_check_dist.py`
- Modify: `tests/unit/test_package.py`（`dynamic` 的檢查）

**Interfaces:**
- Consumes: Task 1 的 `RELEASE_VERSION`（只在測試裡對照；腳本本身不 import vcp）。
- Produces（Task 3 的 workflow 會這樣呼叫）：`python scripts/check_dist.py DIST [--name NAME] [--tag TAG] [--smoke PYTHON]...`；全部通過 exit 0 並印 `OK: …`，有問題 exit 1、每個問題一行 `FAIL: …`，參數錯 exit 2（argparse）。
- Produces（給測試）：`load_project(root: Path) -> Project`（frozen dataclass：`name`、`version`、`requires_python`、`package`（import 名，例如 `vcp`）、`package_dir`（例如 `src/vcp`）、`scripts: tuple[str, ...]`、`package_files: frozenset[str]`（`git ls-files <package_dir>` 去掉 `src/` 前綴））；`long_description_problems(text: str) -> list[str]`；`wheel_problems(wheel: Path, project: Project) -> list[str]`；`sdist_problems(sdist: Path, project: Project) -> list[str]`；`release_problems(project: Project, *, name: str | None, tag: str | None) -> list[str]`；`smoke_problems(wheel: Path, project: Project, python: str, *, run=subprocess.run) -> list[str]`；`main(argv: list[str] | None = None) -> int`。

規則（全部從 `pyproject.toml` 讀，不寫死名字）：
- `pyproject.toml`：`[project]` 拿掉 `readme`，`dynamic = ["version", "readme"]`；`[build-system] requires = ["hatchling>=1.27", "hatch-fancy-pypi-readme>=25.1"]`；`[tool.hatch.metadata.hooks.fancy-pypi-readme]` `content-type = "text/markdown"`、一個 fragment `README.md`、兩條 substitution（依序）：相對的 Markdown 連結 `](x)` → `](https://github.com/eric20041027/Vision-contest-pipeline/blob/main/x)`，相對的 `src="x"` → `src="https://raw.githubusercontent.com/eric20041027/Vision-contest-pipeline/main/x"`；`https://`、`http://`、`#…`、`mailto:` 開頭的不換。`[tool.hatch.build.targets.sdist] include = ["/src", "/README.md", "/LICENSE", "/CHANGELOG.md"]`。
- `long_description_problems`：還有相對的 `](…)` 或 `src="…"`（排除上面四種開頭）就逐一列出。
- `wheel_problems`：檔名以 `<正規化名>-<version>-` 開頭（正規化 = 小寫、`-` 換 `_`）；`METADATA` 的 `Name`、`Version`、`Requires-Python` 與 pyproject 相同，`Description-Content-Type` 以 `text/markdown` 開頭，內文非空且 `long_description_problems` 為空；`<package>/` 底下的檔案集合與 `package_files` 完全相同（缺的、多的都列）；其餘成員都在 `<正規化名>-<version>.dist-info/` 底下；`entry_points.txt` 的 `[console_scripts]` 名字與 `scripts` 相同。
- `sdist_problems`：檔名是 `<正規化名>-<version>.tar.gz`；去掉 `<正規化名>-<version>/` 前綴後，頂層只能是 `PKG-INFO`、`pyproject.toml`、`.gitignore`、`README.md`、`LICENSE`、`CHANGELOG.md`、`src`；一定要有 `PKG-INFO`、`pyproject.toml`、`README.md`、`LICENSE`、`<package_dir>/__init__.py`；檔案大小不超過 `SDIST_MAX_BYTES = 5 * 1024 * 1024`。
- `release_problems`：給了 `name` 而 `project.name` 不同 → `refusing to publish: the distribution is <name>, not <NAME>`；給了 `tag` 而不等於 `f"v{project.version}"` → 列出兩者。
- `smoke_problems`：在新的暫存目錄裡 `uv venv --python PYTHON <tmp>/venv`、`uv pip install --python <venv 的 python> <wheel>`，然後對每個指令名：`<指令> --help` exit 0；在 `cwd=<tmp>` 跑 `<指令> version --data-root <tmp>/data`，exit 0，且輸出（stdout 加 stderr）有一行以 `VERDICT cmd=version status=OK` 開頭、含 ` build=<version>` 且 `<version>` 後面是空白或行尾（不能接 `+`）。venv 的執行檔目錄：Windows 是 `Scripts/`、其他是 `bin/`。
- `main`：`DIST` 裡剛好一個 `*.whl`、一個 `*.tar.gz`，依序跑上面的檢查，彙總後回傳 exit code。

- [ ] **Step 1：寫失敗的測試**

`tests/unit/test_check_dist.py` 用 `importlib.util.spec_from_file_location` 載入腳本。合成的 wheel 用 `zipfile`、sdist 用 `tarfile` 在 `tmp_path` 裡建，`Project` 直接構造（`package_files` 給兩三個檔）。測試：
- `test_relative_links_and_images_are_reported`：`"[a](docs/a.md) <img src=\"docs/h.svg\">"` 回兩個問題；`"[a](https://x/y) [b](#top) [c](mailto:x@y) <img src=\"https://x/h.svg\">"` 回空。
- `test_a_matching_wheel_passes`、`test_a_wheel_missing_a_package_file_is_reported`、`test_a_wheel_with_an_extra_file_is_reported`、`test_wheel_metadata_must_match_the_project`（`Version` 不同、`Requires-Python` 不同各一）、`test_console_scripts_must_match_the_project`。
- `test_an_sdist_with_docs_is_rejected`（多一個 `docs/x.md`）、`test_an_sdist_over_the_size_cap_is_rejected`（`monkeypatch` 把 `SDIST_MAX_BYTES` 改小）、`test_a_minimal_sdist_passes`。
- `test_publishing_refuses_another_distribution_name`、`test_the_tag_must_be_v_plus_the_version`（`"v0.18.0"` 對 `0.18.0` 過、`"0.18.0"` 與 `"v0.18.1"` 不過）。
- `test_smoke_runs_help_and_version_outside_any_checkout`：假的 `run` 記下每個指令並回傳 `subprocess.CompletedProcess`；`version` 那次回 `"VERDICT cmd=version status=OK version=0.18.0 build=0.18.0\n"` → 沒有問題，且記下的指令包含 `--help` 與 `version --data-root`，`version` 的 `cwd` 不在 repo 裡。
- `test_smoke_rejects_a_checkout_build_string`：`build=0.18.0+g<40 hex>` → 一個問題。
- `test_the_real_project_is_read_from_pyproject`：`load_project(ROOT)` 的 `name` 等於 `importlib.metadata` 裡已安裝的那個發行名（用 `tomllib` 讀 `[project].name` 再對 `importlib.metadata.version(name) == vcp.__version__`），`scripts` 等於 `[project.scripts]` 的鍵，`package_files` 含 `f"{project.package}/__init__.py"` 與 `f"{project.package}/py.typed"`。
- `test_the_pypi_readme_has_no_relative_targets`：照 pyproject 裡 substitution 的順序對 `README.md` 做 `re.sub`，結果的 `long_description_problems` 為空，而且 `README.md` 裡原有的每個 `](#…)` 錨點都還在。

`tests/unit/test_package.py`：`dynamic` 的檢查改成 `set(...) == {"version", "readme"}` 且 `"readme" not in doc["project"]`。

- [ ] **Step 2：跑測試，確認失敗**

Run：`uv run pytest tests/unit/test_check_dist.py tests/unit/test_package.py`
Expected：FAIL（腳本不存在；`dynamic` 不符）。

- [ ] **Step 3：實作** `pyproject.toml`、`src/vcp/py.typed`、`scripts/check_dist.py`（只用標準函式庫；讀 `METADATA` 用 `email.parser`；不 import vcp）。

- [ ] **Step 4：跑測試與真的建置**

Run：`uv sync --reinstall-package vcp`，然後 `uv run pytest tests/unit/test_check_dist.py tests/unit/test_package.py tests/unit/test_skills_plugin.py`
Expected：PASS。

Run：`uv build` 之後 `uv run --no-project --python 3.12 scripts/check_dist.py dist --smoke 3.11 --smoke 3.14`，再 `uvx twine@7.0.0 check --strict dist/*`
Expected：`OK: …`、exit 0；twine 兩個檔都 `PASSED`。sdist 小於 5 MiB。

- [ ] **Step 5：Commit**

```bash
git add pyproject.toml src/vcp/py.typed scripts/check_dist.py tests/unit/test_check_dist.py tests/unit/test_package.py
git commit -m "build: ship a PyPI-ready wheel and sdist and check them with scripts/check_dist.py"
```

### Task 3：CI 的發行檔檢查與 PyPI 上傳 workflow

**Files:**
- Modify: `.github/workflows/ci.yml`（新 job `package`）
- Create: `.github/workflows/publish.yml`
- Create: `tests/unit/test_release_workflows.py`
- Modify（文件）：`CHANGELOG.md` 表頭的「發版步驟」、`.claude/skills/vcp-release-and-environments/SKILL.md` 的發版那一步，以及 `.agents/skills/` 的鏡射

**Interfaces:**
- Consumes: Task 2 的 `scripts/check_dist.py` 命令列。

內容：
- `ci.yml` 的 `package` job：名稱 `Package (${{ matrix.os }})`，`matrix.os` 是 `ubuntu-latest`、`windows-latest`，`fail-fast: false`，`timeout-minutes: 20`，`defaults.run.shell: bash`；步驟：`actions/checkout@v4`、`astral-sh/setup-uv@v6`（`version: "0.12.6"`、`enable-cache: true`）、`uv build`、`uv run --no-project --python 3.12 scripts/check_dist.py dist --smoke 3.11 --smoke 3.12 --smoke 3.13 --smoke 3.14`、`uvx twine@7.0.0 check --strict dist/*`。不動 `lint`、`test` 兩個 job。
- `publish.yml`：`name: Publish`；觸發只有 `push.tags: ["v*"]`；頂層 `permissions: contents: read`；`concurrency.group: publish-${{ github.ref }}`、`cancel-in-progress: false`。job `build`（ubuntu-latest）：checkout、setup-uv（同上）、`uv build`、`uv run --no-project --python 3.12 scripts/check_dist.py dist --name mlverify --tag "$GITHUB_REF_NAME" --smoke 3.11 --smoke 3.14`、`uvx twine@7.0.0 check --strict dist/*`、`actions/upload-artifact@v4`（`name: dist`、`path: dist/`、`if-no-files-found: error`）。job `publish`：`needs: build`、`environment: {name: pypi, url: https://pypi.org/p/mlverify}`、job 層 `permissions: id-token: write`（只有這一項）、`actions/download-artifact@v4`（`name: dist`、`path: dist/`）、`pypa/gh-action-pypi-publish@7245906fb61fa33a13554f9d5fb856fe61758086`（行尾註解 `# v1.14.3`），不帶任何 `with:`。
- 文件：發版步驟第 4 步加上「推 tag 會觸發 `Publish`：建置、檢查，然後在 GitHub 的 `pypi` environment 等人核准才上傳」；另加一條「PyPI 的一次性設定（第一次上傳前，使用者自己做）」：在 PyPI 建 pending publisher（project `mlverify`、owner、repo 用屆時的 repo 名、workflow `publish.yml`、environment `pypi`），在 GitHub 建 `pypi` environment 並設必要的核准者。skill 那一步同義改寫，`cp` 到 `.agents/skills/`。

- [ ] **Step 1：寫失敗的測試**

`tests/unit/test_release_workflows.py`（用 `yaml.safe_load`；注意 PyYAML 把 `on:` 讀成鍵 `True`）：
- `test_publish_runs_only_for_version_tags`：觸發只有 `push`，`push` 只有 `tags == ["v*"]`。
- `test_publish_grants_the_oidc_token_only_to_the_upload_job`：頂層 permissions 是 `{"contents": "read"}`；`publish` job 是 `{"id-token": "write"}`；其他 job（含 `ci.yml` 的每個 job）沒有 `id-token`。
- `test_publish_waits_for_the_pypi_environment`：`publish.needs == "build"`，`environment.name == "pypi"`。
- `test_the_upload_action_is_pinned_to_a_commit`：`publish` 的 `uses` 符合 `^pypa/gh-action-pypi-publish@[0-9a-f]{40}$`，且沒有 `with`。
- `test_no_workflow_reads_a_secret`：兩個 workflow 的原文都不含 `secrets.`。
- `test_publish_refuses_before_the_rename_and_on_a_wrong_tag`：`build` job 有一步跑 `scripts/check_dist.py`，含 `--name mlverify` 與 `--tag "$GITHUB_REF_NAME"`。
- `test_ci_installs_the_wheel_on_every_supported_python`：`ci.yml` 的 `package` job 的 `matrix.os` 是 `{"ubuntu-latest", "windows-latest"}`，有一步含 `uv build`，有一步跑 `scripts/check_dist.py dist` 且 `--smoke` 剛好是 `3.11`、`3.12`、`3.13`、`3.14`，有一步含 `twine@7.0.0 check --strict`。
- `tests/unit/test_ci_matrix.py` 的既有測試不改，仍要通過。

- [ ] **Step 2：跑測試，確認失敗**

Run：`uv run pytest tests/unit/test_release_workflows.py tests/unit/test_ci_matrix.py`
Expected：`publish.yml` 不存在、`package` job 不存在而 FAIL。

- [ ] **Step 3：實作** 兩個 workflow 與文件。

- [ ] **Step 4：跑測試**

Run：`uv run pytest tests/unit/test_release_workflows.py tests/unit/test_ci_matrix.py tests/unit/test_skills_plugin.py`
Expected：PASS。再照 `ci.yml` 的 `package` job 在本機跑一次它的三個 `run`（Windows），三個都 exit 0。

- [ ] **Step 5：Commit**

```bash
git add .github/workflows/ci.yml .github/workflows/publish.yml tests/unit/test_release_workflows.py CHANGELOG.md .claude/skills/vcp-release-and-environments/SKILL.md .agents/skills/vcp-release-and-environments/SKILL.md
git commit -m "ci: check the built wheel on every Python and add the trusted-publishing workflow"
```
