"""
執行一次，把資料存成 data/*.csv 快照並 commit 到 GitHub。
這樣 demo 當天就算 API 被限流或斷線，App 仍能正常顯示。

用法：  python fetch_data.py
"""
from data import ETF_INFO, load_all, save_snapshot

if __name__ == "__main__":
    px, dv, log = load_all(list(ETF_INFO), start="2015-01-01")
    for k, v in log.items():
        print(f"{k:>7}: {v}")
    save_snapshot(px, dv)
    print(f"\n已儲存 {len(px):,} 筆價格、{len(dv):,} 筆除息資料到 data/")
