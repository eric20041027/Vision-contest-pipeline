# MLverify

[English](README.md) · **繁體中文**

[PyPI](https://pypi.org/project/mlverify/) · [CI](https://github.com/eric20041027/mlverify/actions/workflows/ci.yml) · [命令參考](docs/reference/cli.md) · [變更紀錄](CHANGELOG.md) · Python 3.11+ · [MIT 授權](LICENSE)

MLverify 是一個命令列工具，為 Kaggle、AIdea 等平台上的影像辨識競賽提供可稽核的模型評估。它負責訓練以外的步驟：稽核並切分資料、量測模型、判定哪個候選模型可以採用、管理提交，以及備份證據。訓練本身仍使用 PyTorch、Ultralytics 或其他任何框架。

MLverify 設計為由 Claude Code、Codex 等 coding agent 操作，人工下命令時的行為完全相同。每個命令都以一行機器可讀的判決結束，並拒絕它能偵測到的捷徑，例如在候選已量測之後才登記的比較，或未說明理由就讀取封存的 holdout。無法拒絕的操作會記錄在只增不改的台帳中，因此每個回報的分數都能追溯到背後的讀數。

## 主要功能

- **適合 agent 操作的介面。** 每個命令都以一行 `VERDICT` 與一個 exit code 結束，且從不等待輸入。`mlverify next` 讀取一場競賽的所有紀錄，輸出下一個允許執行的命令。十個 skill（亦以 Claude Code plugin 形式發布）為 agent 說明各項規則。
- **預先登記的比較。** 候選模型必須滿足的主張在量測之前登記。`mlverify eval judge` 只在候選於規定數量的獨立驗證子集（預設為兩個）都通過門檻時才予以採用，每一次判決都會保留。
- **封存的 holdout。** 切分計畫只寫入一次。讀取封存的 holdout 必須說明理由並留下紀錄，開啟次數會在決選時列出。
- **訓練來源紀錄。** 經由 MLverify 讀取資料的訓練會留下收據，列出它存取過的子集；每一次 `mlverify train run` 也會為當時執行的程式碼建立快照，包含尚未 commit 的修改。
- **洩漏稽核。** `mlverify data audit` 在切分之前偵測近重複影像，以及訓練資料與測試資料的重疊。
- **資料改版。** 主辦單位重新釋出資料時，`mlverify data diff` 與 `mlverify provenance stale` 會找出因此失效的 run。
- **提交台帳。** 每一次上傳都對應到產生它的權重。配額與截止時間由命令把關，最終選擇會被鎖定。
- **可驗證的備份。** 備份清單由結果反向產生，並逐檔驗證。

MLverify 目前支援影像資料。表格與文字資料預計在 2.0 加入，詳見[支援的資料與任務](#支援的資料與任務)。

## 目錄

- [安裝](#安裝)
- [快速開始](#快速開始)
- [搭配 coding agent 使用](#搭配-coding-agent-使用)
- [運作方式](#運作方式)
- [處理的失敗模式](#處理的失敗模式)
- [支援的資料與任務](#支援的資料與任務)
- [命令群組](#命令群組)
- [範圍](#範圍)
- [在競賽中使用 MLverify](#在競賽中使用-mlverify)
- [相關工具](#相關工具)
- [背景](#背景)
- [專案狀態](#專案狀態)
- [文件](#文件)

## 安裝

MLverify 需要 Python 3.11 或更新版本。

```bash
pip install mlverify
```

兩組選用的額外相依套件用於特定功能：`eval` 提供 COCO mAP、mIoU 與 Dice，`dicom` 提供 DICOM 匯入器。

```bash
pip install "mlverify[eval,dicom]"
```

只需要命令本身時，也可以使用 `uv tool install mlverify`。

## 快速開始

快速開始腳本會在暫存目錄中建立一個 240 張影像的合成資料集，並執行一場競賽的前半段：從原始影像到候選模型通過採用。腳本不會下載其他任何東西，執行約需一到兩分鐘。

```bash
curl -LO https://raw.githubusercontent.com/eric20041027/mlverify/v1.0.0rc2/examples/quickstart.py
python quickstart.py
```

在 Windows PowerShell 中請改用 `curl.exe`。請以安裝了 MLverify 的 Python 環境執行腳本，因為腳本會透過同一個直譯器呼叫 MLverify。

腳本依序執行以下步驟：

1. 匯入、驗證並切分資料。
2. 記錄兩個模擬模型（baseline 與候選）的預測。
3. 量測 baseline。
4. **預先登記**主張：候選在 accuracy 上勝過 baseline。
5. 量測候選並**判定**該主張。
6. 包裝一次訓練、刪除專案目錄，再驗證這次訓練保留的程式碼快照。
7. 以 `mlverify next` 查詢競賽目前的狀態。

輸出節錄：

```text
VERDICT cmd=data.split status=OK dataset=demo plan=fixed-v1 train=120 valA=60 valB=60 seed=42
VERDICT cmd=eval.preregister status=OK dataset=demo prereg=p1 candidate=candidate baseline=baseline metric=accuracy subsets=valA,valB …
valA  baseline=0.6833 candidate=0.8833 delta=0.2 t=2.98
valB  baseline=0.6833 candidate=0.9333 delta=0.25 t=4.01
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=PASS bases_positive=2 provenance=declared
VERDICT cmd=code.verify status=OK id=code-… files=1 kept=1
```

第二行的主張在候選量測之前就已登記。第五行的 `verdict=PASS` 使候選得以採用。

### 判定失敗的比較

將 `quickstart.py` 中的 `CANDIDATE_ACCURACY` 從 `0.93` 改為 `0.80`，再執行一次：

```text
valA  baseline=0.6833 candidate=0.7333 delta=0.05 t=0.60
valB  baseline=0.6833 candidate=0.8 delta=0.1167 t=1.46
reason: bases_positive 0 < 2
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=FAIL bases_positive=0 provenance=declared
```

候選在兩個子集上的分數仍高於 baseline，但判決為 `FAIL`。`t` 是分數差除以其標準誤，標準誤由 MLverify 對子集重抽樣估計。主張要求兩個子集都達到 t ≥ 2.0；在 0.60 與 1.46 的水準下，觀察到的差距無法與雜訊區分。

### 從原始碼執行

開發使用 [uv](https://docs.astral.sh/uv/)；若尚未安裝本 repository 開發所用的 Python 3.12，uv 會自動安裝。

```bash
git clone https://github.com/eric20041027/mlverify && cd mlverify
uv sync
uv run python examples/quickstart.py
```

## 搭配 coding agent 使用

agent 透過命令操作 MLverify：執行命令、讀取 `VERDICT` 行與 exit code，再進行下一步。命令從不等待輸入。

`mlverify next` 回報競賽目前的狀態與下一個允許執行的命令：

```text
$ mlverify next --dataset demo
dataset demo | plan fixed-v1 | test none
gate 1 data       ok
gate 2 baseline   ok
gate 3 claim      pending
gate 4 admission  pending
gate 5 upload     not_yet
gate 6 final      not_yet
gate 7 backup     not_yet
next: mlverify eval preregister --dataset demo --id <claim-id> --claim "<what the candidate improves>" … --candidate-run trained --metric accuracy --subsets valA,valB
      why: Write the claim before measuring this run; a claim written after the reading is refused.
also: mlverify data split --name demo --plan-id <new-plan-id>
VERDICT cmd=next status=OK dataset=demo plan=fixed-v1 gate=3 step=claim pending=2
```

這是快速開始的最後一步，`next:` 一行經過截短。示範中的訓練 run `trained` 尚未登記主張，因此下一個允許的步驟是在量測它之前先登記主張。`next` 除了自己的命令紀錄之外不寫入任何東西。

十個 skill 為 agent 說明規則，例如：先登記主張再量測、沒有理由不開啟 holdout、不 stage 判決為 `FAIL` 的候選。這些 skill 以 Claude Code plugin 形式發布：

```bash
claude plugin marketplace add eric20041027/mlverify
claude plugin install mlverify@mlverify
```

安裝之後，任何專案都可以用 `/mlverify:<skill>` 呼叫，入口是 `/mlverify:mlverify-orientation`。agent 執行命令的環境也需要安裝 `mlverify` 套件。本 repository 中同一組 skill 位於 `.claude/skills/`（Claude Code）與 `.agents/skills/`（Codex）。本機的 checkout 也可以作為 marketplace（`claude plugin marketplace add C:/path/to/mlverify`）；由於 plugin 以複本形式安裝，拉取更新後請執行 `claude plugin update mlverify@mlverify` 並重新啟動。

[docs/guides/AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md)（英文）列出每個 skill 的適用時機、它防止的錯誤，以及委派整場競賽用的 prompt。

## 運作方式

### 命令判決

每個命令都以如下格式的一行結束：

```text
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=PASS bases_positive=2 provenance=declared
```

| `status` | Exit code | 意義 |
|---|---|---|
| `OK` | 0 | 命令已完成。 |
| `WARN` | 0 | 命令已完成，並回報了需要注意的事項。 |
| `FAIL` | 1 | 有一項檢查未通過、MLverify 拒絕了這個要求，或指定的 run、主張、檔案、資料集不存在（`not_found:`）。 |
| `ABORT` | 2 | 命令無法完成：等待鎖逾時、磁碟將滿、缺少 plugin 或切分計畫、任何登記表都不認得的名稱（指標、匯入器）、與資料集不符的切分計畫、無法重現的錨點讀數，或非預期的例外。`data split` 的兩種拒絕也歸在此類：plan id 已被使用，以及依據從未執行過的稽核分組。 |

命令從不發問。加上 `--json` 時，結果寫到 stdout、判決寫到 stderr，腳本與 agent 都能同時讀取。命令或選項拼錯時，會在任何命令執行之前被拒絕：MLverify 印出用法錯誤、以 exit code 2 結束，最後仍有一行 `VERDICT`（`cmd=usage status=ABORT`）。

### 紀錄

- **只寫一次的紀錄。** 切分計畫、預先登記、融合配方與備份清單寫入後不再修改。要變更就使用新的 id，既有證據因此保持原本的意義。
- **只增不改的台帳。** 讀數、判決與提交只會附加，不會改寫。
- **訓練來源紀錄。** 經由 MLverify 存取器讀取資料的訓練迴圈會留下收據，列出它存取過的子集。每一次 `train run` 都為使用到的原始碼建立快照；使用 MLverify `Session` 的訓練腳本還會記錄程序實際 import 的模組。只匯入預測的 run（例如快速開始中判定的兩個 run）標記為 `provenance=declared`，表示其訓練過程僅為聲明。
- **授權。** `mlverify artifact authorize` 記錄 benchmark 所確立的內容；正式 job 的資料集、ids、程式碼、batch 或模型只要有一項不同，就會被拒絕。

### 強制規則

MLverify 會拒絕它能偵測到的捷徑：

- 候選的預測已經量測之後才登記的主張，無論量測時使用的是候選自己的 run id 或其他 run id；
- 以不同的 seed 對同一批讀數再次判定；
- 未說明理由就讀取封存子集；
- stage 沒有通過判決的候選。

主張登記之後，若同一份預測又以其他 run id 量測，或量測過的預測檔被替換，該主張判定為 `INVALID`。無法拒絕的操作則會記錄下來：每一次判決、每一次開啟 holdout、每一個被替換的檔案與每一次上傳都保留在台帳中，決策所用的分數也從這些台帳讀取。

### 流程

```mermaid
flowchart TD
    A["檢查資料<br/>mlverify data import · validate · audit"] --> B["切分一次<br/>mlverify data split：train、valA、valB、封存的 holdout"]
    B --> C["以自己的命令訓練<br/>mlverify train run -- python train.py"]
    C --> D["量測 baseline<br/>mlverify eval ingest · measure · anchor"]
    D --> E["先登記主張，再量測<br/>mlverify eval preregister → measure → judge"]
    E -- "verdict=PASS" --> F["提交<br/>mlverify submit stage · verify · upload"]
    E -- "FAIL" --> C
    F --> G["決定最終提交<br/>mlverify eval measure --unseal → mlverify submit final"]
    G --> H["備份證據<br/>mlverify backup manifest · push · verify"]
    A -. "主辦單位變更資料" .-> I["找出需要重做的部分<br/>mlverify data diff → mlverify provenance ingest · stale"]
    I -.-> C
```

`mlverify next` 以七道關卡檢查一場競賽：

1. 稽核必須在使用其分組結果的切分之前。
2. 必須先有 baseline 的讀數，才有候選。
3. 主張必須在候選的第一次量測之前。
4. 必須先有 `verdict=PASS`，候選才能 stage。
5. stage 與 verify 必須在任何上傳之前。
6. 必須先有一次實際的上傳，才能以封存子集決選。
7. 必須先有實際的結果，才能建立其備份清單。

第 1、3、4、6、7 關由命令本身把關，違反時直接拒絕；上傳也必須先有 stage 過的提交。第 2 關與第 5 關的 verify 是 `next` 建議的順序。

融合模型採用相同的做法。`mlverify fuse` 記錄配方，每個成員都必須通過各自「納入」對「不納入」的主張。包含所有分支的完整生命週期請見[視覺導覽](docs/guides/MLVERIFY_VISUAL_GUIDE.md)。

## 處理的失敗模式

以下防護措施來自實際競賽中發生過的失誤，詳見[背景](#背景)。

| 失敗模式 | 防護措施 |
|---|---|
| **資料洩漏。** 驗證分數無法延續到 private 排行榜，原因可能是近重複影像跨越了切分、測試影像與訓練資料重疊，或 holdout 曾被查看。 | `mlverify data audit` 在切分之前標出近重複與測試重疊。切分計畫只寫入一次，不再修改。holdout 是封存的：透過 MLverify 讀取必須說明理由、留下紀錄，並在決選時計入開啟次數。 |
| **選擇偏誤。** 候選看起來勝出，是因為反覆量測直到它勝出為止。 | 主張在候選量測之前登記。`mlverify eval judge` 只在候選於主張要求數量的獨立驗證子集上勝出時才予以採用。每一次判決都會附加到台帳，同一批讀數也不能換一個 seed 再判定，因此即使之後有候選通過，先前失敗的判決仍留在紀錄中。融合模型的成員以相同方式逐一審核。 |
| **提交無法追蹤。** 無法確定某次提交來自哪個模型、配額還剩多少，或最終選了哪幾次提交。 | 每一次提交都從一組 run 配對 stage 而來，並以權重的 hash 識別。stage 會拒絕已過截止時間的提交，以及從未通過採用的候選。主張失敗、或量測過卻從未判定的 run，不能改以 baseline 身分 stage；baseline 與 probe 都必須寫下理由，理由會保留在台帳中。上傳會計入配額，並記錄在只增不改的台帳中。`mlverify submit final` 依封存子集的讀數決選，並鎖定台帳。 |
| **證據遺失。** 日後無法重現某個分數，接手的協作者或 agent 也無法判斷模型是用哪些資料訓練的。 | 每個命令都把證據留在磁碟上。備份清單由結果反向產生，並逐份驗證副本。主辦單位變更資料時，`mlverify provenance stale` 會標出因此失效的 run。 |

## 支援的資料與任務

MLverify 支援影像競賽。資料模型要求每一列資料至少有一張影像，每張資料卡都要有影像根目錄。表格與文字資料、K-fold 與時序切分預計在 2.0 加入，因為它們需要變更資料集的 schema。

| 類別 | 內建項目 |
|---|---|
| 任務 | 分類、多標籤、迴歸、偵測、分割 |
| 匯入器 | 影像資料夾、影像 + CSV、CSV 框、COCO、YOLO、DICOM（多序列 study）、JSONL |
| 匯出器 | COCO、YOLO |
| 指標 | accuracy、macro AUC、macro F1、log loss、COCO mAP、mIoU、Dice、RMSE、MAE |
| 融合器 | WBF、mean、rank mean |

COCO mAP、mIoU 與 Dice 需要 `eval` 額外相依，DICOM 匯入器需要 `dicom` 額外相依。

十二個變異軸都是登記表：任務、匯入器、匯出器、解碼器、切分策略、稽核、轉換器、指標、σ_p 方法、融合器、輸出格式與平台。支援一種新形態只需新增一個登記項，schema 與 CLI 都不需要變更。

競賽專屬的指標、轉換器、融合器與輸出格式放在該競賽自己的資料夾，並以 `--plugin <模組>` 載入，因此 MLverify 本身不含任何競賽專屬的程式碼。MLverify 會先以 Python 的方式匯入模組；Python 找不到時，再到目前的工作目錄尋找一次。請在包含該模組的資料夾執行命令；若是 `projects.my_contest.metrics` 這類帶點的名稱，則在包含 `projects` 的資料夾執行。

## 命令群組

每個群組負責競賽的一個部分，可以單獨採用。

| 群組 | 職責 | 命令 |
|---|---|---|
| `mlverify next` | 讀取一場競賽的所有紀錄，輸出下一個允許執行的命令。除命令紀錄外不寫入任何東西。 | `next` |
| `mlverify data` | 資料卡、標準化資料列、切分計畫、入場稽核、解碼快取、資料集差異 | `import`、`validate`、`split`、`audit`、`export`、`materialize`、`diff` |
| `mlverify eval` | 讀數、護欄、預先登記、判決 | `ingest`、`measure`、`anchor`、`sigma`、`preregister`、`judge`、`status`、`report` |
| `mlverify fuse` | 融合配方與成員採用 | `recipe`、`build`、`ablate` |
| `mlverify train` | 包裝任何訓練命令，記錄它讀取與產出的內容 | `run`、`upload`、`status` |
| `mlverify submit` | 配額、截止時間、候選身分、最終選擇、鎖定 | `init`、`stage`、`verify`、`upload`、`record`、`sync`、`final`、`select`、`status` |
| `mlverify backup` | 由結果反向產生的證據清單、分層推送與驗證 | `manifest`、`push`、`verify`、`pull`、`status` |
| `mlverify code` | 一次訓練背後的程式碼快照 | `snapshot`、`verify`、`diff`、`export` |
| `mlverify artifact` | 其他群組所依賴的不可變產物機制 | `create`、`show`、`verify`、`lineage`、`authorize`、`status`、`clean` |
| `mlverify provenance` | 資料集變更會影響哪些 run，保存在衍生索引中（預設 SQLite，[可選用 PostgreSQL](docs/guides/POSTGRESQL_PROVENANCE.md)） | `rebuild`、`sync`、`ingest`、`impact`、`stale`、`explain`、`graph`、`verify-index` |
| `mlverify gc` | 磁碟盤點：列出大型檔案以及引用它們的紀錄，從不刪除 | `scan` |

所有選項與範例流程請見 [docs/reference/cli.md](docs/reference/cli.md)。

## 範圍

MLverify 不負責：

- **訓練模型。** 訓練命令在 `mlverify train run` 中原樣執行。
- **儀表板、超參數搜尋或 AutoML。**
- **提升排行榜分數。** MLverify 管理的是模型的選擇與紀錄，不會加快訓練或提交。
- **保管憑證。** Kaggle CLI、rclone 與資料庫連線都在 MLverify 之外設定。MLverify 只以命令、remote 或 service 名稱引用它們，從不讀取其中的機密。

## 在競賽中使用 MLverify

1. **只安裝一個版本。** 在執行命令的環境安裝一個發行版，例如 `pip install "mlverify==1.0.0rc2"`。訓練環境只有在訓練腳本經由 MLverify 的存取器或 `Session` 讀取資料時才需要 MLverify，此時必須是相同的 MINOR 版本；版本不同時，`mlverify train run` 會拒絕啟動該訓練環境。
2. **為競賽建立獨立的資料夾。** 典型的資料夾包含 `prepare.py`（將主辦單位的格式轉換為 `samples.jsonl`）、`train.py` 與 `predict.py`、MLverify 未內建官方計分器時的 `metrics.py`，以及記錄每個實際 id、命令與判決（包含失敗）的 `RUNBOOK.md`。若資料夾包含 plugin，其名稱必須是合法的 Python 模組名稱，例如 `my_contest`。
3. **依照上述流程進行**，每執行一個命令先讀取判決再進行下一步，或由 `mlverify next` 指出下一個命令。[`projects/rsna-knee/`](projects/rsna-knee/) 是一個實際競賽的資料夾，其 [RUNBOOK](projects/rsna-knee/RUNBOOK.md) 展示了這類紀錄的內容。它的程式碼以套件的舊名稱 import，只能搭配該競賽當時釘住的版本執行。

若在競賽進行期間同時開發 MLverify，請將競賽釘在某個 release tag 的 detached worktree 上；具體命令見 `.claude/skills/mlverify-release-and-environments`。

## 相關工具

MLverify 與下列工具搭配使用。

| 工具 | 用途 | MLverify 補充的部分 |
|---|---|---|
| MLflow、Weights & Biases | 記錄 run、指標與產物，並在儀表板上比較 | 判定一個 run 是否可以採用：預先登記的主張、獨立的驗證子集，以及每次開啟都留下紀錄的封存 holdout |
| DVC | 版本控制資料與 pipeline | 稽核切分本身（近重複、測試重疊），將其凍結為只寫一次的計畫，並記錄訓練實際讀取的內容 |
| Kaggle CLI | 上傳與列出提交 | 將每一次提交對應到背後的 run 與權重，把關配額與截止時間，並維護一份在決選時鎖定的只增不改台帳 |
| Claude Code 競賽 plugin | 讓 agent 的競賽工作保持有序的 skill、命令與檢查：防洩漏的切分、與 baseline 做成對檢定的實驗台帳、由工具而非 agent 寫入的分數、提交次數限制、CV 與排行榜不一致時的警示 | 在候選量測之前登記、附帶通過門檻的主張；每次開啟都必須說明理由並在決選時計入的封存 holdout；顯示訓練讀取了哪些子集的收據；資料重新釋出後失效的 run |

## 背景

MLverify 源自 2026 年 AIdea 海洋廢棄物偵測競賽的賽後檢討。團隊的驗證集對 public 排行榜的預測相當準確，但它與 private 排行榜的關係從未被估計，最終配方中最有疑慮的組件也從未在該驗證集之外測試。private 分數下降了 0.0108，在最後一次 public 快照與最終排行榜之間能夠比對的 16 支領先隊伍中，這是最大的跌幅。最初的規則針對這些失誤而設計，之後的 RSNA 競賽又增加了更多規則。

MLverify 已用於兩場競賽：

- **AIdea 海洋廢棄物偵測（2026）。** MLverify 的設計來源。[賽後報告](docs/postmortems/2026-08-aidea-marine-debris-detection.md)從頭重建提交台帳，逐一對照十九條實驗線與其預先登記，最後提出的設計成為上述各命令群組的基礎。
- **RSNA 膝關節異常偵測（Kaggle，2026）。** DICOM 多序列 study、12 個標籤的 macro AUC，以及離線 notebook 推論。MLverify 當時名為 vcp，一直使用到競賽最後一天。[`projects/rsna-knee/`](projects/rsna-knee/) 是實際範例，其 [RUNBOOK](projects/rsna-knee/RUNBOOK.md) 記錄了本機 baseline 的實際 id、命令與判決，包含失敗的部分。[賽後報告](docs/postmortems/2026-10-rsna-knee-abnormality-detection.md)說明了記錄了哪些內容、紀錄在哪裡中斷，以及因此修正了哪些缺陷。

## 專案狀態

MLverify 目前為 `1.0.0rc2`，即 1.0.0 的第二個候選版本。各版本的變更請見 [CHANGELOG.md](CHANGELOG.md)。

### 穩定性

自 1.0.0 起，產物與台帳的格式、`VERDICT` 欄位、`reason=` 字詞、exit code 類別與公開的 Python API 皆維持穩定，變更任何一項都需要 MAJOR 版本。公開的 Python API 是訓練腳本與 plugin 會 import 的部分：`Session` 與資料存取器、`ArtifactWriter`，以及 `--plugin` 模組呼叫的 `register_*` 函式，完整清單見 [docs/reference/python-api.md](docs/reference/python-api.md)。MINOR 版本可以新增欄位、事件、命令、`reason=` 字詞與 Python 名稱，也可以新增對捷徑的拒絕，每一種拒絕各有新的 `reason=` 字詞。較舊的 MLverify 可能無法讀取較新版本寫入的紀錄。

### 從 vcp 遷移

MLverify 在 0.18.0 以前名為 vcp。改名不搬移任何資料：vcp 寫入的紀錄照原樣讀取。

- 環境變數改為 `MLVERIFY_*`。若設定了舊的 `VCP_*` 而沒有對應的新名稱，讀取它的命令會停止並提示。
- 預設資料根目錄改為 `~/mlverify-data`（Windows 為 `C:/mlverify-data`）。既有的 `vcp-data` 目錄不會被自動沿用。
- 訓練環境需安裝 `mlverify` 以取代 `vcp`。`train run` 只將 `MLVERIFY_*` 名稱傳給訓練命令，因此自行讀取 `VCP_SEED` 或其他 `VCP_*` 名稱的訓練腳本必須更新；這一點沒有命令能夠代為檢查。
- Claude Code plugin 現在是 `mlverify@mlverify`。

完整清單見變更紀錄的 1.0.0rc1 條目。

### 路線圖

1.0 之後：供 notebook 使用的 Python API、能從以單一大型陣列儲存的資料集中讀取指定列的存取器，以及一條端到端的合成 plugin 流程。2.0：表格與文字資料，以及 K-fold 與時序切分。

## 文件

`docs/` 底下的文件大多為繁體中文。程式碼、CLI 說明、英文 README、[AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) 與 [CONTRIBUTING.md](CONTRIBUTING.md) 為英文。

| 文件 | 內容 |
|---|---|
| [docs/guides/MLVERIFY_VISUAL_GUIDE.md](docs/guides/MLVERIFY_VISUAL_GUIDE.md) | 六張圖：分層架構、生命週期、證據的位置、如何讀判決、各方的分工、第一次執行 |
| [docs/reference/cli.md](docs/reference/cli.md) | 所有命令、選項與範例流程 |
| [docs/guides/AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) | 十個 agent skill、各自的適用時機，以及如何委派一場競賽 |
| [docs/guides/DATASET_EVOLUTION_PROVENANCE.md](docs/guides/DATASET_EVOLUTION_PROVENANCE.md) | 主辦單位變更資料時的處理方式 |
| [docs/guides/POSTGRESQL_PROVENANCE.md](docs/guides/POSTGRESQL_PROVENANCE.md) · [docs/benchmarks/](docs/benchmarks/) | 選用的 PostgreSQL 索引：操作方式，以及其維護策略背後的量測 |
| [docs/postmortems/](docs/postmortems/) | 兩份競賽賽後報告：海洋廢棄物（設計的起點）與 RSNA 膝關節（以 MLverify 完成的一整場競賽） |
| [docs/superpowers/specs/](docs/superpowers/specs/) | 各命令群組與跨群組規則的設計文件 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 開發環境設定、測試把關的規則，以及如何提交變更 |

## 參與貢獻

歡迎提出 issue 與 pull request。開發環境設定與審查慣例見 [CONTRIBUTING.md](CONTRIBUTING.md)。參與本專案即表示同意遵守[行為準則](CODE_OF_CONDUCT.md)。安全性問題請依 [SECURITY.md](SECURITY.md) 回報。

## 授權

MIT，見 [LICENSE](LICENSE)。
