"""
資料層：
  1. FinMind API（主要來源，資料源自證交所）
  2. yfinance（備援）
  3. data/ 目錄下的 CSV 快照（離線備援，demo 時 API 掛掉也能跑）
"""
from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import requests

DATA_DIR = Path(__file__).parent / "data"
FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"

ETF_INFO = {
    # 代號: (名稱, 類型)
    "0050": ("元大台灣50", "市值型（基準）"),
    "006208": ("富邦台50", "市值型"),
    "0056": ("元大高股息", "高股息"),
    "00878": ("國泰永續高股息", "高股息"),
    "00919": ("群益台灣精選高息", "高股息"),
    "00929": ("復華台灣科技優息", "高股息"),
    "00713": ("元大台灣高息低波", "高股息"),
    "00940": ("元大台灣價值高息", "高股息"),
}


def label(sid: str) -> str:
    name = ETF_INFO.get(sid, ("", ""))[0]
    return f"{sid} {name}".strip()


# ---------------------------------------------------------------------------
# FinMind
# ---------------------------------------------------------------------------
def _finmind(dataset: str, sid: str, start: str, token: str | None) -> pd.DataFrame:
    params = {"dataset": dataset, "data_id": sid, "start_date": start}
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    r = requests.get(FINMIND_URL, params=params, headers=headers, timeout=20)
    r.raise_for_status()
    js = r.json()
    if js.get("status") != 200:
        raise RuntimeError(js.get("msg", "FinMind error"))
    return pd.DataFrame(js.get("data", []))


def fetch_finmind(sid: str, start: str, token: str | None = None):
    px = _finmind("TaiwanStockPrice", sid, start, token)
    if px.empty:
        raise RuntimeError(f"no price data for {sid}")
    px = px[["date", "stock_id", "close"]].copy()
    px["date"] = pd.to_datetime(px["date"])
    px = px[px["close"] > 0]

    dv = _finmind("TaiwanStockDividendResult", sid, start, token)
    if dv.empty:
        dv = pd.DataFrame(columns=["date", "stock_id", "cash_dividend", "before_price"])
    else:
        dv = dv.rename(columns={"stock_and_cache_dividend": "cash_dividend"})
        dv["date"] = pd.to_datetime(dv["date"])
        dv = dv[dv["cash_dividend"] > 0][["date", "stock_id", "cash_dividend", "before_price"]]
    return px, dv


# ---------------------------------------------------------------------------
# yfinance 備援
# ---------------------------------------------------------------------------
def fetch_yfinance(sid: str, start: str):
    import yfinance as yf

    t = yf.Ticker(f"{sid}.TW")
    h = t.history(start=start, auto_adjust=False, actions=True)
    if h.empty:
        raise RuntimeError(f"yfinance: no data for {sid}")
    h.index = h.index.tz_localize(None).normalize()
    px = pd.DataFrame({"date": h.index, "stock_id": sid, "close": h["Close"].values})
    d = h[h["Dividends"] > 0]
    dv = pd.DataFrame(
        {"date": d.index, "stock_id": sid, "cash_dividend": d["Dividends"].values, "before_price": float("nan")}
    )
    return px, dv


# ---------------------------------------------------------------------------
# CSV 快照
# ---------------------------------------------------------------------------
def load_snapshot():
    p, d = DATA_DIR / "prices.csv", DATA_DIR / "dividends.csv"
    if not (p.exists() and d.exists()):
        return None
    px = pd.read_csv(p, dtype={"stock_id": str}, parse_dates=["date"])
    dv = pd.read_csv(d, dtype={"stock_id": str}, parse_dates=["date"])
    return px, dv


def save_snapshot(px: pd.DataFrame, dv: pd.DataFrame):
    DATA_DIR.mkdir(exist_ok=True)
    px.to_csv(DATA_DIR / "prices.csv", index=False)
    dv.to_csv(DATA_DIR / "dividends.csv", index=False)


# ---------------------------------------------------------------------------
# 對外介面
# ---------------------------------------------------------------------------
def load_all(sids: list[str], start: str = "2015-01-01", token: str | None = None,
             prefer_snapshot: bool = False):
    """
    回傳 (prices, dividends, source_log)
    每檔依序嘗試：快照(若 prefer_snapshot) → FinMind → yfinance → 快照
    """
    token = token or os.environ.get("FINMIND_TOKEN")
    snap = load_snapshot()
    pxs, dvs, log = [], [], {}

    for sid in sids:
        got = None
        if prefer_snapshot and snap is not None and (snap[0]["stock_id"] == sid).any():
            got = (snap[0][snap[0]["stock_id"] == sid], snap[1][snap[1]["stock_id"] == sid])
            log[sid] = "快照 CSV"
        if got is None:
            try:
                got = fetch_finmind(sid, start, token)
                log[sid] = "FinMind（證交所）"
            except Exception as e1:  # noqa: BLE001
                try:
                    got = fetch_yfinance(sid, start)
                    log[sid] = f"yfinance（FinMind 失敗：{type(e1).__name__}）"
                except Exception:  # noqa: BLE001
                    if snap is not None and (snap[0]["stock_id"] == sid).any():
                        got = (snap[0][snap[0]["stock_id"] == sid], snap[1][snap[1]["stock_id"] == sid])
                        log[sid] = "快照 CSV（線上來源皆失敗）"
                    else:
                        log[sid] = "❌ 無法取得"
                        continue
        pxs.append(got[0])
        dvs.append(got[1])

    if not pxs:
        raise RuntimeError("所有資料來源都失敗")
    px = pd.concat(pxs, ignore_index=True)
    dv = pd.concat(dvs, ignore_index=True) if dvs else pd.DataFrame(
        columns=["date", "stock_id", "cash_dividend", "before_price"])
    px["stock_id"] = px["stock_id"].astype(str)
    dv["stock_id"] = dv["stock_id"].astype(str)
    return px, dv, log
