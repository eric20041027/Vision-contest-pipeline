# W2 凍結前的契約項 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 1.0 凍結 `reason=` 字彙、exit code 類別與紀錄形狀之前，把還違反這些契約的 28 個小項修掉，並擋住四條「只留紀錄、不拒絕」的捷徑。

**Architecture:** 每一項都是在既有模組裡加一個檢查、補一個前綴，或改一個例外類別，不新增子系統。擋捷徑的規則放在主張與判決已經在的地方（`measure/prereg.py`、`measure/judge.py`、`submit/gate.py`），判斷依據只用已經寫下的紀錄：讀數台帳、判決台帳、各 run 的 `history.jsonl`。不改任何已寫下的紀錄，不做遷移。

**Tech Stack:** Python ≥3.11、pydantic v2、typer、pytest。

**Spec:** `docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md` §4.9、附錄 A；使用者 2026-11-24 的裁決在 `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 的「W2 契約項」一節。

## Global Constraints

- 2026-12-07 之前不 push、不開 PR。本地分支 `fix/pre-1.0-contract`，疊在 `build/pypi-release`（2d66b3f）上。
- 程式裡的名字還是 `vcp`。改名是 W6 的事。
- 不動 `__version__`，不動 `CHANGELOG.md`（`tests/unit/test_package.py` 會擋住最新條目與版本不一致）。每項變更記在 followups 的 W2 一節，W9 寫 1.0.0 條目時用。
- 既有的 `reason=` 字意思不變。新的拒絕用新的字，全部只有這五個，逐字：`subsets:`、`already_judged:`、`failed_candidate:`，以及判決 `reasons` 裡的 `prediction_replaced`、`measured_as_another_run`。其餘一律沿用既有的字：`not_found:`、`mismatch:`、`invalid:`、`evidence_conflict:`、`already_measured`、`drift:`、`code_unavailable:`、`platform_response:`、`bad ledger row`。
- exit code 只有一個類別搬家：`SealedSubsetError` 從 ABORT 變成 FAIL。其他例外類別的 status 不動。
- VERDICT 的 `reason=` 是 `<例外類別名>: <訊息>`，所以換例外類別也會改到 `reason=` 的文字。只在任務寫明時才換類別。
- 0.17 與 0.18 寫出的台帳、產物、run 卡都要照舊讀得動。`tests/unit/test_compat_v0180.py` 全程要綠。
- 取時只用 `vcp.core.time`。每個 CLI 命令照舊以 VERDICT 收尾。
- 測試寫檔用 `write_bytes` 或 `newline="\n"`。
- 行號是 2026-11-24 在 06e0e07 上查的，可能差幾行，以函式名為準。動手前先 grep 訊息字面值，確認沒有別處在比對舊文字。
- commit：`type(scope): 說明`，不加 co-author trailer，不用 `git add -A`。commit 前跑 `uv run ruff check . && uv run ruff format --check .`。
- 實作者在前景跑自己改到的每個套件的整個測試目錄（任務裡列了）。`pyproject.toml` 的 `addopts` 已經有 `-q`，指令不要再加 `-q`。全套四個 Python 版本由控制者跑。
- `CLAUDE.md` 與 `AGENTS.md` 逐位元相同；`.claude/skills/` 與 `.agents/skills/` 互為鏡射。改一邊就複製到另一邊。

## 這份計畫定下的裁決

使用者核准的是方向，下面是寫計畫時才定的細節。每條都附上判斷錯了的代價，等使用者覆核。

1. **「換預測檔」用 `history.jsonl` 的時間判斷，不用「讀數出現兩種 sha」。** 原本核准的寫法會誤判一種正當情況：基準在主張寫下之前就換過檔，但等到主張之後才重新量。誤判的代價很高，因為那份預測之後就再也不能被主張。新規則是：主張生效之後，某個 run 在主張子集上的預測檔被換掉，而且換之前那個 run 在這一格已經有讀數，才判 INVALID。代價：基準從沒量過、看到候選的分數後才換檔，這種情況擋不到，記進開放待辦。
2. **「換 run id 重新 ingest」在預登記與判決兩處都檢查。** 只在預登記時檢查會被繞過：先用新的 run id 寫主張（那時 run 還不存在），再把量過的檔 ingest 進去。所以判決時再查一次，判 INVALID `measured_as_another_run`。代價：候選與基準的預測逐位元相同、而且基準在主張之前量過時，會判 INVALID 而不是 FAIL。兩者都不是 PASS。
3. **「換種子重判」以第一筆為準。** 同一個主張、同一批讀數，之後的判決要用跟第一筆相同的 `--resamples` 與 `--seed`。用「第一筆」而不是「任何一筆」，是因為 0.18 的台帳可能已經有兩種 seed，那樣的台帳要仍然能再判。
4. **判決命令開始嚴格讀判決台帳。** 以前 `eval judge` 只往台帳加列，不讀它。現在台帳裡有一列讀不動就 FAIL `bad ledger row`，跟其他台帳一致。`submit stage` 本來就是這樣讀的。代價：台帳裡若有現在的 schema 讀不動的舊列，`eval judge` 會從能跑變成 FAIL。
5. **失敗的候選在 `final` 也不排名。** 只在 `stage` 擋會被繞過：先用 baseline 身分 stage，再去判。所以 `final` 也把這種 baseline 標成 `why=failed_candidate`。代價：以前排得進決選的這種 baseline，現在會列在未排名的那一邊。
6. **`adopt` 只檢查 `--from` 帶進來的台帳。** 本 checkout 自己的 configs 台帳路徑就在這個 dataset 底下，不用檢查。代價：有人手動把別的比賽的列放進這份 configs 台帳時，仍然會被收進去。
7. **A.1 第 18 項（`backed=` 把本機上傳也算進去）不在這次做。** 複核後的修法是新增 `local_only=` 欄位，純新增，1.0 之後隨時能加。這次只在文件寫明 `backed=` 現在的意思。代價：1.0 的 `backed=` 仍然把只在本機的副本算成已備份。
8. **A.1 第 6 項的前半（匯出目錄的 `kept` 被改只得到 WARN）不修。** `kept` 刻意不算進快照的身分，有測試鎖住這個設計。改它要動 `snapshot.json` 的位元組與授權的比對。這次寫成已知的限制。代價：有人改掉匯出目錄的 `kept` 時，`code verify --dir` 仍然只會 WARN。
9. **A.3 第 19 項那 8 則待歸類的筆記全部留到 1.0 之後**，其中一則就是 A.1 第 14 項，已經在本計畫裡。其餘 7 則都只是新增或訊息措辭，之後再做不會動到契約。

## Review Focus

1. **舊台帳裡同一批讀數已經有兩種 seed 的判決。** 新規則要跟著第一筆走，仍然能再判，不能變成永遠 FAIL。Task 10 測。
2. **預測檔在「還沒看過答案」時被換。** 候選在第一次量測之前被換、基準在主張之前被換，這兩種都不能判 INVALID。Task 10 測。
3. **主張先寫、候選 run 之後才 ingest。** 預登記當下 run 不存在，那時查不到 sha，要靠判決時那一道擋住。Task 10 測。
4. **同一個 run 有的主張 PASS、有的 FAIL。** 仍然可以當 baseline。另外，先以 baseline 身分 stage、之後才被判 FAIL 的 run，`final` 不能排它。Task 11 測。
5. **台帳是空檔或不存在。** 換行檢查不能把這兩種當成壞台帳。ref 中間有空白（`"a b"`）也仍然要收，只拒絕前後的空白。Task 9 測。

---

### Task 1: 補上漏掉的前綴，把兩種讀檔失敗歸到 FAIL

附錄 A.1 的第 12、13、14、15 項。

**Files:**
- Modify: `src/vcp/data/access/access.py`（約 189）、`src/vcp/data/dataset.py`（約 112、137）、`src/vcp/data/importers/jsonl.py`（約 39）、`src/vcp/data/importers/common.py`（約 107）、`src/vcp/data/importers/yolo.py`（約 24）、`src/vcp/cli_eval.py`（約 65）、`src/vcp/gates/inputs.py`（約 228）、含有 `id_map file not found` 的那個檔（grep 找）
- Modify: `src/vcp/data/source_audit.py`（`load_source_audit`，約 222 與 245）
- Modify: `src/vcp/data/labels.py`（`_keys`）
- Modify: `src/vcp/core/config.py`（`load_yaml_model`）
- Test: `tests/unit/data/test_dataset.py`、`tests/unit/data/importers/test_jsonl.py`、`tests/unit/data/test_access.py`、`tests/unit/data/test_source_audit.py`、`tests/unit/data/test_labels.py`、`tests/unit/core/test_config.py`

- [ ] **Step 1: 寫會失敗的測試**

  - `test_dataset.py:148` 與 `test_jsonl.py:93` 現有的 `match=` 改成 `match="^not_found: samples file not found"`。
  - `test_access.py` 新增 `test_a_missing_samples_file_is_not_found`：照旁邊的 access 測試建好資料集，刪掉 `samples.jsonl` 再開存取器。
    ```python
    with pytest.raises(ValidationFailed, match="^not_found: samples file not found"):
        _open(roots)
    ```
  - `test_source_audit.py` 新增 `test_a_mangled_audit_or_index_is_a_mismatch`，照 `test_load_source_audit_isolates_each_check`（約 193，用 `_forge`）：先把 `audit.json` 偽造成 `{}`，再把 `index.jsonl` 偽造成 `not json`，manifest 跟著對上。
    ```python
    with pytest.raises(IntegrityError, match="^mismatch: bad source audit"):
        load_source_audit(paths, card, data_root=roots.data)
    ...
    with pytest.raises(IntegrityError, match="^mismatch: bad index row"):
        load_source_audit(paths, card, data_root=roots.data)
    ```
  - `test_labels.py` 新增 `test_blank_meta_values_are_skipped_not_duplicates`，照 `test_a_padded_meta_value_still_finds_its_sample`（約 122）：兩個樣本的 `meta.case` 都是 `"  "`。
    ```python
    assert sample_ids_by_key(<跟範本測試相同的引數>, "meta.case") == {}
    ```
  - `test_config.py` 新增 `test_yaml_that_is_not_utf8_is_a_located_failure`，照 `test_yaml_malformed_reports_path`（約 41）：
    ```python
    path = tmp_path / "bad.yaml"
    path.write_bytes(b"name: \xff\xfe\n")
    with pytest.raises(ValidationFailed, match="invalid YAML") as seen:
        load_yaml_model(path, <範本測試用的 model>)
    assert str(path) in str(seen.value)
    ```

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/data tests/unit/core/test_config.py`
  Expected: 上面新增與修改的測試 FAIL，其餘通過。

- [ ] **Step 3: 實作**

  - 每一句 `samples file not found`、`dataset card not found`、`categories file not found`、`names file not found`、`id_map file not found` 前面加 `not_found: `。例外類別不動（`ValidationFailed`）。
  - `source_audit.py` 的兩處改成 `IntegrityError("mismatch: bad source audit ...")` 與 `IntegrityError("mismatch: bad index row ...")`，帶 `fields={"audit": artifact_id}`，跟同檔其他分支一樣。
  - `labels._keys`：值是 `None` 或去掉空白後是空字串時回傳 `[]`。
  - `load_yaml_model`：`except (yaml.YAMLError, UnicodeDecodeError)`，轉成既有的 `ValidationFailed("invalid YAML: ...")`，帶同樣的 `location`。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/data tests/unit/core tests/unit/gates tests/unit/test_cli_eval.py`
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/data src/vcp/core/config.py src/vcp/cli_eval.py src/vcp/gates/inputs.py tests/unit/data tests/unit/core/test_config.py
  git commit -m "fix(data): give missing-file and mangled-audit failures their reason words"
  ```
  若 `id_map file not found` 在別的套件，把那個檔也加進 `git add`，並跑它的測試目錄。

---

### Task 2: 封存子集的拒絕改成 FAIL

使用者的裁決第 5 項。

**Files:**
- Modify: `src/vcp/core/errors.py`（`SealedSubsetError`）
- Modify: `tests/unit/core/test_errors.py`（約 17）、`tests/unit/test_cli.py`（約 486）、`tests/unit/test_cli_eval.py`（約 518、1186）
- Modify: `docs/reference/cli.md`、`docs/guides/VCP_VISUAL_GUIDE.md`（約 118），以及 `.claude/skills/` 裡提到這個拒絕是 ABORT 的地方（改完複製到 `.agents/skills/`）

- [ ] **Step 1: 改測試**

  - `test_errors.py`：把 `SealedSubsetError` 從斷言 ABORT 的迴圈拿掉，另外加：
    ```python
    assert SealedSubsetError("x").status == "FAIL"
    ```
  - 三個 CLI 測試的 `r.exit_code == 2` 改成 `r.exit_code == 1`，並加 `"status=FAIL" in _last_verdict(r.output)`。`"SealedSubsetError" in _last_verdict(r.output)` 保留。

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/core/test_errors.py tests/unit/test_cli.py tests/unit/test_cli_eval.py`
  Expected: 上面四處 FAIL。

- [ ] **Step 3: 實作**

  `SealedSubsetError` 加 `status = "FAIL"`，docstring 補一句「規則拒絕，使用者可以處理」。`RegistryError`、`PlanMismatchError`、`InvariantError`、`GuardrailError` 不動。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/core tests/unit/data tests/unit/measure tests/unit/train tests/unit/test_cli.py tests/unit/test_cli_eval.py tests/unit/test_e2e_access.py`
  Expected: 全部通過。

- [ ] **Step 5: 改文件並 commit**

  文件裡把「沒寫理由就開封存子集」從 ABORT 那一類移到 FAIL。
  ```bash
  git add src/vcp/core/errors.py tests/unit/core/test_errors.py tests/unit/test_cli.py tests/unit/test_cli_eval.py docs/reference/cli.md docs/guides/VCP_VISUAL_GUIDE.md .claude/skills .agents/skills
  git commit -m "fix(core): a sealed subset opened without a reason is a FAIL, not an ABORT"
  ```

---

### Task 3: 程式碼快照寫不成、驗不動、撞鍵與長路徑前綴

附錄 A.1 的第 1、5、6（後半）、7、10 項。

**Files:**
- Modify: `src/vcp/code/snapshot.py`（`write_snapshot` 約 360、`check_snapshot` 約 389）
- Modify: `src/vcp/code/bundle.py`（`verify_dir` 約 216）
- Modify: `src/vcp/code/process.py`（`_TRACKED` 約 87、寫入處約 218、`_tracked_roots` 約 314）
- Modify: `src/vcp/core/paths.py`（`path_key` 約 116）、`src/vcp/code/trace.py`（`_plain` 約 137）
- Test: `tests/unit/code/test_code_snapshot.py`、`tests/unit/code/test_code_bundle.py`、`tests/unit/code/test_code_process.py`、`tests/unit/core/test_paths.py`、`tests/unit/train/test_run_code.py`

**Interfaces:**
- Produces：`vcp.core.paths.plain_path(path: str) -> str`，把 Windows 的 `\\?\C:\x` 變成 `C:\x`、`\\?\UNC\host\share` 變成 `\\host\share`，其他平台原樣回傳。模組層級的 `_WINDOWS = os.name == "nt"` 讓測試能 patch。

- [ ] **Step 1: 寫會失敗的測試**

  - `test_code_snapshot.py`，照 `test_any_other_os_error_is_unwritable`（約 544）加兩個：
    ```python
    # test_a_lock_that_cannot_be_taken_is_unwritable：monkeypatch snapshot.file_lock 丟 PermissionError
    assert (outcome.state, outcome.reason) == (None, "unwritable")
    # test_a_writer_refusal_is_unwritable：monkeypatch ArtifactWriter.create 丟 ValidationFailed("exists: x")
    assert (outcome.state, outcome.reason) == (None, "unwritable")
    ```
  - `test_run_code.py`，在 `test_a_snapshot_that_cannot_be_written_degrades_without_authorization`（約 241）旁邊加一例：沒有授權、`file_lock` 丟 `PermissionError` 時，`train_run` 跑完，`res.code_snapshot == "none"`（欄位名照旁邊的測試）。
  - `test_code_snapshot.py`，照 `test_check_snapshot_compares_snapshot_json_with_the_index`（約 723）加 `test_check_snapshot_compares_the_manifest_identity`：用 `_manifest_edit` 把 manifest 的 `spec.params.identity_sha256` 改成 `"0" * 64`。
    ```python
    assert store.verify(<同範本>).failed is False
    assert check.ok is False and check.mismatch == ["manifest.json"]
    ```
  - `test_code_bundle.py`，照 `test_a_subdirectory_that_cannot_be_read_stops_the_walk`（約 450）加 `test_a_file_that_cannot_be_read_is_code_unavailable`：monkeypatch `bundle.sha256_file` 丟 `PermissionError`。
    ```python
    with pytest.raises(VcpError, match="^code_unavailable: ") as seen:
        verify_dir(directory)
    assert seen.value.status == "ABORT" and seen.value.fields["cause"] == "unreadable"
    ```
  - `test_code_process.py`，照 `test_the_roots_are_planned_like_train_run`（約 54）加 `test_two_roots_with_the_same_bytes_are_both_tracked`：兩個 extra root 放逐位元相同的檔，`snapshot_inputs` 之後各 import 一個模組，`process.check_imports(spec, roots.data)` 不能丟例外。約 45 行讀 `_TRACKED` 鍵形狀的地方跟著改。
  - `test_paths.py`，照 `test_path_key_is_one_string_for_the_spellings_of_one_path`（約 161）加 `test_path_key_drops_the_extended_length_prefix`：patch `paths._WINDOWS` 為 `True`、`Path.resolve` 回傳 `\\?\C:\x`。
    ```python
    assert path_key(p) == os.path.normcase("C:\\x")
    assert plain_path("\\\\?\\UNC\\host\\share") == "\\\\host\\share"
    ```

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/code tests/unit/core/test_paths.py tests/unit/train/test_run_code.py`
  Expected: 新增的測試 FAIL。

- [ ] **Step 3: 實作**

  - `write_snapshot`：把整個函式本體（含取鎖）包起來。不是磁碟滿的 `OSError`（用既有的 `is_disk_full` 判斷），以及訊息以 `exists:` 或 `not_found:` 開頭的 `ValidationFailed`，都回傳 `_outcome(scan, None, "unwritable")`。`IntegrityError`、磁碟滿、`locked` 照舊往外丟。
  - `check_snapshot`：讀完 index 後，`manifest.spec.params.get("identity_sha256") != identity_sha256(index)` 時把 `store.MANIFEST` 加進 `mismatch`。不加新的例外。
  - `verify_dir`：逐項檢查外面包 `except OSError`，丟 `VcpError(f"code_unavailable: {path} could not be read", fields={"cause": "unreadable"})`，寫法跟同檔的 `_walk_refusal` 一樣。
  - `_TRACKED` 的鍵改成 `(path_key(data_root), snapshot_id, label)`。查的時候 label 取 `ref.name.removeprefix(CODE_INPUT_PREFIX)`。`code_outside:` 這個字與例外類別不動。
  - `core/paths.py` 加 `plain_path`，`path_key` 改成 `normcase(plain_path(str(resolved)))`。`trace._plain` 改成呼叫 `plain_path`，名字保留。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/code tests/unit/core tests/unit/artifact tests/unit/train tests/unit/provenance`
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/code src/vcp/core/paths.py tests/unit/code tests/unit/core/test_paths.py tests/unit/train/test_run_code.py
  git commit -m "fix(code): degrade an unwritable snapshot, check the manifest identity, key roots by label"
  ```

---

### Task 4: 訓練環境紀錄的順序、提示與「不知道」

附錄 A.1 的第 3、4、8、11 項。

**Files:**
- Modify: `src/vcp/code/roots.py`（`_DISTRIBUTIONS_SRC` 裡的 `installed_distributions`，約 68）
- Modify: `src/vcp/code/process.py`（`_UNAVAILABLE["partial"]`，約 80）、`src/vcp/train/coderun.py`（`warnings` 約 383、`untracked_total` 約 373）、`src/vcp/train/run.py`（呼叫 `warnings` 處，約 1028）
- Modify: `src/vcp/train/env.py`（`PROBE`，約 40）
- Test: `tests/unit/train/test_env.py`、`tests/unit/train/test_run_code.py`、`tests/unit/code/test_code_process.py`、`tests/unit/test_cli_train.py`

**Interfaces:**
- `coderun.warnings(...)` 多一個關鍵字參數 `reasons: dict[str, str]`（root 的 label → 快照寫不成的原因）。既有的那一行警告逐位元不變，後面多一行 `code_snapshot_reason=<label>:<reason>[,<label>:<reason>…]`，label 依字母排序；`reasons` 是空的就不加。其中有 `partial` 時，再多一行，內容就是 `_UNAVAILABLE["partial"]` 的提示。
- `coderun.untracked_total(results) -> int | None`：任何一個 git root 帶著 `reason`（沒掃成）就回傳 `None`。

- [ ] **Step 1: 寫會失敗的測試**

  - `test_env.py`，照 `test_a_fake_dist_info_is_recorded_cleaned`（約 411）與它的 `_fake_dist`，加 `test_distribution_rows_are_sorted_by_normalised_name`：在兩個 `sys.path` 目錄各放 `zeta`、`Alpha_x` 的假 dist-info。
    ```python
    names = [r["name"] for r in local_distributions()]
    assert names == sorted(names, key=lambda n: re.sub(r"[-_.]+", "-", n).lower())
    ```
    兩個目錄順序反過來再跑一次，結果相同。
  - `test_env.py`，照 `test_the_probe_does_not_depend_on_the_working_directory`（約 514），加 `test_the_probe_does_not_import_torch_from_the_working_directory`：tmp 目錄放 `torch.py`（內容 `__version__ = "FAKE"`），`monkeypatch.chdir` 進去。
    ```python
    assert probe(None).data["torch"] != "FAKE"
    ```
  - `test_code_process.py` 加 `test_the_partial_hint_names_a_command_that_exists`：
    ```python
    assert "--older-than 0 --apply" in process._UNAVAILABLE["partial"]
    ```
  - `test_run_code.py`，在約 241 的測試旁邊加一例：快照的原因是 `partial` 時，
    ```python
    assert "code_snapshot_reason=cwd:partial" in res.warnings
    assert any("--older-than 0 --apply" in w for w in res.warnings)
    ```
  - `test_cli_train.py`，`test_train_run_cli_code_fields`（約 356）裡 `MAX_FILES=0` 那一例，約 376 的 `"untracked_code=0" in v` 改成 `"untracked_code=" not in v`。

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/train tests/unit/code/test_code_process.py tests/unit/test_cli_train.py`
  Expected: 新增與修改的測試 FAIL。

- [ ] **Step 3: 實作**

  - `installed_distributions`：`return rows` 之前 `rows.sort(key=lambda r: re.sub(r"[-_.]+", "-", r["name"]).lower())`。這段原始碼在訓練 venv 裡只用標準函式庫執行，不能 import `vcp`。
  - `_UNAVAILABLE["partial"]` 的提示改成指向 `vcp artifact clean --older-than 0 --apply`，並說明要等沒有其他工作在寫。
  - `warnings` 與 `untracked_total` 照 Interfaces 改；`run.py` 把每個 root 的 `reason` 傳進去。`untracked_notice` 仍然只加總掃成功的 root。
  - `PROBE`：import 完標準函式庫之後、`import torch` 之前加一行 `sys.path[:] = [p for p in sys.path if p]`。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/train tests/unit/code tests/unit/test_cli_train.py tests/unit/test_compat_v0180.py`
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/code/roots.py src/vcp/code/process.py src/vcp/train tests/unit/train tests/unit/code/test_code_process.py tests/unit/test_cli_train.py
  git commit -m "fix(train): sort recorded distributions, say why a snapshot is missing, omit an unknown untracked count"
  ```

---

### Task 5: 程式碼等級與證據的現行列

附錄 A.1 的第 9、19 項。

**Files:**
- Modify: `src/vcp/code/grade.py`（`_attempt_grade` 約 179、`_attempt` 約 196）
- Modify: `src/vcp/train/status.py`（`drift`，約 256）
- Modify: `src/vcp/data/evidence_ref.py`（`current`，約 82）
- Test: `tests/unit/code/test_code_grade.py`、`tests/unit/data/test_evidence_ref.py`

**Interfaces:**
- `evidence_ref.current(refs: list[EvidenceRef]) -> list[EvidenceRef]`：每個名字留 `attached_at` 最晚的那一列。時間相同或解析不了時，留清單裡位置較後的。輸出的名字順序是各名字第一次出現的順序。寫入的清單順序不變。

- [ ] **Step 1: 寫會失敗的測試**

  - `test_evidence_ref.py`，照 `test_new_bytes_under_a_name_become_its_current_row`（約 48）加 `test_the_current_row_is_the_latest_attached_not_the_last_listed`：同名兩列，清單位置在後的那列 `attached_at` 較早。
    ```python
    assert current([newer, older]) == [newer]
    assert current([older, newer]) == [newer]
    ```
  - `test_code_grade.py`，約 497 那個「`ref_intact` 丟 `OSError`、git 乾淨」的斷言，從 `declared` 改成 `commit`。
  - `test_code_grade.py`，照 `test_status_verify_hashes_each_pinned_artifact_once`（約 609）加 `test_verify_reports_a_broken_superseded_snapshot_as_drift`：把快照的 ref supersede 掉，再弄壞舊的那個產物。
    ```python
    st = status(roots.data, run_id, verify=True)
    assert any(d.startswith("evidence:") for d in st.drift)
    ```

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/code/test_code_grade.py tests/unit/data/test_evidence_ref.py`
  Expected: 三處 FAIL。

- [ ] **Step 3: 實作**

  - `current`：照 Interfaces，時間用既有的 `parse_stamp` 比。
  - `_attempt_grade`：`try/except _UNREADABLE` 只包住讀快照與 trace 的分支，失敗後繼續走到 `_commit(...)`。
  - `status(..., verify=True)`：除了現行列，也把不是現行、而且不完整的 `code_snapshot` ref 以 `evidence:<name>` 加進 `drift`。這樣 `code=` 下降時 `drift=` 不會是 0。

- [ ] **Step 4: 跑測試，確認通過**

  `current` 的呼叫者很多（`data/evidence.py`、`code/grade.py`、`code/trace.py`、`train/coderun.py`、`train/records.py`、`backup/evidence.py`）。
  Run: `uv run pytest tests/unit/code tests/unit/data tests/unit/train tests/unit/backup tests/unit/measure tests/unit/test_compat_v0180.py`
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/code/grade.py src/vcp/train/status.py src/vcp/data/evidence_ref.py tests/unit/code/test_code_grade.py tests/unit/data/test_evidence_ref.py
  git commit -m "fix(evidence): pick the current row by attached_at and keep the commit grade when a snapshot is unreadable"
  ```

---

### Task 6: 授權下，證據檔在核對與複製之間被改

附錄 A.1 的第 2 項。

**Files:**
- Modify: `src/vcp/train/run.py`（`_Prepared` 約 540、`_consume` 約 655、`_run_attempt` 約 967）
- Test: `tests/unit/train/test_run_authorization.py`

- [ ] **Step 1: 寫會失敗的測試**

  照 `test_any_bound_train_claim_that_changes_is_unauthorized`（約 172）的證據那一例，加 `test_evidence_that_changes_between_its_claim_and_its_copy_is_drift`：帶 `authorization="a1"`，monkeypatch 複製那一步，讓它在複製前改寫證據檔。
  ```python
  with pytest.raises(IntegrityError, match="^drift: --evidence corpus changed") as seen:
      train_run(_spec(..., authorization="a1", evidence=[f"corpus={f}"]))
  assert seen.value.fields["evidence"] == "corpus"
  ```
  再斷言 child 命令沒有被啟動（照同檔其他測試確認 child 沒跑的方式）。

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/train/test_run_authorization.py`
  Expected: 新測試 FAIL（現在不會丟例外）。

- [ ] **Step 3: 實作**

  先讀 `_run_attempt`。`_consume` 算授權比對用的證據 sha 時，把 `{name: sha256}` 存進 `_Prepared`。`attach_cli_evidence` 回來之後、啟動 child 之前，逐個比對複製後的 digest；不同就丟 `IntegrityError(f"drift: --evidence {name} changed between its claim and its copy", fields={"evidence": name})`。失敗時走這個函式裡既有的「啟動前失敗」收尾，不另造一條路。只在 `spec.authorization` 有值時比對。

  如果 `attach_cli_evidence` 其實在 child 啟動之後才跑，停下來回報，不要自己改順序。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/train tests/unit/test_cli_train.py`
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/train/run.py tests/unit/train/test_run_authorization.py
  git commit -m "fix(train): report evidence that changed between its authorization check and its copy as drift"
  ```

---

### Task 7: gc 與 backup 的局部失敗不拖垮整體，rclone 設定檔不再 WARN

附錄 A.1 的第 16、17 項與使用者核准的 `rclone_conf`。

**Files:**
- Modify: `src/vcp/backup/evidence.py`（`Collector._walk_submissions`，約 475）
- Modify: `src/vcp/gc/references.py`（`_resolve` 約 75、約 217）、`src/vcp/gc/scan.py`（約 644–647）
- Modify: `src/vcp/cli_backup.py`（`status_cmd`，約 342–344）
- Test: `tests/unit/backup/test_completeness.py`、`tests/unit/test_gc_references.py`、`tests/unit/test_cli_backup.py`

**Interfaces:**
- Produces：`vcp.gc.references.safe_resolve(path: Path) -> Path`，把 `Path.resolve()` 遇到連結迴圈丟的 `RuntimeError` 轉成 `OSError(errno.ELOOP, ...)`。

- [ ] **Step 1: 寫會失敗的測試**

  - `test_completeness.py`，照 `test_all_steps_over_every_conclusion_that_names_a_run_it_cannot_read`（約 332）加 `test_one_bad_submission_id_skips_only_itself`：台帳裡在正常的 staged 列旁邊多放一列 id 是 `"bad id"` 的。
    ```python
    res = build_manifest(<同範本>, "all")
    assert [s for s in res.skipped if "bad id" in s] and len(res.skipped) == 1
    ```
    並斷言正常那幾個 submission 的檔案都在清單裡。
  - `test_gc_references.py`，照 `test_a_cwd_that_cannot_be_examined_is_reported_unreadable`（約 358）加 `test_a_symlink_loop_is_one_unreadable_reference`：monkeypatch `Path.resolve`，只對某一個紀錄裡的路徑丟 `RuntimeError`（這台機器建不了 symlink）。斷言那個路徑在 `unreadable` 裡，其他引用都還在。
  - `test_cli_backup.py`，照 `test_pull_and_status_cli`（約 156）加 `test_a_leftover_rclone_config_alone_does_not_warn`：清單已全部驗過，monkeypatch `rclone_conf_state` 回傳 `"present"`。
    ```python
    assert "status=OK" in verdict and "rclone_conf=present" in verdict
    ```

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/backup/test_completeness.py tests/unit/test_gc_references.py tests/unit/test_cli_backup.py`
  Expected: 三個新測試 FAIL。

- [ ] **Step 3: 實作**

  - `_walk_submissions`：先算出這個 id 的 label，再 `self.attempt(label, self._walk_one_submission, ...)`，把 `stage_json(...)` 的呼叫搬進新的 `_walk_one_submission`。
  - `safe_resolve` 用在 `references.py` 的兩處，各自只損失那一個單位。`scan.py` 644–647 的 data root 與 configs root 遇到迴圈仍然是 `ValidationFailed`（FAIL），不是略過。不要把 `RuntimeError` 加進 `tolerates`。
  - `status_cmd`：`rclone_conf == "present"` 的那句話不再放進 `notes`，改成一行 `info:` 開頭的人看訊息，在算完 `status` 之後加進 `human`。`rclone_conf=` 欄位照舊印。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/backup tests/unit/test_gc_references.py tests/unit/test_cli_backup.py tests/unit/test_e2e_backup.py`
  加上 `tests/unit` 底下其他檔名帶 `gc` 的測試。
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/backup/evidence.py src/vcp/gc src/vcp/cli_backup.py tests/unit/backup/test_completeness.py tests/unit/test_gc_references.py tests/unit/test_cli_backup.py
  git commit -m "fix(backup,gc): skip one unreadable unit instead of the whole scan; a leftover rclone config is not a warning"
  ```

---

### Task 8: 存取器與 ingest 的三個拒絕

使用者核准的三項：空的 `subsets`、用途不對的收據、`train.yaml` 的名稱。

**Files:**
- Modify: `src/vcp/data/access/access.py`（`DatasetAccess.open`，約 165–176）
- Modify: `src/vcp/measure/provenance.py`（`attach_receipts`，約 92–128）
- Modify: `src/vcp/measure/ingest.py`（`_attach`，約 249–278）
- Test: `tests/unit/data/test_access.py`、`tests/unit/measure/test_provenance.py`、`tests/unit/measure/test_ingest.py`

- [ ] **Step 1: 寫會失敗的測試**

  - `test_access.py`，照 `test_roles_matching_no_subset_is_refused`（約 172）加 `test_an_empty_subsets_is_refused`。`_open` 只在沒給 `roles` 時自己帶 `subsets={"train"}`，所以要明確傳。
    ```python
    for empty in (set(), []):
        with pytest.raises(ValidationFailed, match="^subsets: ") as seen:
            _open(roots, subsets=empty)
        assert seen.value.fields == {"plan": <範本測試用的 plan id>}
    ```
  - `test_provenance.py`，照 `test_attach_receipts_refuses_the_wrong_run_dataset_or_plan`（約 62）加 `test_attach_receipts_refuses_a_measure_or_submit_receipt`，用既有的 `_receipt(roots, ["valA"], purpose=...)`。
    ```python
    for purpose in ("measure", "submit"):
        rid = _receipt(roots, ["valA"], purpose=purpose)
        with pytest.raises(IntegrityError, match="^mismatch: receipt .* purpose"):
            attach_receipts(card, [rid], data_root=roots.data)
    ```
    再加一例：run 卡上已經掛著這種收據的 `AccessRef`（手動放進去）時，再掛同一個 id 不丟例外，回傳的卡不變。
  - `test_ingest.py`，在約 304–318 的 `evidence_conflict` 那一段旁邊加 `test_a_name_already_used_in_train_yaml_conflicts`：用 `save_record` 寫一份 `train.yaml`，裡面有名字是 `corpus`、kind 是 `evidence` 的證據；`run.yaml` 沒有。之後以另一個 kind 用同一個名字 ingest（`labels=["corpus"]`）。
    ```python
    with pytest.raises(ValidationFailed, match="evidence_conflict"):
        ingest(spec(run, ..., labels=["corpus"]))
    ```

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/data/test_access.py tests/unit/measure/test_provenance.py tests/unit/measure/test_ingest.py`
  Expected: 三個新測試 FAIL。

- [ ] **Step 3: 實作**

  - `open`：`allowed = frozenset(subsets)` 之後，空的就丟 `ValidationFailed(f"subsets: no subset given for plan {plan_id!r}", fields={"plan": plan_id})`。
  - `attach_receipts`：dataset、plan、run 三個既有檢查之後，`receipt.purpose in ("measure", "submit")` 就丟 `IntegrityError("mismatch: receipt ... has purpose ...", fields={"receipt": artifact_id, "run": card.run_id})`。迴圈開頭那個「已經掛上就 `continue`」要留在最前面。
  - `_attach`：run 有訓練紀錄時（`has_record(data_root, card.run_id)`），把 `load_record(...).evidence` 接在 `card.evidence` 前面，傳給 `check_names` 與 `_check_code_names`。`vcp.train.records` 在函式裡面 import，避免循環。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/data tests/unit/measure tests/unit/train tests/unit/submit tests/unit/test_cli_eval.py tests/unit/test_e2e_access.py`
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/data/access/access.py src/vcp/measure/provenance.py src/vcp/measure/ingest.py tests/unit/data/test_access.py tests/unit/measure/test_provenance.py tests/unit/measure/test_ingest.py
  git commit -m "fix(access): refuse an empty subsets, a measure or submit receipt, and a name train.yaml already uses"
  ```

---

### Task 9: 提交台帳的寫入邊界

使用者核准的四項：缺換行、路徑是資料夾、`adopt --from` 的來源、平台 ref 的格式。

**Files:**
- Modify: `src/vcp/submit/ledger.py`（在 `complete_length` 旁邊，約 80）、`src/vcp/submit/location.py`（`locate` 約 46–58、`transaction` 約 75–84）
- Modify: `src/vcp/submit/adopt.py`（`_source_paths`、`_source` 約 81–96、`adopt` 約 125）
- Modify: `src/vcp/submit/actions.py`（`record`，約 236）、`src/vcp/submit/platforms/kaggle.py`（`_page_entries`，約 198–200）
- Test: `tests/unit/submit/test_location.py`、`tests/unit/submit/test_adopt.py`、`tests/unit/submit/test_actions.py`、`tests/unit/submit/test_platforms.py`

**Interfaces:**
- Produces：`vcp.submit.ledger.ends_whole(path: Path) -> bool`。檔案不存在、是空檔，或最後一個位元組是換行時回傳 `True`。
- Produces：`vcp.submit.actions.check_platform_ref(ref: str) -> str | None`。ref 可以用就回傳 `None`；否則回傳一句說明哪裡不對的話。空字串、前後有空白、含控制字元（`unicodedata.category(c) == "Cc"`）都算不能用。中間有空白可以。

- [ ] **Step 1: 寫會失敗的測試**

  - `test_location.py`，照 `test_a_transaction_holds_the_ledgers_lock_and_reads_after_taking_it`（約 92）加 `test_a_last_row_without_a_newline_stops_the_transaction`：台帳只有一列完整的 JSON，但去掉結尾的換行。
    ```python
    before = ledger_path.read_bytes()
    with pytest.raises(ValidationFailed, match="bad ledger row") as seen:
        with transaction(paths, profile, command="t"):
            pass
    assert "no newline" in str(seen.value)
    assert ledger_path.read_bytes() == before
    ```
    再加 `test_an_empty_or_missing_ledger_is_whole`：
    ```python
    assert ends_whole(tmp_path / "absent.jsonl") is True
    (tmp_path / "e.jsonl").write_bytes(b"")
    assert ends_whole(tmp_path / "e.jsonl") is True
    ```
  - `test_location.py` 約 77–79：共用台帳的路徑是資料夾時，`locate` 與 `read_only` 的斷言從 `not_adopted:` 改成 `match="^invalid: .*is a directory"`。後面 `rmdir` 之後的 `not_adopted` 斷言不動。
  - `test_adopt.py`，照 `test_adopt_refusals_write_nothing`（約 277）加兩例：
    ```python
    # 共用台帳的路徑是資料夾
    with pytest.raises(ValidationFailed, match="^invalid: .*is a directory"):
        adopt(...)
    # --from 的台帳 stage 了 S2，但這個 dataset 底下沒有 submit/<test>/S2/stage.json
    with pytest.raises(ValidationFailed, match="^invalid: ") as seen:
        adopt("t", sources=[other], ...)
    assert seen.value.fields == {"id": "S2"}
    assert not shared_ledger(paths).exists()
    ```
    再加一例：寫好 `stage.json` 之後，同樣的 `adopt` 成功。既有用 `--from` 的 adopt 測試要先寫 `stage.json`，加一個 helper `_stage_dir(paths, sid)` 寫一份合法的 `Staged`。只收本 checkout 的 configs 台帳的測試不用改。
  - `test_actions.py`，照 `test_record_then_score`（約 109）加 `test_record_refuses_a_ref_it_could_never_match`：
    ```python
    @pytest.mark.parametrize("ref", ["", " x", "x\n", "a\x00b"])
    def test_record_refuses_a_ref_it_could_never_match(pair, ref):
        _staged(pair, _profile())
        with pytest.raises(ValidationFailed, match="^invalid: --platform-ref"):
            record(TEST, "S1", _now_text(), tz="utc", platform_ref=ref, **_kw(pair))
        assert not [r for r in <台帳的列> if r.event == "uploaded"]
    ```
    再加一例：`platform_ref="a b"` 照常記下。
  - `test_platforms.py`，照 `test_parse_submissions_ref_zero_is_not_the_sha_fallback`（約 614）加一例：`{"ref": " 7", ...}` 要丟 `ValidationFailed`，`match="^platform_response: "`，`fields == {"key": "ref"}`。`ref` 是 `""` 或 `None` 時仍然走原本的雜湊後備，不丟例外。

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/submit`
  Expected: 上面新增與修改的測試 FAIL。

- [ ] **Step 3: 實作**

  - `ends_whole` 照 Interfaces。`transaction` 拿到鎖之後、讀台帳之前呼叫它；不完整就丟 `ValidationFailed("bad ledger row: last line has no newline; ...", location=f"{ledger.name}:{<最後一列的行號>}")`，訊息說明要人看過那一列再補換行。不自動補。
  - `locate`：`is_file()` 的判斷之前，`shared.is_dir()` 就丟 `ValidationFailed(f"invalid: the shared ledger path {shared} is a directory", fields={"ledger": "shared"})`。`adopt` 在原本檢查 `target.exists()` 的地方，先對資料夾丟同一句。
  - `adopt`：對每個 `--from` 來的台帳，讀完之後、寫任何東西之前，檢查每一列 `staged` 的 id：`stage_json(paths, sid)` 不是檔案，或 `load_staged(paths, sid).dataset != paths.name`，就丟 `ValidationFailed(f"invalid: ledger source {p} stages {sid!r}, which is not a staged submission of {paths.name!r}", fields={"id": sid})`。本 checkout 的 configs 台帳不檢查。
  - `record`：一開始、上鎖之前，`platform_ref is not None` 時呼叫 `check_platform_ref`，有問題就丟 `ValidationFailed(f"invalid: --platform-ref {why}")`。`_page_entries`：`ref` 不是 `None` 也不是 `""` 時用同一個函式檢查 `str(ref)`，有問題丟 `ValidationFailed(f"platform_response: ref {why}", fields={"key": "ref"})`。`LedgerRow` 的 model 不加驗證。

- [ ] **Step 4: 跑測試，確認通過**

  `adopt()` 的呼叫者不只在 `tests/unit/submit`。
  Run: `uv run pytest tests/unit/submit tests/unit/backup tests/unit/provenance tests/unit/test_cli_submit.py tests/unit/test_e2e_submit.py tests/unit/test_append_only_ledgers.py`
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/submit tests/unit/submit
  git commit -m "fix(submit): stop a ledger write on a missing newline, check adopt sources and platform refs"
  ```
  為了 `stage.json` 而改到 `tests/unit/submit` 以外的測試檔，一起加進這個 commit。

---

### Task 10: 主張與判決：擋住重新 ingest、換檔、換種子

使用者的裁決第 1、2、3 項，細節見「這份計畫定下的裁決」第 1 到 4 條。

**Files:**
- Modify: `src/vcp/measure/runs.py`（新增 `replacements`）
- Modify: `src/vcp/measure/prereg.py`（新增 `measured_elsewhere`，`create_prereg` 呼叫它）
- Modify: `src/vcp/fuse/ablate.py`（`ablate_recipe`，約 260）
- Modify: `src/vcp/measure/judge.py`（三個常數、三個 helper、`judge_prereg`）
- Modify: `src/vcp/submit/gate.py`（`_assert_fresh` 的訊息）
- Test: `tests/unit/measure/test_prereg_judge.py`、`tests/unit/measure/test_runs.py`（沒有就放在測 `append_history` 的那個檔）、`tests/unit/test_cli_eval.py`

**Interfaces:**
- `runs.replacements(data_root: Path, run_id: str) -> list[tuple[str, str]]`：`runs/<run_id>/history.jsonl` 裡每個帶 `subset` 鍵的 `replace` 事件，依檔案順序回傳 `(subset, ts)`。沒有檔案回傳 `[]`。有一列不是 JSON 物件就丟 `ValidationFailed("bad ledger row: ...", location="history.jsonl:<行號>")`。`train run` 寫的 `replace` 事件沒有 `subset`（它記的是 `field`），要略過。
- `prereg.measured_elsewhere(readings: ReadingsLedger, pr: PreRegistration, params_hash: str, data_root: Path) -> list[str]`：候選 run 已經存在時，回傳主張子集裡「候選現在的預測檔 sha，已經在別的 run id 底下、對同一個 metric 與 params 有讀數」的那些，格式 `"<subset> (as <run_id>)"`，排序過。候選的 `run.yaml` 不存在就回傳 `[]`。
- `judge.py` 的常數，逐字：`MEASURED_AS_ANOTHER_RUN = "measured_as_another_run"`、`PREDICTION_REPLACED = "prediction_replaced"`、`ALREADY_JUDGED = "already_judged"`。
- `judge._measured_as_another_run(rows: list[Reading], pr: PreRegistration, pk: str, pairs: dict[str, tuple[Reading, Reading]], logged_at: str) -> list[str]`：對每個成對的子集，取候選這次要判的讀數 `b`；有任何一列讀數的 `run_id != pr.candidate_run`、子集、metric、params 相同、`prediction_sha == b.prediction_sha`，而且 `ts < logged_at`，就回傳 `"<subset> as <run_id>"`。排序、去重。
- `judge._replaced_after_measuring(data_root: Path, rows: list[Reading], pr: PreRegistration, pk: str, logged_at: str) -> list[str]`：對基準與候選各自、對每個主張子集：`replacements` 裡有 `(subset, T)` 且 `T >= logged_at`，而且同一個 run 在這一格（子集、metric、params）有 `ts < T` 的讀數，就回傳 `"<run>/<subset>"`。排序、去重。
- `judge._assert_same_bootstrap(prior: list[Judgement], prereg_id: str, reading_ids: list[str], bootstrap: dict[str, int]) -> None`：`reading_ids` 是空的就直接回傳。在 `prior` 裡找第一筆 `prereg_id` 相同、`sorted(reading_ids)` 相同的判決；它的 `bootstrap` 跟這次不同就丟 `ValidationFailed(f"{ALREADY_JUDGED}: pre-registration {prereg_id!r} was first judged on these readings with --resamples {r} --seed {s}; judge it again with the same values", fields={"prereg": prereg_id})`。

- [ ] **Step 1: 寫會失敗的測試（`test_prereg_judge.py`）**

  先加兩個 helper。`_replace` 就是現有 `test_judge_refuses_a_stale_reading_then_uses_the_newer_one_after_replace`（約 704）裡那段 `ingest(IngestSpec(..., replace=True))`，抽成 `_replace(roots, tmp_path, ds, plan, paths, run_id, subset)`。換進去的內容不能跟任何一個 run 現有的檔相同，否則會撞到「同一份預測在別的 run 量過」那條規則；用另一個 seed 的 `noisy_predictions`。`_twin(roots, tmp_path, ds, plan, paths, src_run, new_run)` 照 `helpers.det_with_runs` 建 `src_run` 的同一個 maker 與 seed，把同樣的預測以 `new_run` 再 ingest 一次，並斷言兩張 run 卡每個子集的 `sha256` 相同。

  ```python
  def test_predictions_measured_under_another_run_id_cannot_be_claimed(roots, tmp_path):
      ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
      _measure(roots, "noisy")
      _twin(roots, tmp_path, ds, plan, paths, "noisy", "noisy2")
      with pytest.raises(ValidationFailed, match="^already_measured: ") as seen:
          create_prereg(paths, _pr(candidate_run="noisy2"), _ledger(paths))
      assert "valA (as noisy)" in str(seen.value) and "valB (as noisy)" in str(seen.value)
      assert list_preregs(paths) == []


  def test_a_claim_written_before_the_measured_predictions_arrive_is_invalid(roots, tmp_path):
      ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
      _measure(roots, "perfect")
      _measure(roots, "noisy")
      create_prereg(paths, _pr(candidate_run="noisy2"), _ledger(paths))  # noisy2 不存在
      _twin(roots, tmp_path, ds, plan, paths, "noisy", "noisy2")
      _measure(roots, "noisy2")
      j = _judge(roots)
      assert j.verdict == "INVALID" and j.per_subset == {}
      assert j.reasons == [
          "measured_as_another_run: valA as noisy",
          "measured_as_another_run: valB as noisy",
      ]


  def test_predictions_replaced_after_they_were_measured_make_the_claim_invalid(roots, tmp_path):
      ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
      create_prereg(paths, _pr(), _ledger(paths))
      _measure(roots, "perfect")
      _measure(roots, "noisy")
      _replace(roots, tmp_path, ds, plan, paths, "noisy", "valA")
      j = _judge(roots)
      assert j.verdict == "INVALID" and j.per_subset == {}
      assert j.reasons == ["prediction_replaced: noisy/valA"]
      time.sleep(0.01)
      _measure(roots, "noisy", subsets=["valA"])
      assert _judge(roots).verdict == "INVALID"


  def test_a_baseline_replaced_after_the_claim_makes_it_invalid(roots, tmp_path):
      ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
      _measure(roots, "perfect")
      create_prereg(paths, _pr(), _ledger(paths))
      _replace(roots, tmp_path, ds, plan, paths, "perfect", "valA")
      _measure(roots, "noisy")
      assert _judge(roots).reasons == ["prediction_replaced: perfect/valA"]


  def test_a_candidate_replaced_before_it_was_measured_is_judged_normally(roots, tmp_path):
      ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
      create_prereg(paths, _pr(), _ledger(paths))
      _measure(roots, "perfect")
      _replace(roots, tmp_path, ds, plan, paths, "noisy", "valA")
      _measure(roots, "noisy")
      j = _judge(roots)
      assert j.verdict != "INVALID" and j.per_subset


  def test_a_baseline_replaced_before_the_claim_needs_only_a_re_measure(roots, tmp_path):
      ds, plan, paths = det_with_runs(roots, tmp_path, n=40)
      _measure(roots, "perfect")
      _replace(roots, tmp_path, ds, plan, paths, "perfect", "valA")
      create_prereg(paths, _pr(), _ledger(paths))
      _measure(roots, "noisy")
      with pytest.raises(ValidationFailed, match="re-measure"):
          _judge(roots)
      time.sleep(0.01)
      _measure(roots, "perfect", subsets=["valA"])
      j = _judge(roots)
      assert j.verdict != "INVALID" and j.per_subset


  def test_a_second_judgement_cannot_change_the_bootstrap(roots, tmp_path):
      _, _, paths = det_with_runs(roots, tmp_path, n=40)
      create_prereg(paths, _pr(), _ledger(paths))
      _measure(roots, "perfect")
      _measure(roots, "noisy")
      _judge(roots)  # resamples=30 seed=0
      for change in ({"seed": 1}, {"resamples": 31}):
          with pytest.raises(ValidationFailed, match="^already_judged: ") as seen:
              _judge(roots, **change)
          assert seen.value.fields == {"prereg": "p001"}
      ledger = paths.measure_dir / "judgements.jsonl"
      assert len(read_rows(ledger, Judgement)) == 1
      _judge(roots)
      assert len(read_rows(ledger, Judgement)) == 2


  def test_a_ledger_that_already_holds_two_seeds_follows_the_first(roots, tmp_path):
      _, _, paths = det_with_runs(roots, tmp_path, n=40)
      create_prereg(paths, _pr(), _ledger(paths))
      _measure(roots, "perfect")
      _measure(roots, "noisy")
      first = _judge(roots)
      old = first.model_copy(update={"bootstrap": {"resamples": 30, "seed": 7}})
      append_row(paths.measure_dir / "judgements.jsonl", old)  # 0.18 允許這樣的第二筆
      _judge(roots)
      with pytest.raises(ValidationFailed, match="^already_judged: "):
          _judge(roots, seed=7)
  ```

  既有的測試要跟著改：
  - `test_judge_refuses_a_stale_reading_then_uses_the_newer_one_after_replace`（約 704）整個刪掉，它的情境由上面第三個測試取代。
  - `test_judgements_ledger_is_append_only`（約 458）：手寫的那一列現在要是合法的判決列。先判一次，把那一列 `model_copy(update={"prereg_id": "other"})` 後手動寫在台帳最前面，再判一次，斷言手寫的那一列逐位元還在。
  - `test_identical_runs_have_zero_delta_and_t_is_capped`（約 375）不用改，但要保持通過：它的基準與候選是同一個 run，這保證了「同一個 run id 不算別的 run」。

  `test_runs.py`：
  ```python
  def test_replacements_lists_only_subset_replacements(tmp_path):
      append_history(tmp_path, "r1", {"event": "replace", "subset": "valA", "old_sha256": "a"})
      append_history(tmp_path, "r1", {"event": "replace", "field": "weights_hash", "old_sha256": "b"})
      got = replacements(tmp_path, "r1")
      assert [s for s, _ in got] == ["valA"] and got[0][1]
      assert replacements(tmp_path, "absent") == []
  ```
  再加一例：`history.jsonl` 有一列 `not json` 時丟 `ValidationFailed`，`match="bad ledger row"`。

  `test_cli_eval.py`，照既有的 judge CLI 測試加一例：同一個主張先判一次，再帶 `--seed 1` 判一次，`exit_code == 1`，VERDICT 有 `status=FAIL` 與 `already_judged:`。

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/measure tests/unit/test_cli_eval.py`
  Expected: 新增的測試 FAIL，原因是函式不存在或沒有丟例外。

- [ ] **Step 3: 實作**

  - `replacements`、`measured_elsewhere` 與 judge 的三個 helper 照 Interfaces。
  - `create_prereg`：既有的 `measured` 檢查之後，`elsewhere = measured_elsewhere(readings, pr, params_key(params), paths.data_root)`；有東西就丟 `ValidationFailed(f"{ALREADY_MEASURED}: candidate {pr.candidate_run!r} has the same predictions as an already measured run on {elsewhere}; a claim must be written before its predictions are measured under any run id")`。
  - `ablate_recipe`：建完 run 之後、進入 `for pr in claims: create_prereg(...)` 之前，先對每個主張呼叫 `measured_elsewhere`；有東西就用同檔既有的 `CANDIDATE_MEASURED` 字丟 `ValidationFailed`，帶 `fields={"run": pr.candidate_run}`。這樣一份預登記都還沒寫。
  - `judge_prereg`：算出 `pairs` 之後，讀判決台帳（`read_rows(paths.measure_dir / JUDGEMENTS_LEDGER, Judgement)`）並呼叫 `_assert_same_bootstrap`。判 INVALID 的順序是：`contaminated`、`measured_before_prereg`、`measured_as_another_run`、`prediction_replaced`，每一種用 `reasons.block(f"{字}: {項目}")` 逐項記下；都沒有才進到 `_per_subset`。INVALID 優先於缺讀數的 FAIL。
  - `judge.py` 檔頭的說明補上三條新規則。`prereg.py` 檔頭那段「Two mechanisms enforce that」跟著改。
  - `gate._assert_fresh`：訊息結尾的 `re-judge after the replacement` 改成 `predictions replaced after a judgement need a new claim: ingest them under a new run id and pre-register before measuring`。`stale_judgement:` 這個字不動。grep 測試裡比對舊句子的地方一起改。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/measure tests/unit/fuse tests/unit/submit tests/unit/gates tests/unit/test_cli_eval.py tests/unit/test_cli_fuse.py tests/unit/test_cli_next.py tests/unit/test_append_only_ledgers.py`
  Expected: 全部通過。另外跑 `uv run python examples/quickstart.py`，要照常跑完。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/measure src/vcp/fuse/ablate.py src/vcp/submit/gate.py tests/unit/measure tests/unit/test_cli_eval.py
  git commit -m "feat(measure): refuse re-ingested, replaced and re-seeded claims instead of only recording them"
  ```
  為了這三條規則而改到的其他測試檔，一起加進這個 commit。

---

### Task 11: stage 與 final：失敗的候選不能當 baseline，讀過封存子集的 baseline 要 WARN

使用者的裁決第 4 項與核准的第 13 項，細節見「這份計畫定下的裁決」第 5 條。

**Files:**
- Modify: `src/vcp/submit/gate.py`（新增 `FAILED_CANDIDATE`、`failed_claims`，`admit` 呼叫它）
- Modify: `src/vcp/submit/stage.py`（`_stage_locked`，約 316 的 `warnings` 之後）
- Modify: `src/vcp/submit/final.py`（`_final_entries` 約 270–320、`_rank_candidates` 約 330、`_final_locked` 約 424）
- Modify: `tests/submit_fixtures.py`（`seed_judgements`）
- Test: `tests/unit/submit/test_gate.py`、`tests/unit/submit/test_stage.py`、`tests/unit/submit/test_final.py`、`tests/unit/test_cli_submit.py`

**Interfaces:**
- `gate.FAILED_CANDIDATE = "failed_candidate"`
- `gate.failed_claims(latest: dict[str, Judgement], run_id: str) -> list[str]`：`latest` 裡以 `run_id` 為候選的主張，如果沒有任何一個是 PASS，回傳它們的 `prereg_id`（排序過）。有任何一個 PASS，或這個 run 從沒當過候選，回傳 `[]`。
- `tests/submit_fixtures.seed_judgements(pair, *, bad_claim: bool = True)`：`bad_claim=False` 時只登記與判決 `p-good`，兩個 run 照舊都量。
- `final._final_entries(...)` 改成回傳 `tuple[list[FinalEntry], list[str]]`，第二個是警告。`_rank_candidates` 跟著多回傳這一個，`_final_locked` 把它接在 `_deadline_warnings(profile)` 後面。

- [ ] **Step 1: 改 fixture，寫會失敗的測試**

  共用的 fixture 裡，`bad` 是 `p-bad` 的失敗候選，而不少測試把 `bad` 當 baseline 來 stage。規則是：一個測試如果把 `bad` 當 baseline stage、而它要測的不是這條拒絕，它的 fixture 就用 `seed_judgements(pair, bad_claim=False)`。`test_stage.py` 的 `ready` 改成這樣，另外加一個 `ready_bad_claim` 用預設值。`test_final.py`、`test_stage_code.py`、`test_cli_submit.py`、`test_e2e_submit.py` 依 Step 2 的失敗結果照同一條規則改。

  `test_gate.py`：
  ```python
  def test_failed_claims_needs_every_claim_of_the_run_to_have_failed():
      latest = {
          "p1": _judgement("p1", candidate="good", verdict="PASS"),
          "p2": _judgement("p2", candidate="good", verdict="FAIL"),
          "p3": _judgement("p3", candidate="bad", verdict="INVALID"),
          "p4": _judgement("p4", candidate="bad", verdict="FAIL"),
      }
      assert failed_claims(latest, "good") == []
      assert failed_claims(latest, "bad") == ["p3", "p4"]
      assert failed_claims(latest, "never-claimed") == []
  ```
  `_judgement` 用同檔既有建判決列的方式；沒有就拿 `seed_judgements` 產生的一列 `model_copy`。

  `test_stage.py`：
  ```python
  def test_a_failed_candidate_cannot_be_staged_as_a_baseline(ready_bad_claim):
      ready = ready_bad_claim
      with pytest.raises(ValidationFailed, match="^failed_candidate: ") as seen:
          stage(_spec(ready, "B1", "bad", "bad.test", kind="baseline", reason="first"))
      assert seen.value.fields == {"run": "bad"} and "--kind probe" in str(seen.value)
      assert not ready.test_paths.submit_dir.exists()
      probe = stage(_spec(ready, "P1", "bad", "bad.test", kind="probe", reason="look"))
      assert probe.staged.gate.admission == "waived"
  ```
  再照約 280–285 那個用 `_bind(ready, "bad", ["train", "holdout"], purpose="custom")` 的測試加一例：
  ```python
  res = stage(_spec(ready, "S3", "bad", "bad.test", kind="baseline", reason="ref"))
  assert [w for w in res.warnings if w.startswith("observed_sealed: ")] == [
      "observed_sealed: 'bad' read 'holdout'; it is staged as a baseline, but its sealed reading is not clean"
  ]
  ```

  `test_final.py`，照 `test_final_drops_a_candidate_whose_receipt_read_the_sealed_subset`（約 255）加兩例：
  - `test_final_warns_about_a_baseline_that_read_the_sealed_subset`：把讀過 holdout 的收據掛在 baseline 的 run 上。那個 submission 仍然 `eligible`，`res.warnings` 有一行以 `observed_sealed: ` 開頭、而且含那個 submission id。
  - `test_final_does_not_rank_a_baseline_that_later_failed_its_claim`：`bad_claim=False` 之下把 `bad` 以 baseline stage 並上傳、有分數（照範本）。之後往評估端的判決台帳加一列（拿 `p-good` 的列 `model_copy(update={"prereg_id": "p-late", "candidate_run": "bad", "baseline_run": "good", "verdict": "FAIL"})`，用 `append_row`）。
    ```python
    entry = next(e for e in res.entries if e.submission_id == "<那個 id>")
    assert entry.eligible is False and entry.why == "failed_candidate"
    ```
    entries 的欄位名照 `FinalResult` 實際的寫。

  `test_cli_submit.py`：照約 257 的 `_stage("S2", "bad", "bad.test", "--kind", "baseline", ...)`，在預設的 fixture（有 `p-bad`）下加一例，`exit_code == 1`，VERDICT 有 `status=FAIL` 與 `failed_candidate:`。

- [ ] **Step 2: 跑測試，確認失敗**

  Run: `uv run pytest tests/unit/submit tests/unit/test_cli_submit.py tests/unit/test_e2e_submit.py`
  Expected: 新增的測試 FAIL。記下因為 fixture 而失敗的既有測試，照 Step 1 的規則處理。

- [ ] **Step 3: 實作**

  - `failed_claims` 照 Interfaces。
  - `admit`：`kind != "candidate"` 的分支裡，`reason_required` 檢查之後，`kind == "baseline"` 時算 `failed = failed_claims(latest_judgements(eval_paths), eval_card.run_id)`；有東西就丟 `ValidationFailed(f"{FAILED_CANDIDATE}: run {eval_card.run_id!r} failed its own claim {failed}; a failed candidate is not ranked as a baseline (use --kind probe to see its score)", fields={"run": eval_card.run_id})`。`probe` 不檢查。
  - `_stage_locked`：`warnings` 建立之後，`spec.kind == "baseline" and profile.sealed_subset in info.observed` 時加一行 `f"observed_sealed: {spec.eval_run!r} read {profile.sealed_subset!r}; it is staged as a baseline, but its sealed reading is not clean"`。`probe` 不加。
  - `_final_entries`：迴圈前算一次 `latest = latest_judgements(eval_paths)`。`else:` 分支裡，`why == ""` 且 `st.kind == "baseline"` 時：`failed_claims(latest, card.run_id)` 有東西就 `why = FAILED_CANDIDATE`；否則如果封存子集在 `observed` 裡，加一行警告 `f"observed_sealed: {sid} ({card.run_id!r}) read {profile.sealed_subset!r}; it is ranked as a baseline, but its sealed reading is not clean"`。

- [ ] **Step 4: 跑測試，確認通過**

  Run: `uv run pytest tests/unit/submit tests/unit/gates tests/unit/backup tests/unit/test_cli_submit.py tests/unit/test_cli_next.py tests/unit/test_e2e_submit.py tests/unit/test_e2e_code.py tests/unit/test_e2e_backup.py`
  Expected: 全部通過。

- [ ] **Step 5: Commit**

  ```bash
  git add src/vcp/submit tests/submit_fixtures.py tests/unit/submit tests/unit/test_cli_submit.py
  git commit -m "feat(submit): a failed candidate cannot be ranked as a baseline; warn when a baseline read the sealed subset"
  ```
  為了 fixture 而改到的其他測試檔，一起加進這個 commit。

---

### Task 12: 文件、紀錄與驗收

**Files:**
- Modify: `docs/reference/cli.md`
- Modify: `CLAUDE.md`，改完整份複製成 `AGENTS.md`
- Modify: `.claude/skills/vcp-eval-and-fuse/`、`.claude/skills/vcp-train-submit-backup/` 裡跟下面行為有關的段落，改完複製到 `.agents/skills/`
- Modify: `docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md`（附錄 A）
- Modify: `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md`（W2 一節）

- [ ] **Step 1: 命令參考（`docs/reference/cli.md`）**

  逐條寫進對應命令的段落：
  - `eval prereg`：`already_measured` 現在也包含「同一份預測已經在別的 run id 底下量過」。
  - `eval judge`：新的 INVALID 原因 `measured_as_another_run`、`prediction_replaced`，各一句話說明什麼時候出現。新的 FAIL `already_judged:`。預測檔修正之後的正路：用新的 run id ingest，寫新的預登記，再量。
  - `submit stage` 與 `submit final`：`failed_candidate:` 與 `why=failed_candidate`；baseline 讀過封存子集的 `observed_sealed:` 警告。
  - `submit record`：`--platform-ref` 不收空字串、前後空白與控制字元。
  - `submit ledger adopt`：`--from` 的來源要是本 dataset stage 過的。
  - `train run` / `train status`：`untracked_code=` 在有 git root 沒掃成時不印；`backed=` 的意思是「在任何目的地有驗過的副本，包含本機資料夾」。
  - `code verify --dir`：匯出目錄只證明自己現有的內容，不證明當初保留了哪些檔。
  - `backup status`：`rclone_conf=present` 不再讓狀態變成 WARN。
  - exit code 那一段：封存子集的拒絕是 FAIL。

- [ ] **Step 2: `CLAUDE.md` 與 skills**

  `CLAUDE.md` 路徑一節講 `measure/<name>/` 的那一條，句尾加一句：「主張寫下之後，主張子集上量過的預測檔不能再換（判 `prediction_replaced`），同一批讀數不能換 seed 重判（`already_judged:`），量過的預測不能換 run id 再主張（`already_measured` / `measured_as_another_run`）；修正用新的 run id 與新的預登記 id。」講提交治理的那一條加一句：「判決沒通過的候選不能改用 `--kind baseline`（`failed_candidate:`），`final` 也不排它。」然後 `cp CLAUDE.md AGENTS.md`，`diff CLAUDE.md AGENTS.md` 不能有輸出。

  兩個 skill 裡如果教人「換掉預測檔之後重判」或「沒通過就用 baseline 送出」，改成上面的正路；改完 `cp -r` 到 `.agents/skills/`。

- [ ] **Step 3: spec 與後記**

  - spec 附錄 A.1 的表加一欄「結果」，19 列逐項填：已修（寫 Task 編號），或沒修的原因。第 6 項寫「後半已修；前半不修，見裁決 8」，第 18 項寫「留到 1.0 之後，見裁決 7」。A.3 第 19 列改寫成 8 則筆記各自的歸類（都在 1.0 之後；`run-evidence:64` 就是 A.1 第 14 項）。
  - followups 的 W2 一節補三段：
    - 「執行期的裁決」：本計畫「這份計畫定下的裁決」九條，加上執行時新增的。
    - 「給 W9 的變更清單」：五個新的 `reason=` 字、`SealedSubsetError` 的 exit code、三個例外類別的更動（`source_audit` 兩處改成 `IntegrityError`）、`path_key` 對 `\\?\` 路徑的改變（這種 root 的鎖檔名與索引檔名會變一次）、`current()` 改以 `attached_at` 判斷、`code=` 在快照讀不動時從 `declared` 變成 `commit`。
    - 「開放待辦」：
      - 基準從沒量過、看到候選分數後才換檔，擋不到。
      - 預測檔改一個位元組就能繞過 sha 的比對。
      - sigma 可以換 seed 重估，判決用最新的一筆，這條路還沒擋。
      - `next` 對「判決過期」與 INVALID 的提示要跟新規則對一次，併入 W3 的那一輪修正。
      - `submit/writers/base.py` 的 `output_ids` 可能把空白的 meta 值當成輸出 id。
      - A.1 第 18 項的 `local_only=`。

- [ ] **Step 4: 驗收**

  Run: `uv run ruff check . && uv run ruff format --check .`
  Expected: 沒有輸出錯誤。

  Run: `uv run pytest tests/unit/test_skills_plugin.py tests/unit/test_package.py tests/unit/test_compat_v0180.py`
  Expected: 全部通過。

  Run: `uv run python examples/quickstart.py`
  Expected: 跑完，最後一行 VERDICT 不是 FAIL 或 ABORT。

  Run: `diff CLAUDE.md AGENTS.md`
  Expected: 沒有輸出。

- [ ] **Step 5: Commit**

  ```bash
  git add docs/reference/cli.md CLAUDE.md AGENTS.md .claude/skills .agents/skills docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md
  git commit -m "docs: describe the W2 refusals and record what each contract item came to"
  ```

全部任務完成後，控制者在 Python 3.11、3.12、3.13、3.14 各跑一次全套 `uv run pytest`（背景執行），結果記進 followups 的 W2 一節。
