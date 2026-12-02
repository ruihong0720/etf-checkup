"""
高股息 ETF 健檢器 — 分析核心（純函式，不依賴 Streamlit，可單獨測試）

輸入資料格式
------------
prices    : DataFrame[date, stock_id, close]           每日收盤價（原始、未還原）
dividends : DataFrame[date, stock_id, cash_dividend, before_price]
            date = 除息交易日；before_price = 除息前一日收盤（可為 NaN，會自動補）
"""
from __future__ import annotations

import numpy as np
import pandas as pd

TRADING_DAYS = 252


# ---------------------------------------------------------------------------
# 1. 前處理：分割（拆股）偵測
# ---------------------------------------------------------------------------
def adjust_splits(px: pd.Series, div_dates: set | None = None) -> tuple[pd.Series, list]:
    """
    偵測並還原股票分割（例：0050 於 2025 年 1 拆 4）。
    規則：單日價格變動 < -40% 或 > +70%，且當天不是除息日，視為分割/合併，
    以四捨五入到最接近的整數比例（或 1/整數）調整「之前」的價格。
    回傳 (調整後價格, [(日期, 比例), ...])
    """
    div_dates = div_dates or set()
    px = px.sort_index().astype(float).copy()
    events = []
    ratio = px / px.shift(1)
    for d, r in ratio.items():
        if pd.isna(r) or d in div_dates:
            continue
        if r < 0.6:
            k = round(1 / r)
            if k >= 2 and abs(1 / r - k) / k < 0.08:
                px.loc[px.index < d] /= k
                events.append((d, k))
        elif r > 1.7:
            k = round(r)
            if k >= 2 and abs(r - k) / k < 0.08:
                px.loc[px.index < d] *= k
                events.append((d, 1 / k))
    return px, events


# ---------------------------------------------------------------------------
# 2. 報酬指數
# ---------------------------------------------------------------------------
def build_panel(prices: pd.DataFrame, dividends: pd.DataFrame) -> dict:
    """
    對每檔 ETF 建立:
      close (分割調整後), div (每日現金股利，依同樣分割比例調整),
      tr (含息總報酬指數, 股利於除息日再投入), pr (純價格指數)
    """
    out = {}
    for sid, g in prices.groupby("stock_id"):
        px = g.set_index("date")["close"].sort_index()
        px = px[~px.index.duplicated(keep="last")]
        dv = dividends[dividends["stock_id"] == sid].copy()
        div_dates = set(dv["date"])
        px_adj, splits = adjust_splits(px, div_dates)

        div = pd.Series(0.0, index=px_adj.index)
        for _, row in dv.iterrows():
            d = row["date"]
            if d not in div.index:
                # 除息日剛好非交易日 → 移到下一個交易日
                nxt = div.index[div.index >= d]
                if len(nxt) == 0:
                    continue
                d = nxt[0]
            amt = float(row["cash_dividend"])
            for sd, k in splits:  # 分割前的股利也要同比例調整
                if d < sd:
                    amt /= k
            div.loc[d] += amt

        prev = px_adj.shift(1)
        tr_ret = ((px_adj + div) / prev - 1).fillna(0.0)
        pr_ret = (px_adj / prev - 1).fillna(0.0)
        out[sid] = pd.DataFrame(
            {
                "close": px_adj,
                "raw_close": px,
                "div": div,
                "tr_ret": tr_ret,
                "pr_ret": pr_ret,
                "tr": (1 + tr_ret).cumprod(),
                "pr": (1 + pr_ret).cumprod(),
            }
        )
        out[sid].attrs["splits"] = splits
    return out


def slice_panel(panel: dict, start, end) -> dict:
    """切出期間並重新以起點 = 1 標準化。"""
    res = {}
    for sid, df in panel.items():
        d = df.loc[(df.index >= start) & (df.index <= end)].copy()
        if len(d) < 2:
            continue
        d.iloc[0, d.columns.get_loc("tr_ret")] = 0.0
        d.iloc[0, d.columns.get_loc("pr_ret")] = 0.0
        d.iloc[0, d.columns.get_loc("div")] = 0.0
        d["tr"] = (1 + d["tr_ret"]).cumprod()
        d["pr"] = (1 + d["pr_ret"]).cumprod()
        d.attrs = df.attrs
        res[sid] = d
    return res


# ---------------------------------------------------------------------------
# 3. 風險 / 報酬指標
# ---------------------------------------------------------------------------
def max_drawdown(idx: pd.Series) -> tuple[float, pd.Timestamp, pd.Timestamp]:
    peak = idx.cummax()
    dd = idx / peak - 1
    trough = dd.idxmin()
    start = idx.loc[:trough].idxmax()
    return float(dd.min()), start, trough


def drawdown_series(idx: pd.Series) -> pd.Series:
    return idx / idx.cummax() - 1


def metrics(panel: dict, benchmark: str | None, rf: float = 0.015) -> pd.DataFrame:
    rows = []
    bench_ret = panel[benchmark]["tr_ret"] if benchmark in panel else None
    for sid, d in panel.items():
        n_days = (d.index[-1] - d.index[0]).days
        years = max(n_days / 365.25, 1e-9)
        tr_total = d["tr"].iloc[-1] - 1
        pr_total = d["pr"].iloc[-1] - 1
        cagr_tr = (1 + tr_total) ** (1 / years) - 1
        cagr_pr = (1 + pr_total) ** (1 / years) - 1
        vol = d["tr_ret"].iloc[1:].std() * np.sqrt(TRADING_DAYS)
        sharpe = (cagr_tr - rf) / vol if vol > 0 else np.nan
        downside = d["tr_ret"].iloc[1:].clip(upper=0).pow(2).mean() ** 0.5 * np.sqrt(TRADING_DAYS)
        sortino = (cagr_tr - rf) / downside if downside > 0 else np.nan
        mdd, _, _ = max_drawdown(d["tr"])

        # 股利殖利率：期間內股利合計 / 平均價格 / 年數
        div_sum = d["div"].sum()
        yield_ann = div_sum / d["close"].mean() / years if years > 0 else np.nan
        # 近 12 個月殖利率（以最後價格計）
        last12 = d.loc[d.index > d.index[-1] - pd.Timedelta(days=365), "div"].sum()
        ttm_yield = last12 / d["close"].iloc[-1]

        # 總報酬中「股利」的貢獻比重 （log 分解，避免交乘項）
        log_tr, log_pr = np.log1p(tr_total), np.log1p(pr_total)
        div_share = (log_tr - log_pr) / log_tr if log_tr > 0 else np.nan

        beta = np.nan
        if bench_ret is not None and sid != benchmark:
            j = pd.concat([d["tr_ret"], bench_ret], axis=1, join="inner").iloc[1:]
            if len(j) > 20 and j.iloc[:, 1].var() > 0:
                beta = j.cov().iloc[0, 1] / j.iloc[:, 1].var()
        elif sid == benchmark:
            beta = 1.0

        rows.append(
            {
                "ETF": sid,
                "年數": years,
                "含息總報酬": tr_total,
                "純價格報酬": pr_total,
                "年化總報酬": cagr_tr,
                "年化價格報酬": cagr_pr,
                "平均年殖利率": yield_ann,
                "近12月殖利率": ttm_yield,
                "股利占報酬比": div_share,
                "年化波動度": vol,
                "Sharpe": sharpe,
                "Sortino": sortino,
                "最大回撤": mdd,
                "Beta": beta,
            }
        )
    return pd.DataFrame(rows).set_index("ETF")


# ---------------------------------------------------------------------------
# 4. 填息分析
# ---------------------------------------------------------------------------
def fill_analysis(panel_full: dict, dividends: pd.DataFrame, start=None, end=None) -> pd.DataFrame:
    """
    每次除息：除息前收盤 (before_price)、除息後要幾個交易日收盤價 >= before_price。
    """
    rows = []
    for _, r in dividends.sort_values("date").iterrows():
        sid, d = r["stock_id"], r["date"]
        if sid not in panel_full:
            continue
        if start is not None and d < start:
            continue
        if end is not None and d > end:
            continue
        # 用分割調整後價格比對，避免分割前的除息被誤判為「未填息」
        px = panel_full[sid]["close"]
        after = px[px.index >= d]
        if after.empty:
            continue
        split_factor = 1.0
        for sd, k in panel_full[sid].attrs.get("splits", []):
            if d < sd:
                split_factor *= k
        before_price = r.get("before_price")
        if before_price is None or pd.isna(before_price) or before_price <= 0:
            prev = px[px.index < d]
            if prev.empty:
                continue
            before_price = float(prev.iloc[-1])
        else:
            before_price = float(before_price) / split_factor
        cash = float(r["cash_dividend"]) / split_factor
        hit = np.where(after.values >= before_price)[0]
        filled = len(hit) > 0
        days = int(hit[0]) if filled else np.nan  # 0 = 除息當天即填息
        cal_days = (after.index[hit[0]] - d).days if filled else np.nan
        rows.append(
            {
                "ETF": sid,
                "除息日": d,
                "現金股利": float(r["cash_dividend"]),
                "除息前收盤": before_price * split_factor,
                "當次殖利率": cash / before_price,
                "已填息": filled,
                "填息交易日數": days,
                "填息日曆天數": cal_days,
                "迄今交易日數": len(after) - 1,
                "目前距填息": float(after.iloc[-1]) / before_price - 1,
            }
        )
    return pd.DataFrame(rows)


def fill_summary(fill_df: pd.DataFrame) -> pd.DataFrame:
    if fill_df.empty:
        return pd.DataFrame()
    g = fill_df.groupby("ETF")
    return pd.DataFrame(
        {
            "除息次數": g.size(),
            "填息率": g["已填息"].mean(),
            "填息天數中位數": g["填息交易日數"].median(),
            "最長填息天數": g["填息交易日數"].max(),
            "未填息次數": g.apply(lambda x: (~x["已填息"]).sum(), include_groups=False),
        }
    )


# ---------------------------------------------------------------------------
# 5. 相關性（重疊度代理指標）
# ---------------------------------------------------------------------------
def correlation(panel: dict, freq: str = "W") -> pd.DataFrame:
    """以週報酬計算相關係數，避免日資料的非同步雜訊。"""
    rets = {}
    for sid, d in panel.items():
        rets[sid] = d["tr"].resample(freq).last().pct_change()
    return pd.DataFrame(rets).dropna(how="all").corr()


# ---------------------------------------------------------------------------
# 6. 定期定額模擬器（以真實歷史價格回測）
# ---------------------------------------------------------------------------
def dca_simulation(d: pd.DataFrame, monthly: float, reinvest: bool = True,
                   fee_rate: float = 0.001425, fee_discount: float = 0.28,
                   min_fee: float = 1.0, day_of_month: int = 6) -> pd.DataFrame:
    """
    每月固定日（遇假日順延）以收盤價買入，可買零股。
    reinvest=True : 股利於除息日以當日收盤再投入（不收手續費，簡化）
    reinvest=False: 股利領現金，累計於 cash_div
    手續費 = max(金額 × 0.1425% × 折扣, 最低 1 元)（多數券商定期定額 1 元起）
    """
    close, div = d["close"], d["div"]
    months = pd.Series(close.index, index=close.index).groupby(close.index.to_period("M")).apply(
        lambda s: s[s.dt.day >= day_of_month].iloc[0] if (s.dt.day >= day_of_month).any() else s.iloc[-1]
    )
    buy_days = set(months.values)

    shares = invested = cash_div = 0.0
    rec = []
    for dt in close.index:
        p = close.loc[dt]
        if div.loc[dt] > 0 and shares > 0:
            amt = shares * div.loc[dt]
            if reinvest:
                shares += amt / p
            else:
                cash_div += amt
        if dt in buy_days:
            fee = max(monthly * fee_rate * fee_discount, min_fee)
            shares += (monthly - fee) / p
            invested += monthly
        rec.append((dt, invested, shares * p, cash_div))
    out = pd.DataFrame(rec, columns=["date", "投入本金", "持股市值", "累計領息"]).set_index("date")
    out["總資產"] = out["持股市值"] + out["累計領息"]
    return out


def irr_monthly(sim: pd.DataFrame) -> float:
    """以每月投入的現金流估算年化內部報酬率（XIRR 近似）。"""
    inv = sim["投入本金"].diff().fillna(sim["投入本金"].iloc[0])
    flows = inv[inv > 0]
    if flows.empty:
        return np.nan
    t0 = flows.index[0]
    tN = sim.index[-1]
    times = np.array([(t - t0).days / 365.25 for t in flows.index])
    T = (tN - t0).days / 365.25
    V = sim["總資產"].iloc[-1]
    amounts = flows.values

    def f(r):
        return (amounts * (1 + r) ** (T - times)).sum() - V

    lo, hi = -0.99, 2.0
    if f(lo) * f(hi) > 0:
        return np.nan
    for _ in range(200):
        mid = (lo + hi) / 2
        if f(lo) * f(mid) <= 0:
            hi = mid
        else:
            lo = mid
    return (lo + hi) / 2


# ---------------------------------------------------------------------------
# 7. 健檢評分卡
# ---------------------------------------------------------------------------
SCORE_RULES = [
    # (指標, 權重, 越高越好?)
    ("年化總報酬", 0.30, True),
    ("Sharpe", 0.25, True),
    ("最大回撤", 0.15, True),      # 負值，越接近 0 越好 → 越高越好
    ("填息率", 0.15, True),
    ("價格保本度", 0.15, True),    # 年化價格報酬：< 0 代表配息來自本金侵蝕
]


def scorecard(m: pd.DataFrame, fill_sum: pd.DataFrame) -> pd.DataFrame:
    df = m.copy()
    df["填息率"] = fill_sum["填息率"] if not fill_sum.empty else np.nan
    df["價格保本度"] = df["年化價格報酬"]
    score = pd.Series(0.0, index=df.index)
    wsum = pd.Series(0.0, index=df.index)
    for col, w, higher in SCORE_RULES:
        s = df[col]
        valid = s.notna()
        if valid.sum() == 0:
            continue
        # 百分位排名 (0~1)；只有一檔時給 0.5
        rk = s.rank(pct=True, ascending=higher) if valid.sum() > 1 else s.where(~valid, 0.5)
        score[valid] += rk[valid] * w
        wsum[valid] += w
    df["健檢分數"] = (score / wsum.replace(0, np.nan) * 100).round(0)

    def grade(x):
        if pd.isna(x):
            return "—"
        return "A" if x >= 80 else "B" if x >= 60 else "C" if x >= 40 else "D"

    df["評等"] = df["健檢分數"].apply(grade)

    def flags(r):
        f = []
        if r["年化價格報酬"] < 0:
            f.append("⚠️ 股價長期下跌：部分配息是在還你本金")
        if not pd.isna(r["填息率"]) and r["填息率"] < 0.7:
            f.append("⚠️ 填息率偏低")
        if r["最大回撤"] < -0.30:
            f.append("⚠️ 最大回撤超過 30%")
        if not pd.isna(r.get("股利占報酬比")) and r["股利占報酬比"] > 0.8:
            f.append("ℹ️ 報酬幾乎全靠配息")
        if not f:
            f.append("✅ 無明顯警訊")
        return "；".join(f)

    df["健檢提醒"] = df.apply(flags, axis=1)
    return df
