---
name: mlverify-provenance-graph
description: Use when someone wants to see, draw, export or share the provenance or lineage graph of a mlverify contest folder — 「畫 provenance 圖」「這個比賽的 lineage 長怎樣」「給我看哪些 run 壞了 / 過期」, a picture for a review, handover or slides — or when a `mlverify provenance graph` VERDICT, WARN or FAIL needs explaining.
---

# 畫比賽的 provenance 圖

## 先記住
- 圖畫的是**索引**：`mlverify provenance graph` 只讀這個 checkout 的索引 `<data_root>/indexes/provenance-<configs root id>.sqlite3`（0.13.0 起每個 checkout 一份；或 `--backend postgresql --pg-service S`），只寫 `--out` 一個檔。檔頭與 VERDICT 的 `hash=` 對得回 `rebuild` / `sync` 印的 `hash=`。
- 要 mlverify ≥ 0.9.0（`uv run mlverify provenance graph --help` 有這個命令）。比賽的 venv 釘在舊 tag 時，從 mlverify 的 checkout 執行並用 `--data-root` / `--configs-root` 指過去；不要為了畫圖改比賽的 venv。
- 不自己寫腳本讀 SQLite 畫圖；圖不寫進 data root（FAIL `out_in_data_root:`）。
- 0.18.0 起圖裡多三種 artifact kind：`code_snapshot`（程式碼快照）、`code_trace`（import 追蹤）、`authorization`（benchmark 綁正式 job）。overview 把每種併成一個帶計數的節點，`full` 逐個畫；它們的邊來自既有的 `inputs`（trace 的 input 是快照，授權的 `basis` input 是 benchmark 產物）加幾條新的：run 依據 → 授權（`PRODUCED_BY`，`input: basis`）、kernel 的快照 → submission（`CONSUMED_BY`）；run 經自己的 `evidence` 清單連到快照、trace、授權。
- run entity 多一個屬性 `code_grade`（`traced` / `snapshot` / `commit`）。**`declared` 的 run 沒有這個鍵**——缺席就是 `declared`（舊 run、沒有任何程式碼紀錄），不要把「沒有」讀成壞掉，也不要自己補 `declared`；讀的人用 `.get("code_grade", "declared")`。圖不畫這個等級；要看某個 run 的等級用 `mlverify train status --run R` 或 `mlverify eval status` 的 `code=`。升到 0.18.0 之後索引要 `rebuild` 一次（`sync` 把新增的 `code_grade` 當成既有 entity 被改寫而拒絕）。

## 步驟
1. **找 root**：比賽 repo 的 `ENVIRONMENT.md` / `AGENTS.md` 寫的 `MLVERIFY_DATA_ROOT`、`MLVERIFY_CONFIGS_ROOT`；沒寫才用 `<repo>/mlverify-data`、`<repo>/configs`。每個命令都帶 `--data-root` / `--configs-root`。
2. **索引能不動就不動**：
   - 在，而且沒有比它新的紀錄 → 直接畫。換了 mlverify 版本通常不是 rebuild 的理由，真不相容時 graph 會 FAIL 並叫你 rebuild；例外是升到 0.13.0：索引改成每個 checkout 一份、檔名綁 configs root，`--configs-root` 指到沒建過索引的 root 或 checkout 搬過都是 `not_found:`，`rebuild` 一次。`root_mismatch:` 在 SQLite 是 data root 換了路徑（或檔案被手動複製），在 PostgreSQL 是 `--pg-service` 的 database 放著別的 checkout 或 0.13.0 以前建的索引。
   - `runs/`、`measure/`、`artifacts/`、`submit/` 有檔案比索引新（[reference.md](reference.md) 有一行檢查）→ `mlverify provenance sync`（只收新增；看到刪改會 fail closed，再改 `rebuild`）。
   - 不在 → `mlverify provenance rebuild`。
   - `rebuild`、`sync`、`status`、`verify-index` 都重算每個 canonical 檔的 sha（RSNA 規模約 3 分鐘）：先講時間；訓練正在跑、或別的 session 正在用同一個 data root，先問。不必先跑 `stale`：狀態已經畫在圖上。
3. **畫**（預設 html）：
   ```bash
   uv run mlverify provenance graph --data-root <data_root> --configs-root <configs_root> --out <repo>/reports/provenance-graph.html
   ```
   `.html` 用瀏覽器開（Mermaid 從 jsDelivr 載入，要網路）；要進 GitHub 或文件用 `.md`；貼 mermaid.live 用 `.mmd`。同一路徑可重畫：只覆寫自己產的圖，別的既有檔一律 FAIL `exists:`。
4. **交付**：打開檔案（Windows：`Start-Process <file>`）或把路徑交給使用者，一起回報 VERDICT 的 `nodes` `edges` `broken` `stale` `review` 與 human 輸出列的前幾個原因。
5. **往下追**：單一 run → `--entity run:<id> --detail full`；一個資料系列 → `--dataset <name>`；相對新版 → `--head <新版名>`；文字原因 → `mlverify provenance explain --entity …`。

形狀、顏色、WARN 與 FAIL、常見的紅色來源見 [reference.md](reference.md)。

## 常見錯誤
- 沒帶 `--data-root`，畫到預設 root（別的比賽，或空的）。
- 為了「保險」先 `rebuild` 再 `verify-index`：兩次全掃，還整份換掉別人可能正在用的索引。
- 把 `WARN` 當失敗：圖已寫出，WARN 只代表範圍內有 BROKEN / REVIEW，或 `.md` 超過 Mermaid 上限。
- 看到紅色就刪 `indexes/` 或手改 artifact：先讀原因；證據壞了修證據，索引舊了才 `sync`。
