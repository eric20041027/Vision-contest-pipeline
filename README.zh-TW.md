<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/zh-TW/hero-dark.svg">
    <img src="docs/assets/readme/zh-TW/hero.svg" width="100%" alt="MLverify。你的 agent 負責訓練，哪個分數算數，由 MLverify 決定。給影像辨識比賽用，有沒有 agent 都能用。範例裡，agent 回報候選在兩個驗證子集都贏了，mlverify eval judge 卻判 verdict=FAIL，因為兩個進步幅度都沒過預登記的門檻。">
  </picture>
</p>

[![CI](https://github.com/eric20041027/Vision-contest-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/eric20041027/Vision-contest-pipeline/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/mlverify.svg)](https://pypi.org/project/mlverify/)
[![Python versions](https://img.shields.io/pypi/pyversions/mlverify.svg)](https://pypi.org/project/mlverify/)
[![Tests 4333](https://img.shields.io/badge/tests-4333%20passed-success.svg)](CONTRIBUTING.md)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

[English](README.md) · **繁體中文**

**你的 agent 負責訓練，哪個分數算數，由 MLverify 決定。**

MLverify 是一個命令列工具，給在 Kaggle、AIdea 這類平台打影像辨識比賽的人用。你的 coding agent（Claude Code、Codex 或其他）照樣用 PyTorch、Ultralytics 或任何框架訓練，訓練周邊的步驟交給 MLverify：檢查和切分資料、量測模型、決定該相信哪一個模型、提交、備份。沒有 agent 也一樣能用，命令改由你自己下。

放著不管的話，agent 可能會一直量到候選贏為止、偷看 holdout，或拿最後看到的那個分數來報。MLverify 不靠 agent 自己小心。看得到的捷徑，命令直接拒絕：候選的預測已經量過（不論用它自己的或別的 run id）才寫的主張、換個種子重判、沒有理由就打開的封存子集、沒有通過判決就 stage 的候選。主張寫下之後，同一份預測換個 run id 量過，或量過的預測檔被換成別的內容，那條主張就判無效。擋不了的，就留下紀錄：每一次判決、每一次打開 holdout、每一個被換掉的檔、每一次上傳，都留在之後讀得到的台帳裡。算數的分數來自這些台帳，而不是 agent 記得的那一個。

## 你會得到什麼

- **為 agent 操作而設計。** 每個命令都以一行機器可讀的 `VERDICT` 和一個 exit code 收尾，而且從不停下來發問。`mlverify next` 讀完一場比賽的紀錄，印出下一個合法的指令。十個 skill（也做成了 Claude Code plugin）在 agent 開工前就把規則教給它。
- **先寫主張，再量測。** 新模型量測之前，由你或 agent 先寫下它要贏過什麼。`mlverify eval judge` 只在它於兩個獨立的驗證子集都過了門檻時才准它進來（兩個是預設值），每一次判決都留在紀錄裡。
- **封存的 holdout。** 切分計畫只寫一次。透過 MLverify 讀封存的 holdout 要寫理由、會留紀錄，打開過幾次在決選時看得到。
- **訓練讀了什麼有收據。** 訓練經由 MLverify 讀資料時，會留下收據，寫明它碰了哪些子集；每一次 `mlverify train run` 也會替當時跑的程式碼做快照，還沒 commit 的修改也算在內。「這個模型沒看過 holdout」因此可以查核。
- **資料改版的影響。** 主辦方重新釋出資料時，`mlverify data diff` 和 `mlverify provenance stale` 標出哪些 run 因此失效。
- **切分之前先查洩漏。** `mlverify data audit` 找出近重複的影像，以及訓練資料和測試資料的重疊。
- **提交台帳。** 經由 MLverify 上傳的每一發都綁著背後的權重。配額和截止時間由命令把關，最終選擇會上鎖。
- **備份可以驗證。** 備份清單從一個結果反向產生，並逐檔驗證。

MLverify 目前處理的是影像資料。表格和文字資料排在 2.0，見[現在內建的](#現在內建的)。

## 目錄

- [兩分鐘試用](#兩分鐘試用)
- [搭配 coding agent 使用](#搭配-coding-agent-使用)
- [MLverify 為什麼存在](#mlverify-為什麼存在)
- [它怎麼運作](#它怎麼運作)
- [命令群](#命令群)
- [現在內建的](#現在內建的)
- [MLverify 不做的事](#mlverify-不做的事)
- [用在真實比賽](#用在真實比賽)
- [和其他工具的差別](#和其他工具的差別)
- [用在哪些比賽](#用在哪些比賽)
- [現況與路線圖](#現況與路線圖)
- [文件](#文件)

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/zh-TW/section-01-see-it-dark.svg">
    <img src="docs/assets/readme/zh-TW/section-01-see-it.svg" width="100%" alt="01 實際跑一次。看起來比較好，還不夠：t=1.46 低於 2.0，判決是 FAIL。">
  </picture>
</p>

## 兩分鐘試用

需要 Python 3.11 以上。

```bash
pip install mlverify
curl -LO https://raw.githubusercontent.com/eric20041027/Vision-contest-pipeline/v1.0.0rc1/examples/quickstart.py
python quickstart.py
```

在 Windows PowerShell 裡，把 `curl` 打成 `curl.exe`。腳本透過執行它的那個 Python 呼叫 MLverify，所以要用你剛才安裝進去的那個 Python 來跑；用虛擬環境也一樣。

這個腳本不會再下載別的東西，大約一到兩分鐘跑完。它在暫存目錄產生一份 240 張合成影像的資料集，然後跑一場小型比賽的前半段，從原始影像一路到候選通過：

1. 匯入、驗證、切分資料。
2. 記下兩個假模型的預測，一個是 baseline，一個是候選。
3. 量測 baseline。
4. **預登記**一條主張：「候選的 accuracy 贏過 baseline」。
5. 量測候選，然後**判決**這條主張。
6. 包一次訓練，刪掉專案目錄，再驗證那次訓練留下的程式碼快照。
7. 問 `mlverify next` 這場比賽走到哪裡了。

各步驟會印出它們的 `VERDICT`。下面幾行取自實際輸出：

```text
VERDICT cmd=data.split status=OK dataset=demo plan=fixed-v1 train=120 valA=60 valB=60 seed=42
VERDICT cmd=eval.preregister status=OK dataset=demo prereg=p1 candidate=candidate baseline=baseline metric=accuracy subsets=valA,valB …
valA  baseline=0.6833333333333333 candidate=0.8833333333333333 delta=0.19999999999999996 t=2.98
valB  baseline=0.6833333333333333 candidate=0.9333333333333333 delta=0.25 t=4.01
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=PASS bases_positive=2 provenance=declared
VERDICT cmd=code.verify status=OK id=code-… files=1 kept=1
```

第二行的主張在量測候選之前就寫下來了。第五行的 `verdict=PASS` 才是讓候選通過的東西。

### 再讓它失敗一次

打開 `quickstart.py`，把 `CANDIDATE_ACCURACY` 從 `0.93` 降到 `0.80`，再跑一次：

```text
valA  baseline=0.6833333333333333 candidate=0.7333333333333333 delta=0.04999999999999993 t=0.60
valB  baseline=0.6833333333333333 candidate=0.8 delta=0.1166666666666667 t=1.46
reason: bases_positive 0 < 2
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=FAIL bases_positive=0 provenance=declared
```

候選在兩個子集上的分數都還是比較高，判決卻是 `FAIL`。兩個子集都沒過預登記的門檻（t ≥ 2.0），這個差距有可能只是雜訊。只是看起來比較好的模型進不來。MLverify 整個工具就是圍繞這件事設計的。

### 從 clone 下來的 repo 跑

想讀程式碼或改程式碼的話，從 checkout 跑同一個腳本。這條路需要 [uv](https://docs.astral.sh/uv/)；你沒有 repo 開發用的 Python 3.12 時，uv 會自己裝。

```bash
git clone https://github.com/eric20041027/Vision-contest-pipeline && cd Vision-contest-pipeline
uv sync
uv run python examples/quickstart.py
```

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/zh-TW/section-02-agent-dark.svg">
    <img src="docs/assets/readme/zh-TW/section-02-agent.svg" width="100%" alt="02 搭配 agent。agent 問下一步是什麼：mlverify next 回答 step=claim。">
  </picture>
</p>

## 搭配 coding agent 使用

agent 透過命令操作 MLverify：下一個命令，讀 `VERDICT` 那一行和 exit code，永遠不會遇到要它回答的提問。

agent 不知道下一步要做什麼時，就問：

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

這是 quickstart 的最後一步，`next:` 那一行有截短。demo 的訓練 run `trained` 還沒有主張，所以下一個合法的步驟是先寫一條，在任何東西量測它之前。`next` 除了命令紀錄，什麼都不寫。

十個 skill 把規則教給 agent，agent 就不用猜。例如 agent 會學到不在量完之後才預登記、不隨手打開 holdout、不把判決是 `FAIL` 的候選 stage 上去。它們做成了 Claude Code plugin：

```bash
claude plugin marketplace add eric20041027/Vision-contest-pipeline
claude plugin install mlverify@mlverify
```

之後在任何專案都用 `/mlverify:<skill>` 呼叫，session 一開始先用 `/mlverify:mlverify-orientation`。agent 也需要工具本身，所以要在它下命令的那個環境裝 `mlverify`。在這個 repo 裡，同一組 skill 放在 `.claude/skills/`（Claude Code）和 `.agents/skills/`（Codex）。本機的 checkout 也可以當 marketplace（`claude plugin marketplace add C:/path/to/Vision-contest-pipeline`）；plugin 裝進去的是一份複本，`git pull` 之後要再 `claude plugin update mlverify@mlverify` 並重開。

[docs/guides/AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md)（英文）列出每個 skill、它的觸發時機、它擋掉 agent 的哪種錯，以及委派整場比賽用的 prompt。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/zh-TW/section-03-why-dark.svg">
    <img src="docs/assets/readme/zh-TW/section-03-why.svg" width="100%" alt="03 為什麼。每條規則都來自一次真實的失誤：private 分數掉了 0.0108。">
  </picture>
</p>

## MLverify 為什麼存在

MLverify 來自一份賽後報告。在 2026 AIdea 海洋廢棄物偵測比賽裡，我們的驗證集對 public 榜預測得很準。它和 private 榜的關係卻從來沒有估計過，最終配方裡最可疑的那個組件也從來沒有在這份驗證集之外檢查過。private 榜的分數掉了 0.0108，在最後一次 public 快照與最終榜能對上的 16 支前段隊伍裡，是最大的跌幅。

最早的規則，回答的是那次沒抓到的失誤；後面提到的 RSNA 比賽又加了一些。命令會拒絕，或紀錄會留下發生過的事，結果就不必靠誰記得要小心，不管下命令的是人還是 agent。

| 出什麼錯 | MLverify 怎麼處理 |
|---|---|
| **洩漏。** 驗證分數很好看，private 榜一開就垮。近重複的影像跨在切分兩邊、測試影像和訓練資料重疊，或 holdout 被偷看了。 | `mlverify data audit` 在切分之前標出近重複和測試重疊。切分計畫寫一次就不再改。holdout 是封存的：透過 MLverify 打開要寫理由、會留紀錄，決選時也會算進開啟次數。 |
| **一廂情願的選模。** 候選會「贏」，是因為一直量到它贏為止。 | 主張在量測候選之前就寫下來。`mlverify eval judge` 只在候選贏過主張要求數量的獨立驗證子集時才准它進來。每一次判決都會附加進台帳，同一批讀數也不能換個種子重判，所以第五個候選才通過的話，前面失敗的四個也都看得到。融合的成員也用同樣的方式逐一審。 |
| **提交亂掉。** 第 37 發是哪個模型？配額還剩幾發？最後選了哪兩發？ | 每一發都從一組 run 配對 stage 出來，用權重的 hash 辨認身分。過了截止時間的提交、沒通過判決的候選，stage 都會拒絕。主張失敗、或量過卻沒判的 run，也不能改用 baseline 的身分 stage；baseline 與 probe 都要寫理由，理由會留在台帳裡。上傳會扣配額，全部寫進只增不改的台帳。`mlverify submit final` 依封存子集的讀數決選，然後把台帳鎖起來。 |
| **證據散掉。** 一週後沒有人重建得出那個分數。隊友或 agent 接手時，看不出什麼是用什麼訓練的。 | 每個命令都把證據留在磁碟上。備份清單從一個結果反向產生，並逐份驗證副本。主辦方改了資料時，`mlverify provenance stale` 標出哪些 run 因此失效。 |

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/zh-TW/section-04-how-dark.svg">
    <img src="docs/assets/readme/zh-TW/section-04-how.svg" width="100%" alt="04 怎麼運作。每個命令都以判決收尾：OK、WARN、FAIL 或 ABORT。">
  </picture>
</p>

## 它怎麼運作

### 每個命令都以判決收尾

```text
VERDICT cmd=eval.judge status=OK dataset=demo prereg=p1 verdict=PASS bases_positive=2 provenance=declared
```

| `status` | Exit code | 意思 |
|---|---|---|
| `OK` | 0 | 命令做完了。 |
| `WARN` | 0 | 命令做完了，但有東西需要你看一下。 |
| `FAIL` | 1 | 有一項檢查沒過、MLverify 拒絕了這個要求，或指定的 run、主張、檔案、資料集不存在（`not_found:`）。 |
| `ABORT` | 2 | 命令沒辦法做它的工作：等鎖逾時、磁碟快滿、缺少 plugin 或切分 plan、沒登記過的名字（指標、匯入器）、跟資料集對不上的切分 plan、錨點讀數重現不出來、預期外的例外。`data split` 有兩種拒絕也落在這裡：plan id 已經被用過，以及用從沒跑過的稽核來分組。 |

命令從不發問。加上 `--json` 時，結果進 stdout、判決進 stderr，腳本和 agent 兩邊都讀得到。命令或選項打錯時，還沒有任何命令開始跑就被拒絕：照樣印出用法錯誤、exit code 是 2，最後一樣有一行 `VERDICT`（`cmd=usage status=ABORT`）。

### 紀錄只寫一次，或只增不改

- **只寫一次。** 切分計畫、預登記、融合配方、備份清單寫下去就不再編輯。要改就換一個新的 id，舊的證據因此永遠是它原本的意思。
- **只增不改。** 讀數、判決、提交這三種台帳，MLverify 只會往後附加。
- **訓練讀了什麼、跑的是哪份程式碼。** 訓練迴圈經由 MLverify 的存取器讀資料時，會留下一張收據，寫明它碰了哪些子集。每一次 `train run` 都替它用到的原始碼做快照；訓練腳本用了 MLverify 的 `Session` 時，還會留下程序實際 import 了哪些模組的追蹤。只是匯入預測的 run（例如 quickstart 判決的那兩個）標成 `provenance=declared`：它的訓練過程只是聲明，沒有憑據。
- **benchmark 證明過什麼。** `mlverify artifact authorize` 把它記下來，正式 job 的資料、ids、程式碼、batch 或模型只要有一項不同就會被拒絕。

### 步驟有固定的順序

```mermaid
flowchart TD
    A["檢查資料<br/>mlverify data import · validate · audit"] --> B["切分一次<br/>mlverify data split：train、valA、valB、封存的 holdout"]
    B --> C["用你自己的命令訓練<br/>mlverify train run -- python train.py"]
    C --> D["量測 baseline<br/>mlverify eval ingest · measure · anchor"]
    D --> E["先寫主張，再量測<br/>mlverify eval preregister → measure → judge"]
    E -- "verdict=PASS" --> F["提交<br/>mlverify submit stage · verify · upload"]
    E -- "FAIL" --> C
    F --> G["決定最終提交<br/>mlverify eval measure --unseal → mlverify submit final"]
    G --> H["備份證據<br/>mlverify backup manifest · push · verify"]
    A -. "主辦方改了資料" .-> I["找出要重做的<br/>mlverify data diff → mlverify provenance ingest · stale"]
    I -.-> C
```

`mlverify next` 用七道關卡檢查一場比賽：

1. 稽核要在用到它分組結果的切分之前。
2. 先有 baseline 的讀數，才有候選。
3. 主張要在候選的第一次量測之前。
4. 先有 `verdict=PASS`，候選才能 stage。
5. stage 和 verify 要在任何上傳之前。
6. 先有一次真實的上傳，才能用封存子集決選。
7. 先有真實的結果，才有它的備份清單。

第 1、3、4、6、7 關由命令本身把關，違反就拒絕；上傳也一定要先 stage。第 2 關和第 5 關的 verify 是 `next` 建議的順序。

融合走同一套做法。`mlverify fuse` 記下配方，每個成員都要通過自己那條「有它」對「沒有它」的主張。包含所有分支的完整流程在[視覺導覽](docs/guides/MLVERIFY_VISUAL_GUIDE.md)。

## 命令群

每個命令群負責比賽的一部分，可以只採用其中一個。

| 命令群 | 負責 | 主要命令 |
|---|---|---|
| `mlverify next` | 讀完一場比賽的所有紀錄，印出下一個合法的指令；除了命令紀錄什麼都不寫。 | `next` |
| `mlverify data` | 資料卡、正規列、切分計畫、進場稽核、解碼快取、資料集差異 | `import`、`validate`、`split`、`audit`、`export`、`materialize`、`diff` |
| `mlverify eval` | 讀數、護欄、預登記、判決 | `ingest`、`measure`、`anchor`、`sigma`、`preregister`、`judge`、`status`、`report` |
| `mlverify fuse` | 融合配方和成員的審核 | `recipe`、`build`、`ablate` |
| `mlverify train` | 包在任何訓練命令外面，記下它讀了什麼、產出什麼 | `run`、`upload`、`status` |
| `mlverify submit` | 配額、截止、候選身分、決選、上鎖 | `init`、`stage`、`verify`、`upload`、`record`、`sync`、`final`、`select`、`status` |
| `mlverify backup` | 從結果反向產生證據清單，分層推送和驗證 | `manifest`、`push`、`verify`、`pull`、`status` |
| `mlverify code` | 每個 run 背後的程式碼快照 | `snapshot`、`verify`、`diff`、`export` |
| `mlverify artifact` | 其他命令群共用的不可變產物機制 | `create`、`show`、`verify`、`lineage`、`authorize`、`status`、`clean` |
| `mlverify provenance` | 資料改版會影響哪些 run，存在一份衍生索引裡（預設 SQLite，[PostgreSQL 可選](docs/guides/POSTGRESQL_PROVENANCE.md)） | `rebuild`、`sync`、`ingest`、`impact`、`stale`、`explain`、`graph`、`verify-index` |
| `mlverify gc` | 磁碟盤點，列出大型檔案和誰引用它。只列不刪。 | `scan` |

每個選項和範例流程都在 [docs/reference/cli.md](docs/reference/cli.md)。

## 現在內建的

MLverify 處理的是影像比賽。名字是通用的，資料模型還不是：每一列資料至少要有一張影像，每張資料卡都要有影像根目錄。表格和文字資料、K-fold 和時序切分排在 2.0，因為它們要改資料集的 schema。

| 軸 | 內建 |
|---|---|
| 任務 | 分類、多標籤、迴歸、偵測、分割 |
| 匯入器 | 影像資料夾、影像 + CSV、CSV 框、COCO、YOLO、DICOM（多序列 study）、JSONL |
| 匯出器 | COCO、YOLO |
| 指標 | accuracy、macro AUC、macro F1、log loss、COCO mAP、mIoU、Dice、RMSE、MAE |
| 融合器 | WBF、mean、rank mean |

COCO mAP、mIoU 和 Dice 需要 `eval` 這組額外相依，DICOM 匯入器需要 `dicom`：`pip install "mlverify[eval,dicom]"`。

新的任務、格式和指標都是往上加的。十二個軸（任務、匯入器、匯出器、解碼器、切分策略、稽核、轉換器、指標、σ_p 方法、融合器、輸出格式、平台）都是登記表，多一種形態就多一個登記項，schema 和 CLI 都不用動。

比賽專屬的指標、轉換器、融合器和輸出格式放在你自己的比賽資料夾，用 `--plugin <模組>` 載入，比賽專屬的程式碼因此不進 MLverify 本身。MLverify 先照 Python 的方式匯入這個模組，Python 找不到時，再到你下命令的資料夾找一次。所以要在放模組的資料夾下命令；`projects.my_contest.metrics` 這種帶點的名字，就在 `projects` 所在的那一層下命令。

## MLverify 不做的事

- **訓練模型。** 你的訓練命令（或你的 agent 的）原封不動地在 `mlverify train run` 裡面跑。
- **儀表板、超參數 sweep、AutoML。**
- **幫你衝排行榜。** MLverify 讓你比較難騙到自己，它不會讓你提交得更快。
- **保管憑證。** Kaggle CLI、rclone 和資料庫連線都在 MLverify 之外設定。MLverify 只用命令、remote 或 service 的名稱指到它們，從不讀它們的憑證或金鑰。

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/readme/zh-TW/section-05-use-dark.svg">
    <img src="docs/assets/readme/zh-TW/section-05-use.svg" width="100%" alt="05 用在真實比賽。訓練的程式還是你自己的：mlverify train run -- python train.py。">
  </picture>
</p>

## 用在真實比賽

1. **只裝一個版本。** 在你下命令的那個環境裝一個發行版，例如 `pip install "mlverify==1.0.0rc1"`；只需要命令本身的話，`uv tool install` 也可以。訓練環境只有在訓練腳本經由 MLverify 的存取器或 `Session` 讀資料時才需要 MLverify，而且這時要是同一個 MINOR 版：訓練 venv 裝的是別的 MINOR 時，`mlverify train run` 會拒絕開始。
2. **給比賽一個自己的資料夾。** 通常會有 `prepare.py`（主辦方格式轉成 `samples.jsonl`）、`train.py` 和 `predict.py`、MLverify 沒有內建官方計分器時的 `metrics.py`，以及一份 `RUNBOOK.md`，記下每個真實的 id、命令和判決，失敗的也留著。資料夾裡有 plugin 的話，名稱必須是合法的 Python 模組名，例如 `my_contest`。
3. **照上面那張圖走**，每個命令先讀判決再下一個，或讓 `mlverify next` 告訴你下一個命令。[`projects/rsna-knee/`](projects/rsna-knee/) 是一個真實比賽的資料夾，它的 [RUNBOOK](projects/rsna-knee/RUNBOOK.md) 可以看到這種紀錄實際的樣子。它的程式碼 import 的是這個套件當時的名字，請當成紀錄來讀：要執行得用那場比賽釘住的那一版。

如果比賽進行中你也在開發 MLverify 本身，改成把比賽釘在某個 release tag 的 detached worktree 上；確切的命令在 `.claude/skills/mlverify-release-and-environments`。

## 和其他工具的差別

MLverify 和你已經在用的工具並排使用，而不是取代它們。

| 工具 | 它做什麼 | MLverify 多給你什麼 |
|---|---|---|
| MLflow、Weights & Biases | 記錄 run、指標和產物，在儀表板上比較 | 判定一個 run 能不能通過：預登記的主張、獨立的驗證子集、每次打開都留紀錄的封存 holdout |
| DVC | 版控資料和 pipeline | 稽核切分本身（近重複、測試重疊），把它凍結成只寫一次的計畫，並記下訓練實際讀了什麼 |
| Kaggle CLI | 上傳和列出提交 | 把每一發綁回背後的 run 和權重，把關配額和截止時間，台帳只增不改，決選時上鎖 |
| Claude Code 比賽 plugin | 讓 agent 打比賽時有條理的 skill、命令和檢查：防洩漏的切分、會和 baseline 做成對檢定的實驗台帳、由工具而不是 agent 寫入的分數、提交次數限制、CV 和排行榜不一致時的警報 | 在量測候選之前寫下、帶通過門檻的主張；每次打開都要寫理由、決選時會算進去的封存 holdout；證明訓練讀了哪些子集的收據；資料重新釋出後失效的 run |

## 用在哪些比賽

- **2026 AIdea 海洋廢棄物偵測。** MLverify 就是根據這場比賽設計的。[賽後報告](docs/postmortems/2026-08-aidea-marine-debris-detection.md)從頭重建我們的提交台帳，逐條對照十九條實驗線的預登記，最後一章的設計藍圖就是上面這些命令群的來源。
- **RSNA 膝關節異常偵測（Kaggle，2026）。** DICOM 多序列 study、12 個標籤的 macro AUC、離線 notebook 推論。MLverify 當時還叫 vcp，一路用到比賽最後一天。[`projects/rsna-knee/`](projects/rsna-knee/) 是實際案例，它的 [RUNBOOK](projects/rsna-knee/RUNBOOK.md) 記下本機基準的真實 id、命令和判決，失敗的也留著。[賽後報告](docs/postmortems/2026-10-rsna-knee-abnormality-detection.md)寫了記到了什麼、紀錄在哪裡斷掉，以及因此修掉了哪些缺陷。

## 現況與路線圖

MLverify 目前是 `1.0.0rc1`，也就是 1.0.0 的候選版。每一版改了什麼都寫在 [CHANGELOG.md](CHANGELOG.md)。

- **1.0.0。** 從 1.0.0 起，產物和台帳的格式、`VERDICT` 欄位、`reason=` 字彙、exit code 的類別和公開的 Python API 都是對外的承諾，要改就是 MAJOR 版。Python API 指訓練腳本與插件會 import 的東西：`Session` 與資料存取器、`ArtifactWriter`、`--plugin` 模組呼叫的 `register_*`，逐一列在 [docs/reference/python-api.md](docs/reference/python-api.md)。MINOR 版可以新增欄位、事件、命令、`reason=` 字和 Python 名稱，也可以新增擋捷徑的拒絕，每一種各帶新的 `reason=` 字。舊版的 MLverify 讀到新版寫的紀錄，仍然可能讀不了。
- **從 vcp 升上來。** MLverify 到 0.18.0 為止叫 vcp。改名不搬動任何東西：vcp 寫下的紀錄照原樣讀。環境變數改成 `MLVERIFY_*`；設了舊的 `VCP_*`、卻沒有對應的新名字時，會讀到它的命令會停下來並提示要改成什麼。預設的資料根目錄改成 `~/mlverify-data`（Windows 是 `C:/mlverify-data`），舊的 `vcp-data` 目錄不會被默默沿用。訓練環境裡要把 `vcp` 換成 `mlverify`。`train run` 只把 `MLVERIFY_*` 名字交給訓練命令，訓練腳本自己讀 `VCP_SEED` 或其他 `VCP_*` 名字的，要改讀新名字；這沒有命令能替你檢查。Claude Code plugin 現在是 `mlverify@mlverify`。完整清單在 changelog 的 1.0.0rc1 條目。
- **1.0 之後。** 給 notebook 用的 Python API、一個能從單一大陣列形式的資料集裡讀取指定列的存取器、一條合成 plugin 的端到端流程；2.0 再加表格和文字資料，以及 K-fold 和時序切分。

## 文件

`docs/` 底下的文件大多是繁體中文。程式碼、CLI help、英文 README、[AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) 和 [CONTRIBUTING.md](CONTRIBUTING.md) 是英文。

| 位置 | 內容 |
|---|---|
| [docs/guides/MLVERIFY_VISUAL_GUIDE.md](docs/guides/MLVERIFY_VISUAL_GUIDE.md) | 六張圖：分層架構、完整生命週期、證據位置、怎麼讀 VERDICT、人和 agent 的分工、第一次跑通 |
| [docs/reference/cli.md](docs/reference/cli.md) | 每個命令、每個選項和範例流程 |
| [docs/guides/AGENT_SKILLS.md](docs/guides/AGENT_SKILLS.md) | 十個 agent skill、各自的觸發時機、怎麼委派一場比賽 |
| [docs/guides/DATASET_EVOLUTION_PROVENANCE.md](docs/guides/DATASET_EVOLUTION_PROVENANCE.md) | 主辦方改了資料時怎麼辦 |
| [docs/guides/POSTGRESQL_PROVENANCE.md](docs/guides/POSTGRESQL_PROVENANCE.md) · [docs/benchmarks/](docs/benchmarks/) | 可選的 PostgreSQL 索引：怎麼跑，以及它的維護策略背後的量測 |
| [docs/postmortems/](docs/postmortems/) | 兩份賽後報告：海洋廢棄物（設計的起點）和 RSNA 膝關節（用這個工具跑完的一整場比賽） |
| [docs/superpowers/specs/](docs/superpowers/specs/) | 各命令群和跨層規則的設計文件 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 開發環境、測試把關的規則、怎麼送出變更 |

## 參與

歡迎開 issue 和 pull request。開發環境和審查的慣例寫在 [CONTRIBUTING.md](CONTRIBUTING.md)。參與即表示同意[行為準則](CODE_OF_CONDUCT.md)。安全性問題請依 [SECURITY.md](SECURITY.md) 回報。

## 授權

MIT，見 [LICENSE](LICENSE)。
