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
