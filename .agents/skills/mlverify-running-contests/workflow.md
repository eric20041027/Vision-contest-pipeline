# mlverify 全流程與證據地圖

## 開始前需要的資訊

| 資訊 | 用途 | 缺少時怎麼做 |
|---|---|---|
| 比賽規則、授權、來源 URL、實際下載日 | dataset provenance | 查官方來源；無法確認就不匯入，但可先盤點格式 |
| 任務、類別、官方 metric、submission schema | importer、metric、writer | 先找既有登記項；比賽轉換放 `projects/<contest>/` |
| train/test 路徑與同源單位 | audit 與 group split | 查 patient/study/video/source id，不能以影像列隨機切分代替 |
| 截止時間、時區、每日配額、final slots/board rule | submit profile | 可先完成本地流程，不能猜平台規則 |
| GPU、時間、費用與儲存預算 | 實驗範圍 | 先做最小 baseline；超限前提出具體選項 |
| 已授權外部目的地 | upload 與異機備份 | 可完成 stage/verify/manifest；停在外傳前 |

## 階段與閘門

| 階段 | 主要命令或動作 | 完成證據 / 進下一階段的條件 |
|---|---|---|
| 0. 現況與規則 | 讀文件、盤點 roots/configs/projects | 規則、metric、分組單位、預算與授權範圍寫進 RUNBOOK |
| 1. 資料 | `data import`, `validate`, `audit --against` | card、`samples.jsonl`、manifest 自洽；`source_audit` 存在（VERDICT `source_audit=`）；重複/壞列已有裁決 |
| 1b. 資料改版（分支） | 新版 `import` + `validate`, `data diff --from --to`, `provenance ingest`, `stale --head`, `impact` | `dataset_diff` artifact；每個既有 run 相對新 head 的 VALID/STALE/REVIEW/BROKEN 已知，重跑清單由它決定 |
| 2. 固定切分 | `data split`, `lineage` | 不可變 plan；通常 train + 至少兩個互斥 eval + sealed，group 不跨子集 |
| 3. 訓練輸入 | `data materialize` 或 `data export` | cache manifest 或 export manifest 可由訓練程式讀取 |
| 4. baseline | `train run`（迴圈用 `MaterializedReader` / `Session.access`）, `train status --verify`, `eval ingest`, `measure`, `anchor` | checkpoint 有 sha 與副本；run 的 provenance 等級 `receipt`（`eval status` 顯示）；VERDICT 的 `code=`（0.18.0：`traced` > `snapshot` > `commit` > `declared`）與 `code_snapshot=`、`untracked_code=`、`code_changed=` 的 WARN 已讀懂並處理；valA/valB baseline 讀數與 anchors 存在 |
| 4b. 正式訓練前的授權（先小後大時） | 小規模 benchmark run（或 `ArtifactWriter` 的 benchmark 產物）人看過之後 `mlverify artifact authorize --id A --basis run:<bench>\|artifact:<kind>/<id> --for train\|artifact [--free …] --reason "…"`；正式 job `train run --authorization A`（產物 job 加 `authorization_input`） | 授權列出的 `claim` 就是正式 job 必須跟 benchmark 一樣的東西；換了資料、程式碼、batch、模型之類 → FAIL `unauthorized:`（`differs=` 說是哪一項）、一個檔都沒寫；benchmark 的輸出目錄（沒被 `.gitignore` 的 `.py`，例如 wandb 的 `wandb/`）要先 `.gitignore`，否則正式 run 的快照 id 不同；訓練 venv 的 mlverify 與核心同一個 MINOR |
| 5. 候選 | `eval sigma`（tuning）、`preregister`, `measure`, `judge --strict` | 預登記早於候選讀數；`verdict=PASS` 才準入 |
| 6. 融合 | `fuse recipe`, `ablate --preregister`, `eval measure/judge`, `fuse build` | 每位成員的「有它 vs 沒它」判決都 PASS；配方與成員 sha 固定 |
| 7a. file test 推論 | 專案推論、`eval ingest` | eval/test run 的權重或融合身分匹配；test run 可重產 |
| 7b. kernel 實跑 | 上傳已授權的 dataset/notebook、等實際成功版本與輸出 | 綁定成功 notebook id/version、輸出與 `--weights RUN[:sha]`；不捏造版本或 test run |
| 8. 提交準備 | `submit init`, `stage`, `verify` | file 走 eval/test 配對；kernel 走 notebook/version/weights；四道門通過且 `stage.json` 可驗證 |
| 9. 平台 | `upload` 或 `record`, `sync` 或 `score` | 台帳有真實 uploaded/scored，Kaggle 結果由 CLI 回讀 |
| 10. 決選 | sealed `measure --unseal --reason`, `final --dry-run`, `final`, 平台勾選, `select --record`, `status` | 至少一個 candidate/baseline 已真實上傳或記錄；候選固定；解封後不調參；final 記錄並封槍；平台上實際勾的用 `select --record` 記下（`final` 記的只是 mlverify 的建議；同一個 id 重傳過就寫 `<id>@<平台 ref>` 指明哪一發，刻意什麼都不勾用 `select --none`；第一次 `--none` 之前，讀寫同一份台帳的每個 checkout 都先升到 0.17.0，0.16.0 讀到空的 `chosen` 會 FAIL `bad ledger row`），`status` 沒有 `selection=missing\|slots\|differs` 的 WARN（核對只在 `board_rule: best`；`last` 的平台自己算最後一發，`selection=none`；`--none` 之後是 `selection=unticked`，單獨不 WARN，有 `final` 時 `unticked,differs` WARN） |
| 11. 提交證據備份 | `backup manifest`, `push --tier 1/2/3`, `verify`, `status` | 從真實 submission 重建完整證據圖；異機目的地逐檔 sha 通過 |
| 12. 收尾清磁碟（需要時） | `gc scan [--root projects/<contest>]`（只列不刪） | 備份已 verify；讀 `unreferenced` / `debris` / `duplicate of`，由人決定、人自己刪；`record` 先問自己是否放棄那個 dataset 或 run；WARN（`skipped=` `unreadable=` `running=`）先處理；掃描的 id 記進 RUNBOOK |

小資料集若撐不起四個子集，可以使用較少子集，但要在 RUNBOOK 記錄決定、依據與失去的保證。先檢查每個 group 數及 metric 所需支持：例如每個 multilabel AUC cell 都需要正例與負例。少於兩個 eval 時，`min_bases=2` 不會自動成立；沒有 sealed 就不能宣稱完成正常 sealed final。門檻在看到分數後不得放寬，空集合不能假裝多重驗證。

## submission kind 與平台形態

- `candidate`：必須有新鮮的 PASS judgement；融合 candidate 每位成員都要 PASS。
- `baseline`：需 `--reason`，admission 記為 waived；可以有 sealed 讀數並參與 final，但不能描述成經候選準入。
- `probe`：需 `--reason`，admission 記為 waived，永不進 final。
- `file`：本地 test 預測先 ingest 成 test run，以權重/融合身分和 eval run 配對，再 stage/verify。
- `kernel`：profile 不使用本地 test run；先在既有外部授權內取得真正成功的 notebook version/output，再以 kernel/version/weights stage。上傳 notebook/dataset、執行與 competition submission 是不同平台事實。

不要自行創造 legacy/emergency kind。舊 artifact 只能按真實身分記錄；若要用正式 `baseline` waiver，先以目前 `--help` 與 gate 核對必要證據及理由。

## 十組命令的角色

- `mlverify data import|validate|audit|split|lineage|export|materialize`：建立可追蹤且防洩漏的資料輸入。
- `mlverify train run|upload|status`：包住任意框架，記命令、環境、checkpoint 與副本；mlverify 不替你定義模型。0.18.0 起每個 attempt 也替跑的程式碼做快照（含訓練 venv 裡的 mlverify）並追蹤 import，`--authorization` 把 benchmark 綁到正式 run。
- `mlverify eval ingest|measure|anchor|sigma|preregister|judge|status|report`：把預測正規化，保護量測條件並留下可稽核判決。
- `mlverify fuse recipe|ablate|build`：固定配方並證明每位成員的增益。
- `mlverify submit init|stage|verify|upload|record|score|sync|final|select|lock|unlock|status|report`：治理候選身分、配額、平台事實與決選；`select --record` / `--none` 記下你在平台上實際勾的最終提交。
- `mlverify backup manifest|push|verify|pull|status`：從結論反向收集證據並驗證恢復能力。
- `mlverify artifact create|show|verify|lineage|status|relink|clean`：不可變產物（收據、source audit、dataset diff、policy、程式碼快照、trace、授權、比賽自訂 kind）的建立與稽核；`mlverify artifact authorize` 把 benchmark 證明過的東西記成授權。
- `mlverify code snapshot|verify|diff|export`（0.18.0）：`train run` 以外的程式碼快照（kernel 的 bundle、外部訓練），與事後驗證（`verify` 不看工作樹、`diff` 看現在的檔動了沒、`export` → `verify --dir` 不需要原 repo）。
- `mlverify provenance rebuild|sync|ingest|impact|stale|explain|status|verify-index`：資料改版後判定哪些 run 還有效；SQLite 預設、PostgreSQL optional。
- `mlverify gc scan`：磁碟盤點（0.17.0），列出大項目、類別與引用它的紀錄，寫一份 `gc_scan` 產物；只列不刪、不讀 provenance 索引。

選項與例子以 `docs/reference/cli.md` 和 `--help` 為準。不要從這張地圖拼出未驗證命令。

## 主要持久產物

| 根 | 內容 | 更新規則 |
|---|---|---|
| `$MLVERIFY_DATA_ROOT/raw/<name>/` | 主辦方原始資料 | 永不修改，不進 git |
| `$MLVERIFY_DATA_ROOT/datasets/<name>/` | samples、raw manifest、cache | samples/card 一致；cache 可重建 |
| `$MLVERIFY_DATA_ROOT/runs/<run>/` | run card、預測、train/fuse 證據 | 指定 replace/resume 才換寫，必須留 history/log |
| `$MLVERIFY_DATA_ROOT/measure/<name>/` | readings、judgements、sigma、anchors | 台帳只增；anchor 換寫前先留 log |
| `$MLVERIFY_DATA_ROOT/submit/<test>/<id>/` | submission、stage card | 寫一次不改 |
| `$MLVERIFY_DATA_ROOT/artifacts/<kind>/<id>/` | access_receipt、source_audit、dataset_diff、label_set、evidence、provenance_policy、gc_scan、code_snapshot、code_trace、authorization、自訂 kind | 有 `manifest.json` 才是產物；同 id 不重開，修正用新 id + supersedes |
| `$MLVERIFY_DATA_ROOT/indexes/` | provenance 的 SQLite 索引，每個 checkout 一份（`provenance-<configs root id>.sqlite3`） | 衍生品，可刪可 rebuild，不進 git；新 checkout 或搬過的 checkout 先 rebuild |
| `configs/datasets/<name>/` | dataset card、splits、prereg、fuse、submit、backup | 進 git；不可變物換 id |
| `projects/<contest>/` | 模型、轉換器、metric、writer、notebook、RUNBOOK | 比賽專屬且可重跑 |

## 備份是里程碑工作

- 訓練完成：先用 `train upload` 或 `train run --upload` 驗證 checkpoint 副本；必要時以 `run:<id>` 建 manifest。
- 重要判決完成：以 `judgement:<prereg>` 建新 manifest，保存決策與重現層。
- 真實提交完成：以 `submission:<id>` 建新 manifest，依 tier 1 → 2 → 3 推送並 verify。

manifest 是當下快照，之後的台帳成長不會自動進舊清單。`raw/`、`cache/` 永不進清單；另保存原始資料重新取得方法、Git commit/source bundle、專案程式、環境鎖定檔、必要 notebook bundle。`remote_copy` 只證明那個目的地的副本，C 槽副本不是異機備份：0.13.0 起本機副本跟著 `--tier 3` 推到備份目的地、在那裡驗。0.10.0 以前為多折 run 建的清單會報 `manifest_incomplete:`，換新 id 重建再推、再驗。恢復演練要包含 Git/config 取回、`backup pull/verify`，以及 `submit verify` 重產提交物。

## 收尾時清磁碟

備份 verify 過、比賽結束（或磁碟吃緊）時才清，且只清使用者同意的。`uv run mlverify gc scan --root projects/<contest>`（0.17.0；只列不刪，`--root` 把 data root 以外的專案目錄也看進來）：讀 `unreferenced`、`debris`、`duplicate of`；`record` 是 mlverify 自己的紀錄，先問自己是否放棄那個 dataset 或 run；`rebuildable` 刪了可重建；`protected`（`raw/`、`locks/`、`.git`）不動。VERDICT 有 WARN（`skipped=` `unreadable=` `running=`）先處理再信 `unreferenced`。`unreferenced` 只表示 mlverify 的紀錄沒提到，筆記、notebook 和別的工具可能還要它；刪由人做，掃描的 id（`scan=`）留在 RUNBOOK，當作「當時沒有引用」的證據。

## 重新接手時的判定法

1. 從 Git commit 與 RUNBOOK 找宣稱的最後階段。
2. 用 `eval/status/report`、`train status`、`submit status/report`、`backup status` 找實際最後證據。
3. 對照必要產物；例如有 staged 不代表 uploaded，有 RUNBOOK 命令不代表執行，有 local backup 不代表異機備份（`backup status` 說 `verified=True` 才算，且清單要完整）。
4. 將未完成項縮成下一個可驗證動作。若只有外部目的地或授權缺失，完成本地可審查準備後等待該項，不要重做前段。

只讀介紹或審查時不跑上述 status：直接讀現有卡與台帳，分開標示文件歷史、這次檔案核對與尚未現場驗證的 CLI/平台狀態。

## 每階段最小回報

```text
目前階段：<階段>
已驗證：<VERDICT / 領域判決 / 檔案或台帳>
此次變更：<新 id、commit、run 或無>
未完成：<真實缺口>
下一步：<一個可執行動作>
需要使用者：<只列會改變授權、資源或最終決策的事項；沒有就寫無>
```
