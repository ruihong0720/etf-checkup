"""
高股息 ETF 健檢器 — Streamlit App
"""
from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import analytics as A
from data import ETF_INFO, label, load_all

st.set_page_config(page_title="高股息 ETF 健檢器", page_icon="🩺", layout="wide")

# 固定顏色：顏色跟著 ETF 走，不會因為篩選而改變
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
COLOR = {sid: PALETTE[i % len(PALETTE)] for i, sid in enumerate(ETF_INFO)}
PCT = lambda x: "—" if pd.isna(x) else f"{x:.1%}"  # noqa: E731

st.markdown(
    """
    <style>
      .block-container {padding-top: 2rem; max-width: 1250px;}
      .hero {font-size: 1.05rem; color: #444; line-height: 1.7;}
      .grade {font-size: 2.6rem; font-weight: 800; line-height: 1;}
      .card {border: 1px solid #e6e6e6; border-radius: 12px; padding: 14px 16px; height: 100%;}
      .muted {color: #777; font-size: .85rem;}
    </style>
    """,
    unsafe_allow_html=True,
)


def base_layout(fig: go.Figure, h: int = 420, **kw) -> go.Figure:
    fig.update_layout(
        height=h,
        template="plotly_white",
        margin=dict(l=10, r=10, t=40, b=10),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, x=0),
        hovermode="x unified",
        font=dict(family="Noto Sans TC, Microsoft JhengHei, sans-serif"),
        **kw,
    )
    fig.update_xaxes(showgrid=False)
    fig.update_yaxes(gridcolor="#eeeeee", zerolinecolor="#bbbbbb")
    return fig


# ---------------------------------------------------------------------------
# 資料
# ---------------------------------------------------------------------------
@st.cache_data(ttl=60 * 60 * 6, show_spinner="從證交所 / FinMind 抓取資料中…")
def get_data(sids: tuple, prefer_snapshot: bool):
    try:
        token = st.secrets["FINMIND_TOKEN"]
    except Exception:  # noqa: BLE001
        token = None
    return load_all(list(sids), start="2015-01-01", token=token, prefer_snapshot=prefer_snapshot)


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
with st.sidebar:
    st.header("⚙️ 健檢設定")
    sids = st.multiselect(
        "選擇 ETF（建議 2–5 檔）",
        options=list(ETF_INFO),
        default=["0050", "0056", "00878", "00919"],
        format_func=label,
    )
    benchmark = st.selectbox("比較基準", ["0050", "006208"], format_func=label)
    align = st.checkbox("對齊共同起始日（公平比較）", value=True,
                        help="新上市 ETF 歷史較短；勾選後所有 ETF 從同一天開始比較，避免期間不同造成偏誤。")
    rf = st.number_input("無風險利率（年）", value=0.017, step=0.001, format="%.3f",
                         help="計算 Sharpe 用，可用台銀一年期定存利率")
    prefer_snapshot = st.toggle("使用離線快照資料", value=False,
                                help="API 限流時可切換；需先執行 fetch_data.py")
    st.divider()
    st.caption("資料來源：FinMind（台灣證交所）；備援 yfinance。本工具僅供教學與研究，不構成投資建議。")

if not sids:
    st.info("請在左側選擇至少一檔 ETF。")
    st.stop()

load_ids = tuple(sorted(set(sids) | {benchmark}))
try:
    prices, dividends, src_log = get_data(load_ids, prefer_snapshot)
except Exception as e:  # noqa: BLE001
    st.error(f"資料載入失敗：{e}")
    st.stop()

panel_full = A.build_panel(prices, dividends)
avail = [s for s in load_ids if s in panel_full]

first_dates = {s: panel_full[s].index[0] for s in avail}
last_date = min(panel_full[s].index[-1] for s in avail)
common_start = max(first_dates.values()) if align else min(first_dates.values())

with st.sidebar:
    min_d = common_start.date()
    default_start = max(min_d, (last_date - pd.DateOffset(years=5)).date()) if not align else min_d
    period = st.slider("分析期間", min_value=min_d, max_value=last_date.date(),
                       value=(default_start, last_date.date()), format="YYYY/MM")

start, end = pd.Timestamp(period[0]), pd.Timestamp(period[1])
panel = A.slice_panel(panel_full, start, end)
shown = [s for s in sids if s in panel]
if not shown:
    st.warning("所選期間內沒有資料，請調整期間。")
    st.stop()

m = A.metrics({s: panel[s] for s in set(shown) | {benchmark} if s in panel}, benchmark, rf)
fills = A.fill_analysis(panel_full, dividends, start, end)
fill_sum = A.fill_summary(fills)
card = A.scorecard(m.loc[shown], fill_sum.reindex(shown) if not fill_sum.empty else fill_sum)

# ---------------------------------------------------------------------------
# Hero
# ---------------------------------------------------------------------------
st.title("🩺 高股息 ETF 健檢器")
st.markdown(
    '<div class="hero">領了 <b>7% 的股息</b>，股價卻跌了 <b>10%</b>，你真的有賺嗎？<br>'
    "這個工具用證交所真實資料，幫存股族把「配息率」拆開來看：<b>含息總報酬、填息能力、風險、重疊度</b>，"
    "最後給每檔 ETF 一張健檢報告卡。</div>",
    unsafe_allow_html=True,
)
st.caption(f"分析期間：{start:%Y/%m/%d} – {end:%Y/%m/%d}（{(end - start).days / 365.25:.1f} 年）"
           + ("　｜　已對齊共同起始日" if align else ""))

# 報告卡
cols = st.columns(len(shown))
for c, sid in zip(cols, shown):
    r = card.loc[sid]
    with c:
        st.markdown(
            f'<div class="card"><div class="muted">{label(sid)}</div>'
            f'<div class="grade" style="color:{COLOR[sid]}">{r["評等"]}</div>'
            f'<div class="muted">健檢分數 {r["健檢分數"]:.0f} / 100</div>'
            f'<hr style="margin:8px 0">'
            f'年化總報酬 <b>{PCT(r["年化總報酬"])}</b><br>'
            f'平均殖利率 <b>{PCT(r["平均年殖利率"])}</b><br>'
            f'年化價格報酬 <b>{PCT(r["年化價格報酬"])}</b><br>'
            f'最大回撤 <b>{PCT(r["最大回撤"])}</b>'
            f'<div class="muted" style="margin-top:8px">{r["健檢提醒"]}</div></div>',
            unsafe_allow_html=True,
        )

st.write("")
tabs = st.tabs(["💰 配息的真相", "📉 風險與報酬", "📅 填息分析", "🧩 重疊度", "🧮 存股模擬器", "📘 方法說明"])

# ---------------------------------------------------------------------------
# Tab 1: 配息的真相
# ---------------------------------------------------------------------------
with tabs[0]:
    st.subheader("配息率高 ≠ 報酬高：把總報酬拆成「股價」＋「配息」")
    c1, c2 = st.columns([3, 2])
    with c1:
        fig = go.Figure()
        for sid in shown:
            d = panel[sid]
            fig.add_scatter(x=d.index, y=(d["tr"] - 1), name=f"{sid} 含息", line=dict(color=COLOR[sid], width=2))
            fig.add_scatter(x=d.index, y=(d["pr"] - 1), name=f"{sid} 不含息",
                            line=dict(color=COLOR[sid], width=1.5, dash="dot"), opacity=0.8)
        fig.update_yaxes(tickformat=".0%", title="累積報酬")
        st.plotly_chart(base_layout(fig, 430, title="累積報酬：實線＝含息再投入、虛線＝只看股價"),
                        use_container_width=True)
    with c2:
        fig = go.Figure()
        x = [label(s) for s in shown]
        price_part = [m.loc[s, "年化價格報酬"] for s in shown]
        div_part = [m.loc[s, "年化總報酬"] - m.loc[s, "年化價格報酬"] for s in shown]
        fig.add_bar(x=x, y=price_part, name="股價漲跌貢獻", marker_color="#9aa4b2")
        fig.add_bar(x=x, y=div_part, name="配息貢獻", marker_color="#257de0")
        fig.add_scatter(x=x, y=[m.loc[s, "年化總報酬"] for s in shown], mode="markers+text",
                        name="年化總報酬", marker=dict(color="#191919", size=10, symbol="diamond"),
                        text=[PCT(m.loc[s, "年化總報酬"]) for s in shown], textposition="top center")
        fig.update_yaxes(tickformat=".0%")
        fig = base_layout(fig, 430, title="年化報酬拆解", barmode="relative")
        fig.update_layout(hovermode="closest")
        st.plotly_chart(fig, use_container_width=True)

    worst = min(shown, key=lambda s: m.loc[s, "年化價格報酬"])
    best = max(shown, key=lambda s: m.loc[s, "年化總報酬"])
    st.info(
        f"**觀察：** 期間內年化總報酬最高的是 **{label(best)}**（{PCT(m.loc[best, '年化總報酬'])}）。"
        f"股價表現最弱的是 **{label(worst)}**，年化價格報酬 {PCT(m.loc[worst, '年化價格報酬'])}"
        + ("——代表它發的息有一部分是從淨值裡拿出來的，等於拿你的本金還給你。" if m.loc[worst, "年化價格報酬"] < 0 else "。")
    )
    if benchmark in m.index and benchmark not in shown:
        st.caption(f"基準 {label(benchmark)} 同期年化總報酬：{PCT(m.loc[benchmark, '年化總報酬'])}")

# ---------------------------------------------------------------------------
# Tab 2: 風險與報酬
# ---------------------------------------------------------------------------
with tabs[1]:
    c1, c2 = st.columns(2)
    with c1:
        fig = go.Figure()
        for sid in shown:
            fig.add_scatter(
                x=[m.loc[sid, "年化波動度"]], y=[m.loc[sid, "年化總報酬"]], mode="markers+text",
                name=label(sid), text=[sid], textposition="top center",
                marker=dict(size=16, color=COLOR[sid], line=dict(color="white", width=2)),
                hovertemplate=(f"<b>{label(sid)}</b><br>年化波動 %{{x:.1%}}<br>年化報酬 %{{y:.1%}}"
                               f"<br>Sharpe {m.loc[sid, 'Sharpe']:.2f}<extra></extra>"),
            )
        xs = np.linspace(0, max(m.loc[shown, "年化波動度"]) * 1.15, 20)
        if benchmark in m.index:
            s_b = m.loc[benchmark, "Sharpe"]
            fig.add_scatter(x=xs, y=rf + s_b * xs, mode="lines", name=f"{benchmark} 的 Sharpe 線",
                            line=dict(color="#999", dash="dash", width=1.5), hoverinfo="skip")
        fig.update_xaxes(tickformat=".0%", title="年化波動度（風險）", rangemode="tozero")
        fig.update_yaxes(tickformat=".0%", title="年化總報酬")
        fig = base_layout(fig, 420, title="風險 vs 報酬（線上方＝風險調整後優於基準）")
        fig.update_layout(hovermode="closest")
        st.plotly_chart(fig, use_container_width=True)
    with c2:
        fig = go.Figure()
        for sid in shown:
            dd = A.drawdown_series(panel[sid]["tr"])
            fig.add_scatter(x=dd.index, y=dd, name=sid, line=dict(color=COLOR[sid], width=1.5))
        fig.update_yaxes(tickformat=".0%", title="距前高跌幅")
        st.plotly_chart(base_layout(fig, 420, title="回撤（Drawdown）：最慘時從高點跌多少"),
                        use_container_width=True)

    show_cols = ["年化總報酬", "年化價格報酬", "平均年殖利率", "近12月殖利率", "年化波動度",
                 "Sharpe", "Sortino", "最大回撤", "Beta"]
    tbl = m.loc[[s for s in shown + [benchmark] if s in m.index]].drop_duplicates()[show_cols].copy()
    tbl.index = [label(s) for s in tbl.index]
    st.dataframe(
        tbl.style.format({c: "{:.1%}" for c in show_cols if c not in ("Sharpe", "Sortino", "Beta")}
                         | {"Sharpe": "{:.2f}", "Sortino": "{:.2f}", "Beta": "{:.2f}"}),
        use_container_width=True,
    )

# ---------------------------------------------------------------------------
# Tab 3: 填息
# ---------------------------------------------------------------------------
with tabs[2]:
    st.subheader("除息後，多久才能「填息」？")
    st.caption("填息＝除息後收盤價回到除息前一日收盤價。沒填息代表領到的股息已被股價下跌抵銷。")
    f = fills[fills["ETF"].isin(shown)] if not fills.empty else fills
    if f.empty:
        st.info("所選期間內沒有除息紀錄。")
    else:
        c1, c2 = st.columns([3, 2])
        with c1:
            fig = go.Figure()
            for sid in shown:
                g = f[f["ETF"] == sid]
                if g.empty:
                    continue
                y = g["填息交易日數"].where(g["已填息"], g["迄今交易日數"])
                fig.add_scatter(
                    x=g["除息日"], y=y, mode="markers", name=sid,
                    marker=dict(color=COLOR[sid], size=10,
                                symbol=["circle" if ok else "x-thin-open" for ok in g["已填息"]],
                                line=dict(width=2, color=COLOR[sid])),
                    customdata=np.stack([g["現金股利"], g["當次殖利率"], g["已填息"]], axis=1),
                    hovertemplate=(f"<b>{sid}</b> %{{x|%Y/%m/%d}}<br>股利 %{{customdata[0]:.2f}} 元"
                                   "（%{customdata[1]:.1%}）<br>%{y} 個交易日"
                                   "<br>已填息：%{customdata[2]}<extra></extra>"),
                )
            fig.update_yaxes(title="填息所需交易日（✕＝尚未填息，顯示迄今天數）", type="log")
            fig = base_layout(fig, 420, title="每次除息的填息天數（對數軸）")
            fig.update_layout(hovermode="closest")
            st.plotly_chart(fig, use_container_width=True)
        with c2:
            fs = fill_sum.reindex([s for s in shown if s in fill_sum.index]).copy()
            fs.index = [label(s) for s in fs.index]
            st.dataframe(fs.style.format({"填息率": "{:.0%}", "填息天數中位數": "{:.0f}",
                                          "最長填息天數": "{:.0f}"}), use_container_width=True)
            unfilled = f[~f["已填息"]].sort_values("目前距填息")
            if not unfilled.empty:
                st.markdown("**尚未填息的除息紀錄**")
                u = unfilled[["ETF", "除息日", "現金股利", "目前距填息"]].copy()
                u["除息日"] = u["除息日"].dt.strftime("%Y/%m/%d")
                st.dataframe(u.style.format({"現金股利": "{:.2f}", "目前距填息": "{:.1%}"}),
                             hide_index=True, use_container_width=True)
        with st.expander("全部除息明細"):
            ff = f.copy()
            ff["除息日"] = ff["除息日"].dt.strftime("%Y/%m/%d")
            st.dataframe(ff, hide_index=True, use_container_width=True)

# ---------------------------------------------------------------------------
# Tab 4: 重疊度
# ---------------------------------------------------------------------------
with tabs[3]:
    st.subheader("同時買好幾檔高股息，真的有分散嗎？")
    st.caption("以週報酬相關係數衡量。相關係數越接近 1，代表走勢幾乎一樣——買兩檔跟買一檔差不多。")
    ids = [s for s in shown + [benchmark] if s in panel]
    ids = list(dict.fromkeys(ids))
    if len(ids) < 2:
        st.info("至少需要兩檔 ETF。")
    else:
        corr = A.correlation({s: panel[s] for s in ids})
        labels_ = [label(s) for s in corr.index]
        fig = go.Figure(go.Heatmap(
            z=corr.values, x=labels_, y=labels_, zmin=0, zmax=1,
            colorscale=[[0, "#f2f7fd"], [0.5, "#8fbcef"], [1, "#0b4a96"]],
            text=np.round(corr.values, 2), texttemplate="%{text}", xgap=2, ygap=2,
            hovertemplate="%{y} × %{x}<br>相關係數 %{z:.2f}<extra></extra>",
            colorbar=dict(title="相關係數"),
        ))
        fig = base_layout(fig, 460)
        fig.update_layout(hovermode="closest")
        fig.update_yaxes(autorange="reversed")
        st.plotly_chart(fig, use_container_width=True)
        hi = corr.where(~np.eye(len(corr), dtype=bool)).stack().sort_values(ascending=False)
        a, b = hi.index[0]
        st.info(f"**最像的一組：** {label(a)} 與 {label(b)}，相關係數 {hi.iloc[0]:.2f}。"
                "若兩檔都買，分散風險的效果有限，可以考慮只留一檔，或搭配市值型 / 債券型 ETF。")

# ---------------------------------------------------------------------------
# Tab 5: 存股模擬器
# ---------------------------------------------------------------------------
with tabs[4]:
    st.subheader("🧮 如果我每個月定期定額…")
    c1, c2, c3 = st.columns(3)
    monthly = c1.number_input("每月投入（元）", min_value=1000, max_value=1_000_000, value=5000, step=1000)
    reinvest = c2.radio("股利處理", ["股利再投入", "股利領現金"], horizontal=True) == "股利再投入"
    discount = c3.slider("手續費折扣", 0.1, 1.0, 0.28, 0.01, help="0.28 = 2.8 折")

    sims = {sid: A.dca_simulation(panel[sid], monthly, reinvest, fee_discount=discount) for sid in shown}
    fig = go.Figure()
    any_sim = next(iter(sims.values()))
    fig.add_scatter(x=any_sim.index, y=any_sim["投入本金"], name="投入本金",
                    line=dict(color="#999", dash="dash", width=1.5))
    for sid, s in sims.items():
        fig.add_scatter(x=s.index, y=s["總資產"], name=label(sid), line=dict(color=COLOR[sid], width=2))
    fig.update_yaxes(tickformat=",.0f", title="元")
    st.plotly_chart(base_layout(fig, 420, title="資產累積（以真實歷史價格回測）"), use_container_width=True)

    rows = []
    for sid, s in sims.items():
        last = s.iloc[-1]
        rows.append({"ETF": label(sid), "投入本金": last["投入本金"], "期末總資產": last["總資產"],
                     "損益": last["總資產"] - last["投入本金"],
                     "報酬率": last["總資產"] / last["投入本金"] - 1,
                     "年化 IRR": A.irr_monthly(s), "累計領息（領現金時）": last["累計領息"]})
    res = pd.DataFrame(rows).set_index("ETF")
    st.dataframe(res.style.format({"投入本金": "{:,.0f}", "期末總資產": "{:,.0f}", "損益": "{:+,.0f}",
                                   "報酬率": "{:.1%}", "年化 IRR": "{:.1%}", "累計領息（領現金時）": "{:,.0f}"}),
                 use_container_width=True)
    st.caption("假設：每月 6 日（遇假日順延）以收盤價買進零股；手續費 0.1425% × 折扣、最低 1 元；"
               "股利於除息日以收盤價再投入；未計入二代健保補充保費與股利所得稅。")

# ---------------------------------------------------------------------------
# Tab 6: 方法說明
# ---------------------------------------------------------------------------
with tabs[5]:
    st.markdown(
        r"""
### 指標定義
| 指標 | 計算方式 |
|---|---|
| **含息總報酬** | 每日報酬 $r_t = (P_t + D_t)/P_{t-1} - 1$，股利 $D_t$ 於除息日再投入後連乘 |
| **純價格報酬** | $P_t/P_{t-1}-1$ 連乘，不含股利 |
| **股利占報酬比** | $\dfrac{\ln(1+R_{TR}) - \ln(1+R_{P})}{\ln(1+R_{TR})}$（對數分解） |
| **Sharpe** | （年化總報酬 − 無風險利率）／年化波動度 |
| **Sortino** | 同上，但分母只計下檔波動 |
| **最大回撤** | 含息淨值距歷史高點的最大跌幅 |
| **Beta** | $\mathrm{Cov}(r_i, r_b)/\mathrm{Var}(r_b)$，基準為 0050 |
| **填息** | 除息後首個收盤價 ≥ 除息前一日收盤價的交易日 |
| **重疊度** | 週報酬相關係數（成分股重疊度的代理指標） |

### 健檢分數
在所選 ETF 之間做**百分位排名**後加權：年化總報酬 30%、Sharpe 25%、最大回撤 15%、填息率 15%、
年化價格報酬（保本度）15%。80 分以上 A、60 以上 B、40 以上 C，其餘 D。
分數是**相對**的——換一組比較對象，分數就會變。

### 資料處理
- 價格與除息資料來自 FinMind（源自台灣證交所），失敗時改用 yfinance，再失敗用本地快照。
- **自動偵測股票分割**：單日變動 < −40% 或 > +70% 且非除息日，視為分割並還原（例如 0050 於 2025 年 1 拆 4）。
- 勾選「對齊共同起始日」時，所有 ETF 從最晚上市那檔的第一個交易日起算，避免存活期間偏誤。

### 限制
- 歷史績效不代表未來；新上市 ETF 樣本期短，指標不穩定。
- 未計入內扣費用以外的稅負（二代健保 2.11%、股利所得稅）。
- 重疊度以報酬相關係數近似，並非實際成分股權重比對。
"""
    )
    st.markdown("**本次資料來源**")
    st.json(src_log, expanded=False)
    splits = {s: [(d.strftime("%Y-%m-%d"), k) for d, k in panel_full[s].attrs.get("splits", [])]
              for s in avail if panel_full[s].attrs.get("splits")}
    if splits:
        st.markdown(f"**偵測到的股票分割：** {splits}")

st.divider()
st.caption("© 2026 程式設計 Final Bonus　｜　本工具僅供教學研究，不構成任何投資建議。")
