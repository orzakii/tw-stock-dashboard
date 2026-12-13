# 台股盤勢觀察（公開網頁）

圖形化呈現台股盤勢的公開網頁，繁體中文、手機優先、紅漲綠跌。
預定網址：https://orzakii.github.io/tw-stock-dashboard/

## 內容

1. 加權指數最新收盤、漲跌、1／3／6 個月走勢圖（含月線、季線）
2. 目前高低點位：近 20／60 日與一年高低點、支撐壓力梯形圖、未來 5／20 日統計預估區間
3. 標準差五線譜：過去三年半迴歸趨勢線 ±1σ／±2σ、目前位階判讀、6 個月／1 年圖
4. 外資買賣超：當日、近 5／10／20 日累計、連買連賣、累計線、近 20 日買賣超天數與最大買賣超日、佔成交金額比、長條圖與近 10 日明細表，含投信與自營商
5. 八大官股觀察：前 30 名內合計、各行庫進出、買超／賣超前 10 名、與外資同日對照、歷史每日累積圖（來源：HiStock 彙整，非官方，僅供參考）
6. 未來三個月點位變化預測：樂觀／中性／保守情境點位與區間圖，附模型假設與「不是保證、不是投資建議」
7. 平日收盤後約下午 5 點自動更新，也可手動更新（見下）

## 資料來源

- 臺灣證券交易所－市場成交資訊（FMTQIK）：加權指數每日收盤、漲跌、成交金額
  https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK
- 臺灣證券交易所－三大法人買賣金額統計表（BFI82U）：外資、投信、自營商買賣超
  https://www.twse.com.tw/rwd/zh/fund/BFI82U

- HiStock－八大官股銀行／公股行庫買賣超排名（**非官方彙整，僅供參考**）：
  https://histock.tw/stock/broker8.aspx

頁面與 `data.json` 都標示資料日期與來源。官方資料抓取失敗時腳本以非零狀態
結束、不覆寫既有 `data.json`；八大官股抓取失敗時保留舊官股資料並在頁面
標示，絕不寫入假資料。

## 口徑限制

- **高低點**：證交所市場成交資訊僅提供每日收盤指數，故近 20／60 日與一年
  高低點為「收盤價口徑」，不是盤中最高／最低。
- **外資**：指「外資及陸資（不含外資自營商）」買賣差額；自營商為自行買賣＋避險；
  佔成交金額比＝外資買賣超 ÷ 當日市場成交金額。
- **八大官股**：八大公股行庫買賣超，臺灣證券交易所沒有官方彙總表，
  本專案抓 HiStock 公開排名頁（來源：HiStock 彙整，非臺灣證券交易所
  官方資料，僅供參考，請自行判斷）。口徑為**買超／賣超前 30 名內加總**，
  不是全市場八大官股合計（例如 2026-12-11 前 30 名相抵約買超 193.6 億，
  與全市場合計口徑不同）；各行庫進出同為前 30 名範圍內加總。
  歷史累積自本頁開始保存之日起，於 `data.json` 逐日保存前 30 名相抵值。
- **五線譜**：過去三年半加權指數收盤對時間線性迴歸，σ 為殘差標準差。
- **統計區間與情境預測**：以歷史對數報酬平均與標準差估計的模型數字，
  未納入基本面、政策與突發事件，**不是保證、不是投資建議**。

## 部署步驟（GitHub Pages）

1. 在 GitHub 建立 **Public** repo，名稱 `tw-stock-dashboard`。
   不要放入任何持股、成本、個資或金鑰，公開 repo 所有檔案對外可見。
2. 把本專案全部檔案推到 repo 的 `main` 分支根目錄
   （含隱藏目錄 `.github/workflows/update.yml`，網頁上傳容易漏掉，請確認存在）。
3. repo → **Settings → Pages** → Build and deployment → Source 選
   **Deploy from a branch**，Branch 選 `main`、路徑選 `/ (root)`，按 Save。
   約一兩分鐘後網址 https://orzakii.github.io/tw-stock-dashboard/ 即可開啟。
4. repo → **Settings → Actions → General** → Workflow permissions 選
   **Read and write permissions**（自動更新需要把 `data.json` commit 回 repo）。
5. repo → **Actions** →「更新台股盤勢資料」→ **Run workflow** 手動跑一次，
   確認成功並產生新的 `data.json`。

## 自動與手動更新

- 自動：GitHub Actions 排程平日 09:08 UTC（台北 17:08）執行
  `scripts/fetch_data.py`，有變更才 commit `data.json`，Pages 隨之重新部署。
  **排程可能延遲**幾分鐘到幾十分鐘，尖峰時也可能被取消；公開 repo 若長期
  無活動，排程可能被停用，需到 Actions 頁面重新啟用。假日抓到的仍是最近
  交易日資料，`data.json` 無變更時不 commit。
- 手動：repo → Actions →「更新台股盤勢資料」→ Run workflow。
  網頁上的「手動更新」按鈕連到 Actions 頁，只有 repo 擁有者能執行；
  「重新載入資料」只是重新讀取目前的 `data.json`。
- 本機執行：`python3 scripts/fetch_data.py`（只用標準函式庫，約需 1～2 分鐘，
  會向證交所發出約一百次查詢）。

## 檔案

- `index.html`：自包含 CSS／JS，圖表為 inline SVG，不依賴外部 CDN，讀同目錄 `data.json`
- `data.json`：腳本產生的資料（含資料日期、來源、統計與情境計算結果）
- `scripts/fetch_data.py`：抓取與計算腳本（Python 標準函式庫）
- `.github/workflows/update.yml`：平日排程＋手動觸發的自動更新
