# 🩺 高股息 ETF 健檢器

> 領了 7% 的股息，股價卻跌了 10%，你真的有賺嗎？

用台灣證交所的真實資料，替存股族把「配息率」拆開來看：**含息總報酬、填息能力、風險、重疊度**，最後給每檔 ETF 一張健檢報告卡。

## 功能
| 分頁 | 內容 |
|---|---|
| 報告卡 | 每檔 ETF 的 A–D 評等、健檢分數與警訊 |
| 💰 配息的真相 | 含息 vs 不含息累積報酬；年化報酬拆成「股價」+「配息」 |
| 📉 風險與報酬 | 風險報酬散佈圖（含基準 Sharpe 線）、回撤圖、Sharpe / Sortino / MDD / Beta |
| 📅 填息分析 | 每次除息的填息天數、填息率、尚未填息清單 |
| 🧩 重疊度 | 週報酬相關係數熱力圖 |
| 🧮 存股模擬器 | 定期定額真實歷史回測（手續費、零股、股利再投入 / 領現金、IRR） |

## 專案結構
```
app.py          Streamlit 介面
analytics.py    分析核心（總報酬、Sharpe、MDD、填息、分割偵測、定期定額、評分）
data.py         資料層：FinMind → yfinance → 本地 CSV 快照（三層備援）
fetch_data.py   產生 data/ 快照，demo 前執行一次
```

## 本機執行
```bash
pip install -r requirements.txt
python fetch_data.py        # 產生離線快照（建議）
streamlit run app.py
```

## 資料來源
- [FinMind](https://finmindtrade.com)（台灣證交所資料）：每日收盤價、除權息結果
- 備援：yfinance

## 免責聲明
本工具僅供教學研究，不構成任何投資建議。
