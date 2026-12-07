---
name: mlverify-train-submit-backup
description: Use when wrapping a training command with mlverify train run, registering or uploading checkpoints, reading mlverify train status, staging / verifying / uploading / recording / scoring / finalising a submission and recording the final selection ticked on the platform with mlverify submit, or reading a train run that stopped on low_disk / disk_full, or reading a train run's code grade and its code_snapshot / code_trace / untracked_code WARNs or a code_unavailable ABORT, authorizing a full job from a benchmark (mlverify artifact authorize, --authorization), mlverify code snapshot / verify / diff / export, require_code, or building, pushing, verifying and pulling backup manifests with mlverify backup, or listing what is on disk and which mlverify record names it before freeing space with mlverify gc scan — including file vs kernel submissions, submission kinds, backup tiers, and what must not be done without authorisation.
---

# 訓練、提交、備份

## 核心原則
- mlverify 不定義模型：`mlverify train run -- <任何命令>` 只負責記命令、環境、config、console、checkpoint sha 與副本。訓練程式在專案 venv 跑，`--venv` 指專案 `.venv`，Windows 用絕對 interpreter。
- 候選 = (eval 側 run, test 側 run) 一對，身分靠 `weights_hash`（`eval ingest --weights`）或融合配方；`candidate` 必須有新鮮的 `verdict=PASS`。
- 每一步都是「先可審查、再不可逆」：`stage` → `verify` → `upload/record` → `sync/score` → `final --dry-run` → `final`。
- mlverify 不碰平台憑證；`kaggle` CLI 自己取。不要要求使用者貼 token，也不寫進命令、log、台帳。
- 選項以 `--help` 為準；表格與恢復順序見 [reference.md](reference.md)。

## 訓練
```bash
uv run mlverify train run --run R --dataset D --plan fixed-v1 --export <export dir> --venv projects/<c>/.venv --seed 42 \
  --framework "…" --cwd projects/<c> --checkpoints "work/R/*.pt" --final "work/R/best.pt" [--upload DEST] -- <訓練命令>
uv run mlverify train status --run R --verify
```
- 訓練迴圈用 `MaterializedReader(...)` 或 `Session.current().access(subsets={"train"})` 讀資料才有 access receipt；`Session.current().register_checkpoint(path, final=True)`、`s.note(k, v)`、`s.attempt`（第幾個 attempt，`--resume` 後遞增；別呼叫私有的 `_attempt()`）在 `train run` 底下才可用。run 讀的其他檔（teacher 預測、外部語料收據）用 `--evidence NAME=PATH` 或 `s.attach_evidence(name, path)`，標籤集用 `--labels ID` 或 `s.attach_labels(id)`；`register_checkpoint` 只給權重（拿它登記 JSON 會讓 `weights_hash` 變成那份 JSON 的 sha）。
- `train status`：`backed=0` 才是有副本；`unbacked=` 是目前 bytes 沒副本（WARN，不是壞）；`superseded=` 同路徑被後來的登記取代且從沒上傳；`drift=` 檔案與登記 sha 不符（壞）。`attempts[-1]` 是最新一次執行。
- `--resume` 加 attempt；`train upload --run R --dest …` 冪等，`--only final` 只傳最終權重。
- 磁碟（0.16.0）：`train run` 在第一次寫入前量 run 目錄、`--cwd`、checkpoint glob 前綴所在磁碟的可用空間，低於 `--min-free-gib`（預設 10，GiB）就 ABORT `low_disk:`（`free_gib=` `min_free_gib=` `disk_path=`，一個檔都不寫）：清出空間、換磁碟，或明知故犯時調低門檻（`0` 照量照記、不擋）。VERDICT 一律帶 `free_gib=`；`disk_check=unavailable`（WARN）是量不到。`free` 是作業系統回報的磁碟區可用空間，不含 Windows 使用者配額。`train status` 的 `tmp=` 列出殘留的 `.tmp`（框架寫不下留下的半個檔、mlverify 被殺時留的 `.<名>.<nonce>.tmp`），範圍是 run 目錄（遞迴）、已登記 checkpoint 的目錄（不遞迴），以及 `--checkpoints` / `--final` 每個 glob 所在的目錄（`train run` 把 glob 寫進 `started` 事件；只看那個目錄直接底下，不遞迴，相對的 glob 也不往 `--cwd` 之上走），所以第一次存檔就失敗的那個目錄也看得到；只列不刪，確認沒人引用再手動刪。
- `--cwd` 所在 repo 的追蹤檔有未提交改動時 `train run` WARN（`modified=`），diff 存成 `train/git.<n>.patch`；比賽要求只用 commit 過的程式就加 `--require-clean`（第一次寫入前 FAIL `dirty_tree:`）。未追蹤的輸出檔不算改動；訓練中途改了追蹤檔或 commit → WARN `git_changed=`。追蹤檔若含機密，patch 會把它帶進 data root 與備份。
- 開訓前先 commit 專案程式：乾淨的樹只要 VERDICT 的 `commit=` 就說得出跑的是哪一版；髒樹要靠 `train/git.N.patch` 在那個 commit 上 `git apply` 才還原得回來。

## 程式碼快照與授權（0.18.0）
`train run` 每個 attempt 在第一次寫入前，替每個 root 寫或重用一份 `code_snapshot`（內容定址、同內容只存一份），結束時再比對。root = `--cwd` 所在 repo、命令裡 `.py` 所在的 repo、editable 安裝的目錄（**含訓練 venv 裡的 mlverify**）、`--code-root`。VERDICT 一律帶 `code=`（等級）`code_snapshot=ok|partial|none` `code_trace=complete|incomplete|none`，有 git root 時帶 `untracked_code=`。等級讀取時算、取所有 attempt 的最低，永不 WARN：

| 等級 | 意思 |
|---|---|
| `traced` | 每個 root 都有快照，且子程序（用了 `Session`）留下完整的 import 追蹤 |
| `snapshot` | 每個 root 都有快照，列過的檔訓練中沒被改 |
| `commit` | 沒有（齊全的）快照，但 `--cwd` 的 HEAD 乾淨或有 patch，訓練中沒變 |
| `declared` | 其他：舊 run、`eval ingest` 沒掛快照、紀錄讀不動 |

WARN 與處置（訓練照跑，這些只是紀錄說不全）：
- `code_snapshot=partial|none`（`code_missing=<labels>`）：看 `train status --json` 的 root `reason`。`too_large`（檔數 / 雜湊量 / 走訪量超過上限）→ 把輸出目錄 `.gitignore` 掉或縮小 `--code-root`；`unwritable` → Windows 的路徑預檢（含暫存檔名超過 259 字元，`LongPathsEnabled=1` 也一樣；editable 的 mlverify 是整個 checkout，data root 路徑太長它就是這個）或只差大小寫的兩個檔：用短的 data root（例如 `C:/mlverify-data`）；`locked` / `partial` / `drift` 見下。
- `untracked_code=<n>`：n 個未追蹤、未被忽略的 `CODE` 檔進了快照（這是對的：漏列的正是這種檔），但沒有 commit 可以對照；開跑前 stderr 會先印前 5 個路徑。`git add` 它們，或不是程式碼就 `.gitignore`。**wandb 之類把程式碼存進沒被忽略的輸出目錄的工具**，先把那個目錄加進 `.gitignore`，否則每個 run 的快照 id 都不同。未追蹤的設定與資料（`.yaml` `.json` `.ipynb`）不讀、不算身分；要記就 commit，或 `--evidence`。
- `code_changed=<n>`：訓練中途快照列過的檔被改了或刪了（`train.log.jsonl` 有 `note key=code_changed`，列前 5 個路徑）；等級從 `snapshot` 掉到 `commit` 以下。不要在訓練進行中動被 editable 指到的 checkout。
- `code_trace=incomplete`（`code_gaps=<n>`）：有被 import 的模組在 root 外（`outside`，例如 `sys.path` 指到別處）、在 root 底下卻不在快照（`unlisted`：被忽略、就地編譯的 `.so`）或內容已變（`changed`）；細節在 `artifacts/code_trace/<run>-a<n>-t<seq>/trace.json`。`torch.compile`、`TORCH_EXTENSIONS_DIR`、triton 的快取是 `generated`，不算缺口；別的框架用 `register_generated`。`code_trace=none` 不 WARN：子程序沒用 `Session`（或 `MLVERIFY_CODE_TRACE=0`、DataLoader worker、非 0 rank）。要關追蹤設 `MLVERIFY_CODE_TRACE=0`；追蹤失敗只在 stderr 印 `[mlverify] code trace skipped: …`，不改子程序的 exit code。

**`code_unavailable:`（ABORT，exit 2）** 只在給了 `--authorization`（或明要快照的 `mlverify code snapshot`）時出現，沒有降級；run 的檔都沒寫。`cause=locked`：另一個寫入者持同內容的鎖超過 60 秒 → 等它、重跑。`cause=partial`：先前的寫入者中斷，留下同 id 的半途目錄擋住 → 確定沒有別的寫入者在跑，`mlverify artifact clean --kind code_snapshot --older-than 0 --apply`（或等 24 小時寬限期）後重跑。`cause=unwritable`：寫不進（路徑太長、大小寫重名、磁碟）→ 同上，先修環境。`drift:`（FAIL）：掃描之後程式檔被改，等檔案穩定再跑。沒給 `--authorization` 的 run 遇到同樣情況只是 WARN `partial`，不被擋。

**授權（benchmark → 正式 job）**：benchmark 通過後，人決定放行哪些項目變動：
```bash
uv run mlverify artifact authorize --id full-ok --basis run:bench-50 --for train --free param:trained_on --reason "50 筆 benchmark 速度與正確性都過"
uv run mlverify train run --run full --authorization full-ok … -- <訓練命令>     # 第一次寫入前比對；有一項不同 → FAIL unauthorized: differs=<那一項>，一個檔都沒寫
```
產物 job 用 `--for artifact --target-kind K`，正式 job 的 spec 加 `mlverify.artifact.authorization.authorization_input(data_root, id)`。mlverify 不判斷 benchmark 過了沒，授權只記人的決定。撤銷 = `authorize --supersedes OLD`（舊的變 `superseded:`）。沒給 `--config` 時 `param:config_sha256` 是命令的 sha，只 `--free param:command_sha256` 不允許「多跑 epoch」（兩項都 free，或用 `--config`）；`--resume` 要重複 `--authorization`、`--evidence`、`--labels`。

**提交門**：`submit.yaml` 的 `require_code: declared|commit|snapshot|traced`（預設 `declared`，不寫就不擋）；candidate 的等級（eval run、test run、每個 weights run 的最低）不夠 → `stage` FAIL `code_required:`（baseline 與 probe 不擋，只在 `pairing.checks` 記 `code:<run>=<等級>`），`final` 重讀、不夠的 `why=code_required`。**kernel 提交**的 notebook bundle 不屬於任何 run：先 `mlverify code snapshot --root <bundle 目錄>`，`stage --code <id>` 記進 `stage.json`；`require_code` 是 `snapshot` 以上時 kernel candidate 沒給 `--code` → `code_required:`。

**事後驗證**：`mlverify code verify --id ID`（快照自己還成立嗎，不看工作樹）、`mlverify code diff --run R`（那個 run 的程式碼，現在的檔動了沒）、`mlverify code export --id ID --out DIR` → 搬走 → `mlverify code verify --dir DIR`（不需要 git 或原 repo；有上限的快照 WARN `not_kept=`，把缺的大檔手動放進去再驗）。升級順序：整個 data root 與每個訓練 venv 的 mlverify 先升到同一個 0.18 MINOR（否則 FAIL `mlverify_mismatch:`），見 `mlverify-release-and-environments`。

## 提交
```bash
uv run mlverify submit init --dataset D-test --eval-dataset D --plan fixed-v1 --sealed holdout --platform kaggle|manual --metric M --deadline 2026-10-22T23:59:00Z
uv run mlverify eval ingest --run good.test --dataset D-test --plan all-v1 --subset test --format scores_csv --src preds.csv --weights <best.pt>
uv run mlverify submit stage --dataset D-test --id SUB34 --eval-run good --test-run good.test      # 四道門：封槍/截止、eval-test 配對、準入判決、產檔
uv run mlverify submit verify --dataset D-test --id SUB34                                          # 重 hash + 從 test run 重產，位元級
uv run mlverify submit upload --dataset D-test --id SUB34            # 手動平台：record --at "YYYY-MM-DD HH:MM"
uv run mlverify submit sync --dataset D-test                          # 手動平台：score --public …
uv run mlverify eval measure --run good --subsets holdout --unseal --reason "final pick"
uv run mlverify submit final --dataset D-test --dry-run && uv run mlverify submit final --dataset D-test  # 自動封槍
# 然後到平台網頁勾選（final 印的 next: 就是這一步），勾完再記下來；mlverify 不替你勾、select 也不呼叫平台
uv run mlverify submit select --dataset D-test --record SUB34,SUB30 [--message "…"]
# 同一個 id 傳過兩次時指明勾的是哪一發：--record SUB34@<平台 ref>（ref 看 upload 的 platform_ref=）；刻意什麼都不勾：--none
uv run mlverify submit status --dataset D-test                         # 沒有 selection= 的 WARN 才算對上
```
最終選取（0.16.0）：流程是 `final` → 平台勾選 → `select --record` → `status` 沒有 `selection=` 的 WARN。`--record` 是逗號清單，項目是 submission id、`<id>@<ref>`（0.17.0；同一個 id 傳過兩次〔`--force` 重傳、`final` 的 re-send〕時指明勾的是哪一發，ref 是平台給那一發的編號）或 `foreign:<ref>`（隊友或網頁上傳的一發）；`--none` 記「平台上一發都沒勾」（平台照自己的規則挑，Kaggle 是 public 最好的兩發，mlverify 不模擬），`--record` 與 `--none` 恰好給一個。id 要有 `staged` 與 `uploaded` 列，否則 `not_staged:` / `not_uploaded:`，`foreign:` 的 ref 不在台帳、或 `@ref` 的 ref 不是那個 id 的上傳 → `not_found:`（是別的 id 的會說是誰的），空的、重複、`@` 一側是空的、同一個 id 既裸記又 `@ref` → `invalid:`；任何一項不過都不寫列。同一個條目集合（字面，不管順序）再記一次不寫（`written=false`，`--message` 也不更新），`S3` 改記成 `S3@123` 是更精確的紀錄、會寫；記錯了就再記一次，最新的一列為準。不受封槍與截止擋。核對只在 `board_rule: best`：`selection=missing`（截止前 `selection_warn_hours` 小時起，預設 48，還沒記）、`slots`（不同標籤數不是 `min(名額, 可選條目數)`）、`differs`（跟 `final` 選的標籤集合不同；`S3@123` 就是 `S3`）都是 WARN；`unticked`（`--none` 之後）單獨不 WARN，有 `final` 時 `unticked,differs` WARN（mlverify 不知道平台會計哪幾發）：要消掉就勾 `final` 選的並記下來；`board_rule: last` 的平台自己算最後一發，`selection=none`、不 WARN，仍照記。勾到 probe 或出錯的 id 照記，但 mlverify 不看 id 的種類：只有它讓集合跟 `final` 不同（`differs`，要已有 `final` 列）或個數不對（`slots`）時才 WARN，否則不會提醒；`selection_warn_hours: null` 只關 `missing`。`select --record` 之前讀寫同一份台帳的 mlverify 都先升到 0.16.0：舊版讀到 `selected` 列會 FAIL `bad ledger row`；第一次 `--none` 之前都先升到 0.17.0（0.16.0 讀到空的 `chosen` 也 FAIL；`<id>@<ref>` 0.16.0 照載入、多半只會多報 `differs` / `slots`；例外：沒有 `final` 列、可選的 id 有兩個以上、記了 `A@1,A@2` 時，0.17.0 報 `slots`，0.16.0 照條目數報 `ok`）。
kind 只有 `candidate | baseline | probe`：baseline / probe 要 `--reason`，admission 記 waived；probe 永不進 final。不要發明 legacy / emergency。任何一道門不過，`stage` 就 FAIL 且不寫任何檔或台帳列。使用者說「判決 FAIL 沒關係，先丟上去看分數」時：不能當 candidate；只能提議 `--kind probe --reason "…"`（留紀錄、佔配額、不進 final）。判決沒有 PASS 的候選不能改用 `--kind baseline`：`stage` 會 FAIL `failed_candidate:`，`final` 也不排它。量過主張的子集卻沒判的候選也不能：`unjudged_candidate:`，先 `mlverify eval judge`（`final` 同樣不排它）。baseline 讀過 sealed 子集時，`stage` 與 `final` 都 WARN `observed_sealed:`（讀數不乾淨）。上傳本身仍要授權。kernel 提交用 `--kernel user/notebook --version N --output file --weights RUN[:sha]`，要先在授權內拿到真正成功的 notebook 版本。

台帳在哪：`submit.yaml` 的 `ledger: configs`（預設，台帳跟著 git）或 `shared`（`<data_root>/submit/<test>/submissions.jsonl`，同一個 data root 的 worktree 共用一份）。改成 `shared` 前每個寫入者都先升到 0.12.0。共用正本只由 adopt 建立，切換的順序是：(1) 把 `ledger: shared` commit，並在每個 worktree 拉下來——從這時起每個 submit 命令（`status` 也是）都停在 `not_adopted:`；(2) 在任一個 checkout 跑一次 `uv run mlverify submit ledger adopt --dataset D-test [--from <另一個 worktree 的 configs 台帳>]…`：本 checkout 的台帳一定會收，其他 worktree 的用 `--from` 一個都別漏（adopt 只有一次，漏掉的歷史之後收不進來）；(3) 沒有舊台帳的新比賽也跑一次，它建空的正本。`ledger_conflict:` = 兩邊對同一個 id stage 了不同的東西，先查清楚再合。寫入命令彼此會等（最多 60 秒，否則 ABORT `locked:`，訊息寫著誰拿著；`upload` 從同步、上傳到回讀都拿著鎖）。`upload` 先讀平台列表再算配額：讀不到就 FAIL `sync_failed:`，確定要略過才加 `--no-sync`（WARN）；台帳不知道的平台發會補成 `uploaded(source=platform)`（`bound=`），同步寫的列留著，之後的 FAIL 也帶 `sync=`、`bound=`。同一個 id 已上傳過 → FAIL `already_uploaded:`；真要再傳用 `--force "<理由>"`，理由進台帳。`final` 說 `needs_reupload=` 時也一樣：照它印出的命令重傳（`--force "final re-send"`）。寫到一半的殘列、provenance 要重跑的情況見 [reference.md](reference.md)。

## 備份
```bash
uv run mlverify backup manifest --dataset D-test --conclusion submission:SUB34 --id sub34   # 從結論反向走證據圖，寫進 git
uv run mlverify backup push --dataset D-test --manifest sub34 --dest <rclone remote:path|dir> --tier 1   # 先決策層
uv run mlverify backup push … --tier 2 ; … --tier 3                                                    # 重現層、權重層
uv run mlverify backup verify --dataset D-test --manifest sub34 --dest … --tier 2
uv run mlverify backup status --dataset D-test
```
里程碑就備份：訓練完 `train upload` 或 `run:<id>` 清單；重要判決 `judgement:<prereg>`；真實提交 `submission:<id>`。`cache/`、`raw/` 永不進清單；C 槽副本不是異機備份——`train upload --dest <本機目錄>` 留下的副本會跟著 `--tier 3` 推到目的地、在那裡驗（0.13.0 起；rclone 遠端上的副本才就地驗）；`--forget-remote` 要整份清單（含這些本機副本）在目的地驗過。清單要完整：0.10.0 以前為多折 run 建的清單會報 `manifest_incomplete:`（verify FAIL、status `incomplete=`、tier 3 push 擋下），用新 id 重建清單再推、再驗。

## 清磁碟
```bash
uv run mlverify gc scan [--root projects/<c>] [--min-mib 100]          # 只列不刪；--root 加專案目錄這類 data root 以外的地方
uv run mlverify artifact verify --kind gc_scan --id <VERDICT 的 scan=>   # 掃描的 id 就是紀錄
```
- `gc scan`（0.17.0）列出 data root、檢查點目錄（不遞迴）與 `--root` 底下 `>= --min-mib`（預設 100 MiB）的項目，每項一行：類別、大小、路徑、`by <引用者>`、`copy`、`duplicate of <路徑>`。它永遠不刪（沒有 `--apply`），只讀正本（run 卡、台帳、預登記、backup 清單、產物 manifest），不讀 provenance 索引（索引是衍生的、可能過期），不上鎖；結果是掃描當下的快照。
- 讀法：`unreferenced`（mlverify 的紀錄沒提到）、`debris`（`.tmp` 殘檔與半途的產物）、`duplicate of`（位元組和某個被引用的檔完全相同）是候選；`referenced` 有人用；`rebuildable`（materialize 與 audit 快取、provenance 索引）刪了可重建；`protected`（`raw/`、`locks/`、`.git`）不動；`record` 是 mlverify 自己的紀錄、只是沒有結論再依賴它——先問自己是否放棄那個 dataset 或 run，再決定。
- `unreferenced` 只表示 mlverify 的紀錄沒提到，不表示沒人需要：筆記、notebook、別的工具、共用 data root 的別的專案都可能用。刪由人決定、人執行；agent 把清單與引用者給使用者看，不自行刪。
- WARN 先處理再信 `unreferenced`：`skipped=`（有引用沒讀到，它引用的檔可能被說成 `unreferenced`）、`unreadable=`（有目錄沒看到）、`running=`（有 run 還在跑，它正在寫的檔還沒登記）。
- 掃描的 id（VERDICT `scan=`）就是紀錄：產物 `artifacts/gc_scan/<id>/`（`scan.json` + `items.jsonl`）寫著當時每個項目有沒有引用，人刪了檔之後它就是「當時沒有引用」的證據；不能寫的 data root 用 `--no-record`（`scan=none`）。細節見 [reference.md](reference.md)。

## 停在決定點的事
外部上傳、正式提交、sealed 解封、`unlock`、`--overwrite`、`--forget-remote`、刪除 `gc scan` 列出的任何檔、超出算力／費用上限——只在既有授權涵蓋時做；否則先做完 stage / verify / dry-run，再提出一個具體決定點。已授權的事不反覆確認。

## 常見錯誤
- 把 RUNBOOK 的命令當已完成；staged ≠ uploaded；local `remote_copy` ≠ 異機備份（0.13.0 起 tier 3 會把它推到目的地；推完、驗完 `backup status` 才說 verified）；`rclone_conf=unknown` ≠ absent。
- `submit upload` 的 WARN `confirmed=false`：列已經寫了，但不代表上了。重傳之前先到平台看這個 id 在 `at` 前後有沒有一發——有就是上了，重傳會再吃一發配額；`submit sync` 之後會配對（`unconfirmed=` 以 id 為單位，只對第一次上傳的 id 才代表沒上）。mlverify 自己擋同 id 重傳（FAIL `already_uploaded:`），確定要再傳才加 `--force "<理由>"`。CLI 回 0 卻說 `Could not submit to competition` 會是 FAIL `upload_failed:`、不寫列，可以直接重傳。CLI 非 0（例如等回應時斷線）時 mlverify 也回讀：平台列出了 → 照寫一列、WARN `exit_code=`，**不要再傳**；沒列出 → FAIL `upload_failed:`，可以重傳（之後才出現的會被下一次 upload 的同步擋成 `already_uploaded:`；用 `--no-sync` 之前先看平台）；判斷不了 → FAIL `upload_unconfirmed:`，先到平台找這個 id 在送出時間附近的提交，有就 `mlverify submit sync` 記下。
- 把出錯的一發當成還沒出分：Kaggle code submission 的隱藏重跑出錯時，平台列成 `SubmissionStatus.COMPLETE`、分數是空字串，CLI 的 JSON 沒有錯誤訊息。`submit sync` 把對上 id 的這種一發記成 `errored`（不是 `scored`），只在寫入的那一次 WARN（`errored=`）；之後 `status` 把它列成 `errored: <id>`、不算 `unscored`、不 WARN，`report` 那一行結尾 ` errored`，`final` 不排名它（`why=errored`）。錯在哪 mlverify 讀不到，到平台的提交頁看；平台的暫時問題才用同一個 id `--force "<理由>"` 重傳，程式錯了就修好、用新的 notebook 版本以新 id stage。重傳之後、出分之前，那個 id 算 `unscored`。讀寫同一份台帳的 mlverify 都要先升到 0.14.0：舊版讀到 `errored` 列會 FAIL `bad ledger row`。
- 勾錯：平台網頁上手動勾選時勾成別的提交（例如較舊的），`final` 記的只是 mlverify 依 sealed 讀數的建議，不是平台上的勾選。`select --record` 記下實際勾的，`status` 的 `selection=differs`（跟 `final` 不同）或 `slots`（個數不對）會 WARN；回平台改勾，再記一次（最新的一列為準）。`selection=missing` 是截止前還沒記。一個之後被台帳認成自己上傳的 `foreign:<ref>` 在選取裡仍寫 `foreign:<ref>`（台帳記的是人說的），0.17.0 起讀取時解析成那個 id，不再誤報 `differs`，`select` 多印一行 `note:`。
- 磁碟滿：字不帶 `child_` 的（`low_disk:`、`disk_full:`）是 mlverify 自己停下，ABORT；帶 `child_` 的是訓練命令失敗後的診斷，FAIL。`train run` 的 FAIL `reason=child_disk_full:`（console 有 `No space left on device`、`[Errno 28]`、`[WinError 112]` 等字樣，`disk_evidence=console`）或 `child_low_disk:`（失敗後可用空間低於 `--min-free-gib`，只說可能滿過，沒有字樣證據）：清出空間、`train status` 看 `tmp=` 的殘檔，再 `--resume`。`ios_base::badbit`、`file write failed` 這類只說串流壞了的錯誤沒有字樣，只能落到 `child_low_disk:`，空間若已回到門檻以上就什麼都不報。mlverify 自己的紀錄寫不下 → ABORT `disk_full:`、`disk_evidence=mlverify`，已先停掉 child；清出空間後 `--resume`。`--upload` 步驟中途寫滿時 attempt 已結束，用冪等的 `train upload --run R --dest DEST`，不是 `--resume`（VERDICT 的訊息也這樣說）。
- `cli_warnings=` 一直 WARN 就是平台 CLI 該升級了：`sync` / `upload` 讀列表時 CLI 在答案前印了警告行（常見是 `outdated`；人看的輸出有 `cli_warning: …` 與升級提示），mlverify 照常解析、不寫台帳，每次讀列表各自報，所以 CLI 不升級就每次都 WARN。升級 `kaggle_command` 跑的那個 CLI；`status` 不呼叫平台，看不到這件事。0.17.0 起失敗的 `sync` 與上傳前同步的 `sync_failed:` 也帶 `cli_warnings=<n>`（FAIL 時只有個數：警告行在 log，每行一筆 WARNING `kaggle CLI: …`），所以 FAIL 的 `platform_response:` 旁邊的個數 > 0，就先看 log 裡 CLI 說了什麼。
- 把 `unreferenced` 當成可以刪：它只說 mlverify 的紀錄沒提到；`record`、有 WARN（`skipped=` `unreadable=` `running=`）的掃描更不能直接信。
- 直接上傳既有 CSV 再補紀錄：先釐清來源，無法證明身分的檔只能如實標示。
- 在 main checkout 的 venv 啟動訓練：用比賽釘版 worktree 的 `mlverify.exe`（見 `mlverify-release-and-environments`）。
- 把 `code=declared` 或 `code_trace=none` 當 mlverify 壞了：舊 run、沒用 `Session` 的子程序本來就到不了 `traced`，等級是「能證明多少」，不是 WARN；要把門檻變成硬的才設 `require_code`。
- 授權 `--free` 放太多：每個 `--free` 都是一項不再被比對的東西；先看 `authorize` 印的 `claim` 清單，再決定哪幾項真的要變（例如 `param:trained_on`）。用 benchmark 的輸出目錄（沒被 `.gitignore` 的 `.py`）當 `--cwd` 的一部分，會讓正式 run 的快照 id 不同、授權比對失敗。
