# MLverify 1.0 · W3：`vcp next` 指令 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新增一個唯讀的頂層指令 `vcp next --dataset D`：讀完一場比賽的所有紀錄，回報七道關卡各自的狀態，並印出下一個合法的指令。

**Architecture:** 新套件 `src/vcp/gates/` 分四層：`model.py`（資料型別）、`inputs.py`（把磁碟上的紀錄讀成一個 `GateInputs`）、`rules_eval.py` 與 `rules_submit.py`（每道關卡一個函式，輸入 `GateInputs`、輸出待辦清單，不碰磁碟）、`report.py`（排序、選出 `next`、算每道關卡的狀態）。指令本身在 `src/vcp/cli_next.py`，很薄，形狀照 `vcp eval status`。

**Tech Stack:** Python 3.11+、typer、pydantic v2、pytest。

**Spec:** `docs/superpowers/specs/2026-11-20-mlverify-1-0-design.md`（§4.2）。本計畫的「判斷規則」一節是 spec 沒寫到、這裡定下來的細節；執行時的裁決記在 `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 的「W3」一節。

## Global Constraints

- 2026-12-07 之前不 push、不開 PR。本地分支 `feat/next-command`，疊在 `feat/python-floor`（W1）上：W3 要用 W1 建的 followups 檔，也要受 W1 的 `py311` lint 關卡約束。
- 程式碼裡的名字一律還是 `vcp`。改名是 W6 的腳本最後才做。
- 程式碼必須能在 Python 3.11 解析：不用 PEP 695 泛型語法、不在 f-string 裡重用外層引號（`uv run ruff check .` 會擋）。
- **唯讀**：`next` 不改任何紀錄、不上鎖、不呼叫平台 CLI 或 rclone、不開 provenance 索引、不建立任何目錄。唯一的寫入是 `run_command` 本來就會附加的 `<data_root>/logs/` 命令紀錄。
- 不能呼叫的既有函式：`vcp.submit.gate.admit`（會丟例外）、`vcp.submit.final` 的 `final` 與 `dry_run`（會上鎖）、`vcp.submit.stage.verify`（會寫暫存目錄）、`vcp.backup.status`（會跑 rclone）、`vcp.measure.report.status`（每個 run 都算一次 provenance 雜湊）、任何 `vcp.provenance` 的東西。
- 每個命令以 `VERDICT cmd=next status=… dataset=…` 收尾；`--json` 時 JSON 到 stdout、VERDICT 到 stderr；exit 0（OK / WARN）、1（FAIL）。
- 新增的指令與 VERDICT 欄位屬於 MINOR，`__version__` 與 `CHANGELOG.md` 不動，留給 1.0.0rc1 的發版 commit。
- 取時只用 `vcp.core.time.utc_now()` / `stamp()`；測試寫檔一律 `newline="\n"`。
- commit 格式 `type(scope): 說明`，一個 commit 一件事，不加 co-author 或任何署名尾註，不用 `git add -A`。commit 前跑 `uv run ruff check . && uv run ruff format --check .`。
- 只跑相關的測試檔；全套測試（約 19 分鐘）由協調者跑。

## 判斷規則

### 關卡與步驟

| 關卡 | 名稱 | 步驟 | 前提（不成立時狀態是 `not_yet`） |
|---|---|---|---|
| 1 | `data` | `audit`、`split` | 無 |
| 2 | `baseline` | `baseline` | 有 split plan |
| 3 | `claim` | `claim` | 有 baseline 讀數 |
| 4 | `admission` | `judge`、`stage` | 至少一份屬於 P 的預登記（見「要讀哪些東西」的預登記） |
| 5 | `upload` | `upload` | 提交台帳裡至少一筆 `staged` |
| 6 | `final` | `final` | 至少一筆 `final` 會排名的上傳（不是 probe、最新上傳不是 `errored`），或已經有 `final`（修訂） |
| 7 | `backup` | `backup` | 台帳裡有 `final` |

每道關卡的狀態：有待辦就是 `pending`；沒有待辦而且前提成立是 `ok`；前提不成立是 `not_yet`。

所有待辦依關卡順序排，同一關卡內依各函式產生的順序。`next` 是第一個，`also` 是接下來最多 5 個。沒有任何待辦時 `gate=done`、`step=done`。

### 要讀哪些東西

| 東西 | 怎麼決定 |
|---|---|
| 資料集 D | `--dataset`。`configs/datasets/D/dataset.yaml` 不存在就 FAIL，訊息與 `vcp eval status` 相同：`dataset card not found: <path>` |
| 測試資料集 T | 有 `--test` 就用它：`load_profile` 讀它的 `submit.yaml`，`eval_dataset` 不是 D 就 FAIL `mismatch:`。沒給就掃 `configs/datasets/*/submit.yaml`，收 `eval_dataset == D` 的：0 個是沒有 T；1 個就用；2 個以上 FAIL `ambiguous_test:`，列出名稱並要求 `--test`。讀不動的 `submit.yaml` 不中斷，計入 `unreadable_profiles` |
| split plan P | 有 `--plan` 就用它，不存在 FAIL `not_found:`。沒給：D 只有 1 個 plan 就用它；沒有就是沒有 P；2 個以上時，有 T 就用 T 的 `submit.yaml` 的 `plan_id`，否則 FAIL `ambiguous_plan:`，列出 plan 並要求 `--plan`。有 T 而 P 不是 T 的 `plan_id` 時 FAIL `mismatch:` |
| runs | `vcp.measure.report._runs_for` 改名為公開的 `runs_for`（原本兩個呼叫端一起改），再篩 `plan_id == P`，依 `created_at`、`run_id` 排序。讀不動的計入 `unreadable_runs` |
| 讀數 | `ReadingsLedger(paths.measure_dir / READINGS_LEDGER)` 整份 |
| anchors | `load_anchors(paths)` |
| 預登記 | `list_preregs` + `load_prereg`，依 `prereg_time`（沒有就排最後）、id 排序；再篩掉屬於別的 plan 的：最新判決引用了讀數、而台帳裡那些讀數的 `plan_id` 都不是 P（`eval judge` 不接受兩個 plan 的讀數）。沒有判決、或判決沒引用台帳裡任何讀數的照舊保留 |
| 預登記的參數鍵 | 每一份預登記（含篩掉的）：`params_key(effective_params(get_metric(pr.metric), pr.params))`。不認得的 metric → FAIL `unknown_metric:`（不是 registry 的 ABORT）；`--plugin` 可以先登記比賽自己的 metric |
| 判決 | `vcp.submit.gate.latest_judgements(paths)`，篩掉上一列篩掉的預登記的判決 |
| 提交台帳 | `vcp.submit.location.read_only(paths_T, profile)`。丟出訊息以 `not_adopted:` 開頭的 `ValidationFailed` 時不 FAIL，記成「要 adopt」 |
| sealed 讀數的參數鍵 | `params_key(effective_params(get_metric(profile.metric), profile.metric_params))`，存在 `TestSide.sealed_params_key`；metric 不認得 → FAIL `unknown_metric:`。`submit.yaml` 指名的 plan 不存在 → FAIL `not_found:` |
| 融合紀錄 | P 上每個有 `runs/<id>/fuse.json` 的 run：`load_record`；讀不動記成 None（`submit stage` 會在它上面失敗） |
| 現在 | `GateInputs.now = stamp()`；規則用它比 `deadline`，自己不讀時鐘 |
| 備份台帳 | `BackupLedger(paths_T.backup_log)`；沒有 T 就不讀 |
| 稽核 | `cache/audit/summary.json` 存在 = 跑過稽核；`cache/audit/groups.json` 存在且至少一個鍵 = 有重複群組 |

### 每道關卡產生哪些待辦

> 本表在 2026-11-20 的整條分支審查之後修訂：原表依理想化的紀錄寫成，真實命令寫下與要求的比它多；修訂後的規則照真實命令自己的檢查（見後記 `## W3 next 指令` 的執行期裁決）。

下表的 `B` 是 baseline run、`M` 是 baseline 的 metric：有 anchor 時取第一個符合 P 的 anchor 的 run 與它讀數的 metric，否則取 P 上最早的一筆 eval 子集讀數。`<…>` 是 `next` 不可能知道、要使用者填的值。`E` 是 P 的 eval 子集（逗號分隔），`TR` 是 train 子集，`S` 是 sealed 子集。「量 R」一律指**量之前先有預測**：R 的 run 卡缺 `default_subsets(P, R)`（`measure` 預設會讀的乾淨 eval 子集）中某個子集的預測時，改成 `vcp eval ingest --run R --dataset D --plan P --subset <缺的那個> --format <format> --src <predictions>`（既有的 run 不帶 `--trained-on`）；R 是融合 run 時：`fuse.json` 的每個成員在 P 上的 run 卡都有那個子集的預測，才改成 `vcp fuse build --dataset D --recipe <配方> --run R --subsets <缺的那個>`（`resolve_subsets` 否則拒絕）；不然改成依成員順序第一個缺它的成員的 ingest（有 run 卡是既有的 run、不帶 `--trained-on`；P 上沒有它的卡時是新 run、帶 `--trained-on TR`；成員本身是融合 run 時往下找它的成員），why 說之後才 `fuse build`。「讀數新鮮」指該格最新一筆讀數的 `prediction_sha` 等於 run 卡現在的預測 sha（`eval judge` 只接受這種）。「鎖住」是 `lock_state()` 不是 None；「過期」是 `now >= deadline`。

| 關卡 | 條件 | 待辦（step · subject · command） | why |
|---|---|---|---|
| 1 | 沒有 P 且沒有稽核 | `audit` · D · `vcp data audit --name D --against <T，沒有就 <test-dataset>>` | 先找近似重複與測試集重疊，再寫切分 |
| 1 | 沒有 P | `split` · D · `vcp data split --name D --plan-id <plan-id>`，有重複群組時加 ` --group-from-audit` | 切分只寫一次，之後不能改 |
| 2 | 有 P、P 上沒有任何 eval 子集讀數、有 run | `baseline` · 最早的 run R · 量 R：`vcp eval measure --run R` | 第一個量過的 run 就是之後每個主張比較的 baseline |
| 2 | 同上但沒有 run | `baseline` · D · `vcp eval ingest --run <run> --dataset D --plan P --subset <E 的第一個> --format <format> --src <predictions> --trained-on TR` | 還沒有任何 run；每個 eval 子集各 ingest 一次（列出 E），或用 `vcp train run` 包住訓練 |
| 2 | 有讀數，但沒有任何讀數 r 使 `anchor_key(P, r.subset, r.metric, params_key(r.params))` 在 anchors 裡 | `baseline` · 最早讀數的 run · `vcp eval anchor --run R --subset <該讀數的子集> --metric <該讀數的 metric>`，參數非空時每個鍵（依鍵排序）加 ` --params k=v` | 把 baseline 的讀數凍結成之後每個 run 的護欄 |
| 3 | 有 baseline；某個一般 run 沒有任何讀數，也不是任何預登記的 candidate 或 baseline | `claim` · 該 run · 預登記指令（見下），`--candidate-run` 是該 run | 先寫主張再量；量過才寫的主張會被拒絕 |
| 3 | 有 baseline；某個融合 run（`source.framework == FUSE_FRAMEWORK`）沒有讀數、不是任何預登記的 candidate 或 baseline、不是 `ablate` 的變體（配方 id 不是 `variant_id(別的融合配方, 成員)`），配方至少兩個成員 | `claim` · 該 run · `vcp fuse ablate --dataset D --recipe <fuse.json 的 recipe_id，讀不到就 <recipe-id>> --preregister --metric M --bases E` | 融合 run 逐個成員准入：ablate 為每個成員寫一份主張 |
| 3 | 有 baseline、上兩列沒有產生待辦，而且「沒有預登記」或「每份預登記都判決過且沒有 PASS」 | `claim` · D · 預登記指令，`--candidate-run <candidate-run>` | 先寫下一個主張，再訓練或量 candidate |
| 4 | 預登記沒有判決（或最新判決是 PASS 但引用的讀數已不新鮮，見下），candidate run 不存在 | `judge` · 預登記 id · `vcp eval ingest --run C --dataset D --plan P --subset <E 的第一個> --format <format> --src <predictions> --trained-on TR` | 主張指名的 run 還沒有 |
| 4 | 同上，baseline run 不存在（沒有 P 上的 run 卡也沒有讀數；`eval preregister` 不檢查它） | `judge` · 預登記 id · `vcp eval ingest --run B --dataset D --plan P --subset <E 的第一個> --format <format> --src <predictions> --trained-on TR` | 主張的 baseline 還沒有；`eval measure` 會拒絕 |
| 4 | 同上，baseline B 在某些主張的子集上沒有新鮮讀數 | `judge` · 預登記 id · 量 B：`vcp eval measure --run B --metrics <pr.metric>`，主張的每個參數加 ` --params k=v` | 先量 baseline；少了它 `eval judge` 會寫下永久的 FAIL `missing_readings` |
| 4 | 同上，B 都有，candidate C 在某些主張的子集上沒有新鮮讀數 | `judge` · 預登記 id · 量 C：`vcp eval measure --run C --metrics <pr.metric>`，主張的每個參數加 ` --params k=v` | 在主張的子集上量 candidate（列出缺的子集） |
| 4 | 同上，兩邊都有新鮮讀數 | `judge` · 預登記 id · `vcp eval judge --dataset D --prereg <id>` | 每個主張的子集上兩邊都有讀數 |
| 4 | 最新判決是 PASS，但它的某個 `reading_ids` 不在讀數台帳、或那筆讀數的 run 在 P 上、與讀數同一個 plan 的 run 卡現在的預測 sha 不是讀數的 `prediction_sha`（照 `vcp.submit.gate._assert_fresh`）。讀數的 run 在 P 上沒有 run 卡時無從比對：不算過期、沒有這列，也不 stage | 走上面三列（量測待辦的 `then` 是 `vcp eval judge --dataset D --prereg <id>`）；這份 PASS 不能 stage | 那份 PASS 建立在已被換掉的預測上 |
| 4 | 有 PASS、沒有 T、P 有 sealed 子集（只產生一筆） | `stage` · D · `vcp submit init --dataset <test-dataset> --eval-dataset D --plan P --sealed S --platform <manual\|kaggle> --metric <PASS 那份的 metric> --writer <writer>` | 有 candidate 通過了；先設定在哪裡、怎麼提交。測試資料集要先匯入，kaggle 還要 `--competition` |
| 4 | 有 PASS、沒有 T、P 沒有 sealed 子集（只產生一筆） | `stage` · D · `vcp data split --name D --plan-id <new-plan-id>`（有重複群組時加 ` --group-from-audit`） | P 沒有 sealed 子集，決選要用它；寫一個新 plan（預設子集含 sealed holdout） |
| 4 | 有 PASS、T 要 adopt（只產生一筆） | `stage` · T · `vcp submit ledger adopt --dataset T` | `submit.yaml` 是 `ledger: shared`，但還沒有任何 checkout adopt |
| 4 | T 的台帳鎖住或已過期 | 沒有 stage 待辦 | `submit stage` 會以 `locked:` / `past_deadline:` 拒絕 |
| 4 | PASS 的 candidate C 沒有 `staged` 列的 `eval_run == C`，`submit stage` 會准入（照 `vcp.submit.gate.admit`：有 `fuse.json` 的 C 每個成員都要有一份 component 是該成員的 PASS；用到的 PASS 都新鮮：每筆讀數都比對得到、都沒過期），但 `profile.sealed_subset` 不是 P 的 sealed 子集（只產生一筆） | `stage` · D · `vcp data split --name D --plan-id <new-plan-id>` | `submit stage` 會以 `sealed_subset:` 拒絕 |
| 4 | 同上，sealed 子集正確 | `stage` · C · file：`vcp submit stage --dataset T --id <submission-id> --eval-run C --test-run <test-run>`；kernel：`vcp submit stage --dataset T --id <submission-id> --eval-run C --kernel <user/notebook> --version <version>`，`require_code` 是 `snapshot` 以上時加 ` --code <code-snapshot-id>` | 主張 `<id>` 通過了；用 C 與預測 T 的那個 run 來 stage |
| 5 | 已過期 | 沒有上傳待辦 | `submit upload` / `record` 會以 `past_deadline:` 拒絕 |
| 5 | `staged` 但沒有 `uploaded` 的 id，台帳沒鎖住（鎖住時只有最新 `final` 選中的 id 能送，照 `assert_unlocked`） | `upload` · id · `vcp submit verify --dataset T --id <id>`；`then`：kaggle 是 `vcp submit upload --dataset T --id <id>`，manual 是 `vcp submit record --dataset T --id <id> --at "<YYYY-MM-DD HH:MM>"` | stage 了但還沒送出；先驗檔再送 |
| 6 | 台帳鎖住、沒有 `final` | `final` · T · `vcp submit unlock --dataset T --reason "<why>"` | 台帳被手動鎖住、沒有決選；stage、上傳與 final 都會被拒絕 |
| 6 | 有上傳，且「沒有 `final`」或「有 `final`、沒鎖住、有比它晚記下的上傳」；某個會被排名的上傳（不是 probe、最新上傳的結果不是 `errored`；baseline 也算）的 eval run 用 `vcp.submit.final.sealed_reading` 得不到可用的 sealed 讀數（沒有、過期、不完整；`sealed_size` 是 P 分給 S 的樣本數） | `final` · 該 run · run 卡沒有 S 的預測時是 S 的 ingest（融合 run 照上面「量 R」的融合規則：成員都有 S 才 `fuse build`，否則先 ingest 缺 S 的成員）；否則 `vcp eval measure --run C --subsets S --metrics <metric> --unseal --reason "<why now>"`，`metric_params` 每個鍵加 ` --params k=v` | `final` 用 sealed 讀數排名；打開 holdout 會被記錄並在決選時計入，所以放在決選前一刻 |
| 6 | 同上條件，但沒有任何會被排名的上傳（上傳的都是 probe，或最新上傳都 `errored`）、沒過期 | `final` · 每個 errored 的 id · kaggle：`vcp submit upload --dataset T --id <id> --force "<why again>"`；manual：`vcp submit record --dataset T --id <id> --at "<YYYY-MM-DD HH:MM>"` | `final` 會以 `no_sealed_readings:` 拒絕；它要的是一筆新上傳（只有 probe 時沒有待辦） |
| 6 | 同上條件，有會被排名的上傳，上兩列沒有待辦 | `final` · T · `vcp submit final --dataset T --dry-run`；`then`：`vcp submit final --dataset T` | 先看 dry run 的選擇；真正的 final 會鎖住台帳，屬於比賽結尾 |
| 6 | 有 `final`、`board_rule == "last"`、`_reupload_target` 說最後一筆上傳不是決選的第一發、沒過期 | `final` · 那個 id · kaggle：`vcp submit upload --dataset T --id <id> --force "final re-send"`；manual：`vcp submit record --dataset T --id <id> --at "<YYYY-MM-DD HH:MM>"`（照 `resend_hint`） | 平台算最後一筆上傳；把決選的那發再送一次 |
| 6 | 有 `final`、`board_rule == "best"`，沒有 `selected`，或最新的 `selected` 與決選不同（`_differing_selection`，包括 `--none`） | `final` · T · `vcp submit select --dataset T --record <最新 final 的 chosen，逗號分隔>` | 在平台上勾這幾發，再記下你實際勾的 |
| 7 | 有 `final`、沒有任何比最新 `final` 晚寫的 `manifest` 列 | `backup` · T · `vcp backup manifest --dataset T --conclusion all` | 決選鎖住了；列出它背後的證據（較早的 manifest 不涵蓋這次決選） |
| 7 | 那些 manifest 中最新的 M 沒有 `push` | `backup` · M · `vcp backup push --dataset T --manifest M --dest <dest>` | 把證據推到另一個地方 |
| 7 | M 沒有好的 verify，且最新的 push 有 `failed` | `backup` · M · `vcp backup push --dataset T --manifest M --dest <該 push 的 dest> --tier <該 push 的 tier>` | 上一次 push 有檔沒驗過；再推一次 |
| 7 | M 沒有好的 verify（好的 = 有 `dest`、沒有 `error`、`drift`、`bad_stamps`、`incomplete` 都是 0（`vcp.backup.status.local_ok`）、`copies` 沒有 missing 與 mismatch、`tier` 不低於那個目的地最新 push 的 tier） | `backup` · M · `vcp backup verify --dataset T --manifest M --dest <最新 push 的 dest> --tier <最新 push 的 tier>` | 一個檔一個檔驗副本，涵蓋 push 推過的 tier |

**預登記指令**：`vcp eval preregister --dataset D --id <claim-id> --claim "<what the candidate improves>" --component "<what changed>" --class <model|tuning> --baseline-run B --candidate-run <C> --metric M --subsets E`。

**`--plugin`**：`next` 收到的每個 `--plugin X`，都附加到它建議的 `eval measure`、`eval anchor`、`eval preregister`、`eval judge`、`eval ingest`、`fuse ablate`、`fuse build` 指令後面（` --plugin X`）。

### 輸出

VERDICT 欄位依序：`dataset`、`plan`（有才寫）、`test`（有才寫）、`gate`（1 到 7，或 `done`）、`step`、`pending`（待辦數）、`unreadable_runs`（> 0 才寫）、`unreadable_profiles`（> 0 才寫）。有任一個 unreadable 時 `status=WARN`，否則 `OK`。

人看的輸出：

```
dataset demo · plan fixed-v1 · test none
gate 1 data       ok
gate 2 baseline   ok
gate 3 claim      pending
gate 4 admission  pending
gate 5 upload     not_yet
gate 6 final      not_yet
gate 7 backup     not_yet
next: vcp eval preregister --dataset demo --id <claim-id> ...
      why: measure this run only after its claim is written ...
also: vcp submit init --dataset <test-dataset> ...
VERDICT cmd=next status=OK dataset=demo plan=fixed-v1 gate=3 step=claim pending=2
```

有 `then` 時在 `why` 下面多一行 `      then: <command>`。

`--json` 的 result：`{"dataset", "plan", "test", "gates": [{"gate", "name", "state"}], "next": <item 或 null>, "also": [<item>], "pending": <int>}`；item 是 `{"gate", "step", "subject", "command", "why", "then"}`。

## Review Focus

1. **共用的 `runs/` 裡有別的專案或寫壞的 run 卡。** `next` 不能因此失敗，要算進 `unreadable_runs` 並 WARN。Task 1 的 `test_an_unreadable_run_card_is_counted_not_fatal`。
2. **`ledger: shared` 但還沒 adopt。** 應該建議 adopt，而不是 FAIL。Task 3 的 `test_an_unadopted_shared_ledger_asks_for_adopt`。
3. **打錯的 `--dataset`。** 必須 FAIL，不能回一個「全部 ok」的假結果。Task 1 的 `test_a_missing_dataset_card_fails`。
4. **建議的指令用了不存在的選項**（之後有人改了 CLI）。Task 5 的 `test_every_suggested_command_uses_real_options`。
5. **`next` 偷偷寫了東西**（例如開 SQLite、建目錄、上鎖）。Task 5 的 `test_next_writes_nothing_but_the_command_log`，資料根目錄裡放共用台帳、anchors 與 provenance 索引的情況都要涵蓋。

---

### Task 1：資料型別與讀取

**Files:**
- Create: `src/vcp/gates/__init__.py`、`src/vcp/gates/model.py`、`src/vcp/gates/inputs.py`
- Modify: `src/vcp/measure/report.py`（`_runs_for` 改名 `runs_for`，同檔呼叫端一起改）、所有 `_runs_for` 的呼叫端（`grep -rn _runs_for src tests`）
- Create: `tests/unit/gates/__init__.py`、`tests/unit/gates/builders.py`、`tests/unit/gates/test_inputs.py`

**Interfaces:**
- Consumes: 既有的 `DatasetPaths`、`load_profile`、`read_only`、`ReadingsLedger`、`load_anchors`、`list_preregs`、`load_prereg`、`prereg_time`、`latest_judgements`、`BackupLedger`、`load_plan`、`load_plugins`。
- Produces（`vcp.gates.model`）：

```python
Step = Literal["audit", "split", "baseline", "claim", "judge", "stage", "upload", "final", "backup"]
STEP_GATE: dict[Step, int]   # audit/split 1, baseline 2, claim 3, judge/stage 4, upload 5, final 6, backup 7
GATE_NAMES: dict[int, str]   # 1 data, 2 baseline, 3 claim, 4 admission, 5 upload, 6 final, 7 backup

@dataclass(frozen=True)
class Item:
    step: Step
    subject: str
    command: str
    why: str
    then: str | None = None
    @property
    def gate(self) -> int: ...

@dataclass(frozen=True)
class TestSide:
    name: str
    profile: PlatformProfile
    ledger: SubmissionLedger | None   # None exactly when adopt_needed
    adopt_needed: bool
    backup: BackupLedger
```

- Produces（`vcp.gates.inputs`）：

```python
@dataclass(frozen=True)
class GateInputs:
    dataset: str
    has_audit: bool
    has_audit_groups: bool
    plan: SplitPlan | None
    runs: tuple[RunCard, ...]          # this dataset, plan P, sorted
    unreadable_runs: int
    readings: ReadingsLedger           # the whole dataset ledger
    anchors: Mapping[str, Anchor]
    preregs: tuple[PreRegistration, ...]
    prereg_params: Mapping[str, str]   # prereg_id -> params key
    judgements: Mapping[str, Judgement]
    test: TestSide | None
    unreadable_profiles: int
    plugins: tuple[str, ...]

def load_inputs(
    paths: DatasetPaths, *, plan_id: str | None, test: str | None, plugins: Sequence[str] = ()
) -> GateInputs: ...
```

`vcp.gates.__init__` 匯出 `GateInputs`、`Item`、`load_inputs`（Task 5 再加 `build_report`）。

`tests/unit/gates/builders.py`：寫在磁碟上的最小紀錄，供 Task 1 到 5 共用。先找 `tests/helpers.py` 與 `tests/submit_fixtures.py` 已有的建構函式，能用就用。至少要有：`write_dataset(roots, name="demo") -> DatasetPaths`（卡片 + 一個 plan `fixed-v1`，子集 `train:train`、`valA:eval`、`valB:eval`、`holdout:sealed`）、`write_run(roots, run_id, *, dataset, plan_id, created_at)`、`write_reading(paths, run_id, subset, *, metric="accuracy", ts)`、`write_prereg(paths, prereg_id, *, baseline, candidate, metric="accuracy", subsets=("valA", "valB"))`、`write_judgement(paths, prereg_id, verdict)`、`write_profile(roots, test, *, eval_dataset, plan_id="fixed-v1", platform="manual", ledger="configs", board_rule="last", kind="file")`、`write_ledger_row(paths_T, profile, event, submission_id, **fields)`、`write_backup_row(paths_T, event, manifest_id, **fields)`、`inputs_for(roots, dataset="demo", **kwargs) -> GateInputs`（呼叫 `load_inputs`）。

- [ ] **Step 1：寫失敗的測試**（`tests/unit/gates/test_inputs.py`）

| 測試 | 斷言 |
|---|---|
| `test_a_missing_dataset_card_fails` | `load_inputs` 對沒有卡片的名稱丟 `ValidationFailed`，訊息含 `dataset card not found` |
| `test_a_fresh_dataset_has_nothing_yet` | 只有卡片：`plan is None`、`runs == ()`、`test is None`、`has_audit is False` |
| `test_one_plan_is_chosen_without_asking` | 一個 plan：`plan.plan_id == "fixed-v1"` |
| `test_two_plans_without_a_hint_are_ambiguous` | 兩個 plan、沒有 `--plan`、沒有 T：訊息以 `ambiguous_plan:` 開頭，含兩個 id |
| `test_the_test_profile_picks_the_plan` | 兩個 plan、T 的 `plan_id` 是其中一個：選它 |
| `test_a_plan_that_disagrees_with_the_test_profile_fails` | `--plan` 與 T 的 `plan_id` 不同：`mismatch:` |
| `test_the_test_dataset_is_found_by_its_eval_dataset` | 一個 `submit.yaml` 的 `eval_dataset == "demo"`：`test.name` 是它；另一個指向別的資料集的不算 |
| `test_two_test_datasets_are_ambiguous` | 兩個指向 demo：`ambiguous_test:`，含兩個名稱；給 `--test` 就選它 |
| `test_a_test_profile_for_another_dataset_fails` | `--test` 指向 `eval_dataset` 不是 demo 的：`mismatch:` |
| `test_an_unreadable_profile_is_counted` | 一個寫壞的 `submit.yaml`：`unreadable_profiles == 1`，不丟例外 |
| `test_an_unreadable_run_card_is_counted_not_fatal` | `runs/x/run.yaml` 是亂碼：`unreadable_runs == 1`，其他 run 照讀 |
| `test_runs_are_this_dataset_and_plan_in_creation_order` | 別的資料集、別的 plan 的 run 不在；順序依 `created_at` |
| `test_an_unadopted_shared_ledger_is_recorded_not_raised` | `ledger: shared` 沒有 adopt：`test.adopt_needed is True`、`test.ledger is None` |
| `test_an_unknown_metric_in_a_claim_fails` | 預登記的 metric 沒有登記：丟例外，訊息含該 metric 名稱 |
| `test_audit_files_are_seen` | 寫 `summary.json` 與非空 `groups.json`：兩個旗標都是 True；`groups.json` 是 `{}` 時 `has_audit_groups is False` |

- [ ] **Step 2：跑測試，確認失敗**

Run: `uv run pytest tests/unit/gates/test_inputs.py -p no:cacheprovider`
Expected: 收集時 `ModuleNotFoundError: No module named 'vcp.gates'`。

- [ ] **Step 3：實作 `model.py`、`inputs.py`，並把 `_runs_for` 改名 `runs_for`**

`load_inputs` 依「要讀哪些東西」一表的順序：先卡片，再 T，再 P，再其他。不建立任何目錄；每個讀取前先確認檔案或目錄存在，不存在就當成空的。`load_plugins(plugins)` 在讀預登記之前呼叫。

- [ ] **Step 4：跑測試，確認通過**

Run: `uv run pytest tests/unit/gates tests/unit/test_cli_eval.py -p no:cacheprovider`
Expected: 全部 passed（`test_cli_eval.py` 確認改名沒有弄壞 `eval status`）。

- [ ] **Step 5：Commit**

```bash
git add src/vcp/gates/__init__.py src/vcp/gates/model.py src/vcp/gates/inputs.py src/vcp/measure/report.py tests/unit/gates/__init__.py tests/unit/gates/builders.py tests/unit/gates/test_inputs.py
git commit -m "feat(gates): read a contest's records into one snapshot"
```

（`_runs_for` 若還有其他呼叫端，一併加入。）

---

### Task 2：關卡 1 到 3

**Files:**
- Create: `src/vcp/gates/rules_eval.py`
- Create: `tests/unit/gates/test_rules_data_baseline_claim.py`

**Interfaces:**
- Consumes: Task 1 的 `GateInputs`、`Item`。
- Produces（`vcp.gates.rules_eval`）：

```python
def data_items(inputs: GateInputs) -> list[Item]: ...
def baseline_items(inputs: GateInputs) -> list[Item]: ...
def claim_items(inputs: GateInputs) -> list[Item]: ...
def baseline_of(inputs: GateInputs) -> tuple[str, str] | None: ...   # (B, M), None before any reading
def eval_subsets(plan: SplitPlan, role: str) -> list[str]: ...        # subset names with that role, in plan order
def with_plugins(command: str, inputs: GateInputs) -> str: ...        # appends " --plugin X" per plugin
```

規則照「每道關卡產生哪些待辦」一表的關卡 1 到 3。

- [ ] **Step 1：寫失敗的測試**

每個測試用 Task 1 的 builders 在 `tmp_path` 上建情境，再 `inputs_for(...)`。

| 測試 | 情境 → 斷言 |
|---|---|
| `test_a_fresh_dataset_asks_for_the_audit_then_the_split` | 只有卡片、沒有 plan：`[i.step for i in data_items(x)] == ["audit", "split"]`；audit 的指令是 `vcp data audit --name demo` |
| `test_after_the_audit_only_the_split_is_left` | 有 `summary.json`：只有 `split`，指令不含 `--group-from-audit` |
| `test_duplicate_groups_add_group_from_audit` | 有非空 `groups.json`：split 指令以 ` --group-from-audit` 結尾 |
| `test_a_plan_closes_gate_1` | 有 plan：`data_items == []`，不管有沒有稽核 |
| `test_no_run_yet_asks_for_an_ingest` | 有 plan、沒有 run：一筆 `baseline`，指令含 `--plan fixed-v1`、`--subset valA`、`--trained-on train`，why 提到 `valA` 與 `valB` |
| `test_the_earliest_run_is_measured_as_the_baseline` | 兩個 run 都沒讀數：指令是 `vcp eval measure --run <較早的>` |
| `test_a_measured_baseline_is_anchored_next` | baseline 量過、沒有 anchor：指令是 `vcp eval anchor --run baseline --subset valA --metric accuracy` |
| `test_an_anchor_closes_gate_2` | 有符合的 anchor：`baseline_items == []` |
| `test_an_unmeasured_unclaimed_run_needs_a_claim_first` | baseline 量過並 anchor、另一個 run `candidate` 沒讀數：一筆 `claim`，subject `candidate`，指令含 `--baseline-run baseline --candidate-run candidate --metric accuracy --subsets valA,valB` |
| `test_with_no_claim_and_no_new_run_the_next_claim_is_asked_for` | 只有 baseline：一筆 `claim`，subject `demo`，指令含 `--candidate-run <candidate-run>` |
| `test_after_every_claim_failed_a_new_claim_is_asked_for` | 一份預登記、判決 FAIL：一筆 `claim`，subject `demo` |
| `test_a_passed_claim_asks_for_no_new_claim` | 一份 PASS：`claim_items == []` |
| `test_plugins_are_passed_on_to_eval_commands` | `plugins=("projects.x.metrics",)`：measure、anchor、preregister、ingest 的指令都以 ` --plugin projects.x.metrics` 結尾 |
| `test_gates_2_and_3_wait_for_their_prerequisites` | 沒有 plan：`baseline_items == []`、`claim_items == []` |

- [ ] **Step 2：跑測試，確認失敗**

Run: `uv run pytest tests/unit/gates/test_rules_data_baseline_claim.py -p no:cacheprovider`
Expected: `ModuleNotFoundError: No module named 'vcp.gates.rules_eval'`。

- [ ] **Step 3：實作 `rules_eval.py` 的六個函式**

why 的英文句子用表裡的意思，自己寫成一句完整的英文；測試只斷言表裡明列的字。

- [ ] **Step 4：跑測試，確認通過**

Run: `uv run pytest tests/unit/gates -p no:cacheprovider`
Expected: 全部 passed。

- [ ] **Step 5：Commit**

```bash
git add src/vcp/gates/rules_eval.py tests/unit/gates/test_rules_data_baseline_claim.py
git commit -m "feat(gates): the data, baseline and claim gates"
```

---

### Task 3：關卡 4（判決與 stage）

**Files:**
- Modify: `src/vcp/gates/rules_eval.py`（加 `judge_items`）
- Create: `src/vcp/gates/rules_submit.py`（`stage_items`）
- Create: `tests/unit/gates/test_rules_admission.py`

**Interfaces:**
- Consumes: Task 1、2。
- Produces：

```python
def judge_items(inputs: GateInputs) -> list[Item]: ...     # vcp.gates.rules_eval
def stage_items(inputs: GateInputs) -> list[Item]: ...     # vcp.gates.rules_submit
```

`judge_items` 用既有的 `vcp.measure.prereg.measured_subsets(inputs.readings, pr, inputs.prereg_params[pr.prereg_id])`，不自己重寫一份。

- [ ] **Step 1：寫失敗的測試**

| 測試 | 情境 → 斷言 |
|---|---|
| `test_a_claim_on_a_run_that_does_not_exist_asks_for_it` | 預登記指名 `candidate`，沒有這個 run：`judge`，指令以 `vcp eval ingest --run candidate` 開頭 |
| `test_an_unmeasured_candidate_is_measured_next` | candidate 存在、沒讀數：`vcp eval measure --run candidate --metrics accuracy`，why 提到 `valA` 與 `valB` |
| `test_a_half_measured_candidate_names_the_missing_subset` | 只量了 valA：why 提到 `valB`、不提 `valA` |
| `test_a_fully_measured_candidate_is_judged_next` | 兩個子集都量過：`vcp eval judge --dataset demo --prereg p1` |
| `test_a_judged_claim_needs_no_judging` | 有判決（任何結果）：`judge_items == []` |
| `test_a_pass_without_a_test_dataset_asks_for_submit_init` | PASS、沒有 T：一筆 `stage`，指令以 `vcp submit init --dataset <test-dataset> --eval-dataset demo --plan fixed-v1 --sealed holdout` 開頭 |
| `test_two_passes_without_a_test_dataset_ask_once` | 兩份 PASS、沒有 T：只有一筆 |
| `test_an_unadopted_shared_ledger_asks_for_adopt` | PASS、T 是 shared 且沒有 adopt：一筆，指令 `vcp submit ledger adopt --dataset demo-test` |
| `test_a_passed_candidate_is_staged_next` | PASS、T 存在、沒有 staged：`vcp submit stage --dataset demo-test --id <submission-id> --eval-run candidate --test-run <test-run>` |
| `test_a_staged_candidate_needs_no_staging` | 有 `staged` 列 `eval_run == "candidate"`：`stage_items == []` |
| `test_kernel_submissions_ask_for_the_kernel` | `kind="kernel"`：stage 指令以 ` --kernel <user/notebook>` 結尾 |
| `test_fail_and_invalid_are_never_staged` | 判決 FAIL 與 INVALID：`stage_items == []` |

- [ ] **Step 2：跑測試，確認失敗**

Run: `uv run pytest tests/unit/gates/test_rules_admission.py -p no:cacheprovider`
Expected: `ImportError`（`judge_items` 或 `vcp.gates.rules_submit` 不存在）。

- [ ] **Step 3：實作 `judge_items` 與 `stage_items`**

- [ ] **Step 4：跑測試，確認通過**

Run: `uv run pytest tests/unit/gates -p no:cacheprovider`
Expected: 全部 passed。

- [ ] **Step 5：Commit**

```bash
git add src/vcp/gates/rules_eval.py src/vcp/gates/rules_submit.py tests/unit/gates/test_rules_admission.py
git commit -m "feat(gates): the admission gate: judge, then stage"
```

---

### Task 4：關卡 5 到 7

**Files:**
- Modify: `src/vcp/gates/rules_submit.py`
- Create: `tests/unit/gates/test_rules_upload_final_backup.py`

**Interfaces:**
- Consumes: Task 1、3。
- Produces（`vcp.gates.rules_submit`）：

```python
def upload_items(inputs: GateInputs) -> list[Item]: ...
def final_items(inputs: GateInputs) -> list[Item]: ...
def backup_items(inputs: GateInputs) -> list[Item]: ...
```

三個函式在 `inputs.test is None` 或 `inputs.test.ledger is None` 時都回空清單。

- [ ] **Step 1：寫失敗的測試**

| 測試 | 情境 → 斷言 |
|---|---|
| `test_a_staged_submission_is_verified_then_recorded_on_manual` | manual、`s1` staged：`command == "vcp submit verify --dataset demo-test --id s1"`，`then` 以 `vcp submit record --dataset demo-test --id s1 --at` 開頭 |
| `test_kaggle_uploads_instead_of_recording` | kaggle：`then == "vcp submit upload --dataset demo-test --id s1"` |
| `test_an_uploaded_submission_needs_no_upload` | `s1` 有 `uploaded`：`upload_items == []` |
| `test_final_first_needs_a_sealed_reading` | `s1` 上傳過、eval run 在 holdout 沒讀數：一筆 `final`，指令含 `--subsets holdout --metrics accuracy --unseal --reason` |
| `test_with_sealed_readings_the_final_pick_is_next` | 有 sealed 讀數：`vcp submit final --dataset demo-test` |
| `test_probes_do_not_need_sealed_readings` | 上傳的是 `kind="probe"`：不要求 sealed 讀數，直接是 `submit final` |
| `test_best_boards_ask_for_the_selection_after_final` | `board_rule="best"`、有 `final`（`chosen=["s1","s2"]`）、沒有 `selected`：`vcp submit select --dataset demo-test --record s1,s2` |
| `test_last_boards_need_no_selection` | `board_rule="last"`、有 `final`：`final_items == []` |
| `test_after_final_the_manifest_is_next` | 有 `final`、沒有備份列：`vcp backup manifest --dataset demo-test --conclusion all` |
| `test_a_manifest_is_pushed_then_verified` | 有 `manifest` m1：`push` 指令含 `--manifest m1 --dest <dest>`；再加 `push`（`dest="remote:x"`）：`verify` 指令以 `--dest remote:x` 結尾；再加 `failed` 為空的 `verify`：`backup_items == []` |
| `test_a_failed_verify_asks_to_verify_again` | 只有 `failed=["a"]` 的 verify：仍是 verify 待辦 |
| `test_nothing_after_stage_without_a_test_dataset` | 沒有 T：三個函式都回 `[]` |

- [ ] **Step 2：跑測試，確認失敗**

Run: `uv run pytest tests/unit/gates/test_rules_upload_final_backup.py -p no:cacheprovider`
Expected: `ImportError`。

- [ ] **Step 3：實作三個函式**

- [ ] **Step 4：跑測試，確認通過**

Run: `uv run pytest tests/unit/gates -p no:cacheprovider`
Expected: 全部 passed。

- [ ] **Step 5：Commit**

```bash
git add src/vcp/gates/rules_submit.py tests/unit/gates/test_rules_upload_final_backup.py
git commit -m "feat(gates): the upload, final and backup gates"
```

---

### Task 5：報告與 `vcp next` 指令

**Files:**
- Create: `src/vcp/gates/report.py`、`src/vcp/cli_next.py`
- Modify: `src/vcp/gates/__init__.py`（匯出 `build_report`、`Report`）、`src/vcp/cli.py`（註冊）
- Create: `tests/unit/gates/test_report.py`、`tests/unit/test_cli_next.py`

**Interfaces:**
- Consumes: Task 1 到 4。
- Produces：

```python
@dataclass(frozen=True)
class GateState:
    gate: int
    name: str
    state: Literal["ok", "pending", "not_yet"]

@dataclass(frozen=True)
class Report:
    dataset: str
    plan: str | None
    test: str | None
    gates: tuple[GateState, ...]     # always seven, gate 1 first
    items: tuple[Item, ...]          # every pending item, in gate order
    unreadable_runs: int
    unreadable_profiles: int
    @property
    def next(self) -> Item | None: ...
    @property
    def also(self) -> tuple[Item, ...]: ...   # items[1:6]

def build_report(inputs: GateInputs) -> Report: ...
```

`vcp.cli_next.next_cmd(dataset, test, plan, plugin, json_mode, data_root, configs_root)`，選項 `--dataset`（必填）、`--test`、`--plan`、`--plugin`（重用 `vcp.cli_eval.PluginOpt`）、`--json`、`--data-root`、`--configs-root`。`cli.py` 以 `app.command("next")(next_cmd)` 註冊，緊接在 `version` 之後。`run_command("next", …, context={"dataset": dataset})`。輸出照「輸出」一節。

- [ ] **Step 1：寫失敗的測試**

`tests/unit/gates/test_report.py`：

| 測試 | 斷言 |
|---|---|
| `test_items_come_in_gate_order` | 有 claim 與 stage 待辦：`[i.gate for i in r.items]` 非遞減，`r.next.step == "claim"` |
| `test_also_holds_at_most_five` | 8 筆待辦：`len(r.also) == 5` |
| `test_gate_states` | 有 plan 與 anchor 過的 baseline、沒有預登記：gate 1、2 `ok`，3 `pending`，4 到 7 `not_yet` |
| `test_nothing_pending_means_every_gate_is_ok` | 走完整條流程（final + 驗過的備份）：`r.next is None`，七個都是 `ok` |

`tests/unit/test_cli_next.py`（用 `typer.testing.CliRunner` 與 `vcp.cli.app`，照 `tests/unit/test_cli_eval.py` 的寫法）：

| 測試 | 斷言 |
|---|---|
| `test_next_on_a_missing_dataset_fails` | exit 1，VERDICT 有 `status=FAIL` 與 `dataset=nope` |
| `test_next_on_a_fresh_dataset_points_at_the_audit` | VERDICT 有 `gate=1 step=audit pending=2`；輸出有 `next: vcp data audit --name demo` |
| `test_next_json_puts_the_result_on_stdout` | `--json`：stdout 是 JSON，`result["next"]["step"] == "audit"`，`len(result["gates"]) == 7`；VERDICT 在 stderr |
| `test_unreadable_runs_make_next_warn` | 一張壞的 run 卡：`status=WARN`、`unreadable_runs=1`、exit 0 |
| `test_next_writes_nothing_but_the_command_log` | 資料根目錄有：一個 run、讀數、anchors、預登記、判決 PASS、`ledger: shared` 已 adopt 的 T 與一筆 staged、一個 `indexes/provenance-*.sqlite3`（任意內容的檔案即可）。跑 `next` 前後對 data root 與 configs root 底下每個檔案記（相對路徑、大小、`st_mtime_ns`、sha256）以及每個目錄：除了 `logs/` 底下，前後完全相同 |
| `test_every_suggested_command_uses_real_options` | 見下 |

`test_every_suggested_command_uses_real_options`：建出能讓每一種 step 都出現的情境（可以分成幾個 `tmp_path` 子目錄各跑一次 `build_report`），收集所有 `item.command` 與 `item.then`。每一個用 `shlex.split` 切開，去掉開頭的 `vcp`，在 `typer.main.get_command(app)` 的指令樹裡往下找子指令，斷言子指令存在，而且每個 `--xxx` 都是該指令的選項名稱。最後斷言收集到的 step 涵蓋 `STEP_GATE` 的全部九種。

- [ ] **Step 2：跑測試，確認失敗**

Run: `uv run pytest tests/unit/gates/test_report.py tests/unit/test_cli_next.py -p no:cacheprovider`
Expected: `ImportError`（`build_report` 不存在）以及 `No such command 'next'`。

- [ ] **Step 3：實作 `report.py`、`cli_next.py`，在 `cli.py` 註冊**

- [ ] **Step 4：跑測試，確認通過**

Run: `uv run pytest tests/unit/gates tests/unit/test_cli_next.py tests/unit/test_cli.py -p no:cacheprovider`
Expected: 全部 passed。

- [ ] **Step 5：Commit**

```bash
git add src/vcp/gates/report.py src/vcp/gates/__init__.py src/vcp/cli_next.py src/vcp/cli.py tests/unit/gates/test_report.py tests/unit/test_cli_next.py
git commit -m "feat(cli): vcp next reports the gates and the next legal command"
```

---

### Task 6：quickstart、文件與 skill

**Files:**
- Modify: `examples/quickstart.py`
- Modify: `docs/reference/cli.md`、`README.md`、`README.zh-TW.md`、`CLAUDE.md`、`AGENTS.md`
- Modify: `.claude/skills/vcp-orientation/SKILL.md`、`.claude/skills/vcp-running-contests/SKILL.md`，再整個複製到 `.agents/skills/` 的同名檔
- Modify: `docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md`

**Interfaces:**
- Consumes: Task 5 的 `vcp next`。
- Produces: 無。

- [ ] **Step 1：quickstart 在每一步之後核對 `next`**

`examples/quickstart.py` 加一個函式 `check_next(expected_step: str, **roots) -> None`：以 `quiet=True` 跑 `vcp next --dataset demo`，再 `expect(output, "next", f"step={expected_step}")`。在下列位置呼叫：

| 在哪一步之後 | 預期 step |
|---|---|
| 3. validate | `audit` |
| 4. split | `baseline` |
| 6. 兩個 run 的 ingest 都做完 | `baseline` |
| 7. measure baseline | `baseline` |
| 8. anchor | `claim` |
| 9. preregister | `judge` |
| 10. measure candidate | `judge` |
| 11. judge | PASS 時 `stage`，其他時 `claim`（判決結果用 `verdict_fields(judged, "eval.judge")` 取） |
| 13. train run | `claim`（新的 run `trained` 沒有主張） |

最後加一個看得到輸出的步驟 `15. next: where the contest stands`（不加 `quiet`），讓讀 README 的人看到它。

Run: `uv run python examples/quickstart.py`
Expected: exit 0，最後印出 `next` 的報告；然後把 `CANDIDATE_ACCURACY` 暫時改成 `0.80` 再跑一次，也要 exit 0（第 11 步之後預期 `claim`），跑完改回 `0.93`。

- [ ] **Step 2：文件**

| 檔案 | 改什麼 |
|---|---|
| `docs/reference/cli.md` | 新增一節 `vcp next`：用途、選項、七道關卡與步驟的表、VERDICT 欄位、唯讀的保證、一段範例輸出 |
| `README.md` 的 Commands 表 | 最前面加一列：`vcp next` · `Reads every record of a contest and prints the next legal command. Writes nothing.` · `next` |
| `README.zh-TW.md` 的同一張表 | 同一列：`讀完一場比賽的所有紀錄，印出下一個合法的指令；什麼都不寫。` |
| `CLAUDE.md` 與 `AGENTS.md` 的「常用命令」 | 第一條之後加：``- `uv run vcp next --dataset D [--test T] [--plan P] [--plugin M]`（唯讀：七道關卡的狀態與下一個合法指令；不知道下一步時先跑它）``。兩個檔案改完要逐位元相同（`diff CLAUDE.md AGENTS.md` 沒有輸出） |
| `vcp-orientation/SKILL.md` | 「怎麼證明『做了』」那一節的唯讀命令清單最前面加 `next`；並在「接下來讀哪個 skill」表之前加一句：不確定現在該做什麼時，先跑 `vcp next --dataset D` |
| `vcp-running-contests/SKILL.md` | 在它的流程開頭加一步：每一步之前先跑 `vcp next --dataset D`，照它的 `next:` 走，`also:` 是可以並行的事 |

改完 `.claude/skills` 後，`cp` 兩個檔到 `.agents/skills/` 同一路徑；`uv run pytest tests/unit/test_skills_plugin.py -p no:cacheprovider` 要通過。

- [ ] **Step 3：後記**

`docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md` 加一節 `## W3 next 指令`，三個小節：`### 判斷規則的來源`（一句話指向本計畫的「判斷規則」一節）、`### 執行期的裁決`（執行時改了什麼、為什麼）、`### 開放待辦`。開放待辦至少寫：

- 關卡 5 只能回報「已 stage」，`verify` 不留台帳事件，所以 `next` 分不出「驗過了沒」。
- 「比賽快結束」`next` 不知道：只要有上傳、沒有 final，就會建議 `submit final`；`deadline` 欄位目前沒有用到。
- 備份只在 `final` 之後建議；沒有測試資料集的比賽永遠到不了關卡 7。

- [ ] **Step 4：跑測試與 lint**

Run: `uv run pytest tests/unit/test_skills_plugin.py tests/unit/test_quickstart_example.py tests/unit/test_cli_next.py -p no:cacheprovider`
Expected: 全部 passed。

Run: `uv run ruff check . && uv run ruff format --check .`
Expected: `All checks passed!`

- [ ] **Step 5：Commit**（兩個 commit）

```bash
git add examples/quickstart.py
git commit -m "feat(examples): the quickstart checks vcp next after every step"
git add docs/reference/cli.md README.md README.zh-TW.md CLAUDE.md AGENTS.md .claude/skills/vcp-orientation/SKILL.md .claude/skills/vcp-running-contests/SKILL.md .agents/skills/vcp-orientation/SKILL.md .agents/skills/vcp-running-contests/SKILL.md docs/superpowers/plans/2026-11-20-mlverify-1-0-followups.md
git commit -m "docs: document vcp next and point agents at it"
```
