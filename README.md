# market-data-archive

公開 CSV 資料封存庫，透過 GitHub Actions 從 [`financeworker86/financial-data-pipeline`](https://github.com/financeworker86/financial-data-pipeline) 自動同步所有資料夾內的 `.csv` 檔案，並保留來源 repository 的目錄結構。

## 資料目錄

同步完成後，CSV 會保留原始路徑，例如：

```text
Bond/data/*.csv
data/*.csv
data/IS/*.csv
data/mops_material_news/*.csv
data/stock_day/*.csv
```

## 同步方式

自動封存由來源庫發出。來源端先核對 CSV 的相對路徑與檔案內容，發現新增、修改、改名或刪除，才通知本庫。資料相同時由來源端記錄 `no_change`，本庫不定時輪詢。資料是否更新請以 CSV 的資料日期與來源版本為準。

| 作業 | 資料範圍 |
| --- | --- |
| 行情更新 | `data/` 和 `Global/data/` 下符合條件的 CSV，綁定來源端已比對的版本 |
| 每日封存 | 通過驗證的完整批次，依指定提交同步並核對內容 |

兩條路徑都排除檔名含 `listings` 的 CSV，來源索引與更正紀錄等 JSON、JSONL 留在來源庫。來源端會在執行後讀回封存結果。同一時間只由一個作業寫入。

需要重新比對時，優先使用來源端的行情通知入口。直接從本庫 **Actions → Run workflow** 操作會啟動一次人工執行，供指定版本復原或補件時使用。先確認沒有同批作業進行中。

## 本機更新

雲端封存完成後，既有本機流程另行拉取及驗證。工作區設定、執行紀錄及驗收檔放在本機，不隨公開資料上傳。

## 直接下載

可透過 GitHub Raw URL 讀取資料：

```text
https://raw.githubusercontent.com/financeworker86/market-data-archive/main/<CSV 原始路徑>
```

例如：

```text
https://raw.githubusercontent.com/financeworker86/market-data-archive/main/data/tw_market_index.csv
```

## 注意事項

本 repository 僅作資料封存與研究用途。資料可能有延遲、缺漏或後續修訂；使用前請自行核對原始資料來源及其使用條款。
