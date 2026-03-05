"""시장별 투자자 매매동향 대시보드.

PostgreSQL에 저장된 시장별 투자자 매매동향을 시각화합니다.

사용법 (로컬):
    conda run -n plutus-bt streamlit run scripts/monitor/dashboard_market_investor.py

Streamlit Cloud:
    st.secrets["postgres"]["url"]에 DB URL 설정 필요
"""

from __future__ import annotations

import os
from datetime import date, timedelta

# protobuf 6.x + streamlit 호환 문제 우회
os.environ.setdefault("PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION", "python")

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st
from streamlit_autorefresh import st_autorefresh

st.set_page_config(page_title="투자자 매매동향", layout="wide")
st.title("시장별 투자자 매매동향")

# 자동 새로고침 (사이드바에서 설정)
refresh_options = {"꺼짐": 0, "30초": 30000, "1분": 60000, "5분": 300000}


@st.cache_resource
def get_engine():
    from sqlalchemy import create_engine
    db_url = st.secrets["postgres"]["url"]
    return create_engine(db_url)


@st.cache_data(ttl=60)
def load_data(start_date: date, end_date: date) -> pd.DataFrame:
    """DB에서 데이터 로드."""
    query = """
        SELECT date, market, investor_type,
               buy_amount, sell_amount, net_amount
        FROM market_investor_trading.daily
        WHERE date BETWEEN %(start)s AND %(end)s
        ORDER BY date, market, investor_type
    """
    return pd.read_sql(query, get_engine(), params={"start": start_date, "end": end_date})


# --- 사이드바 설정 ---
st.sidebar.header("설정")
refresh_label = st.sidebar.selectbox("자동 새로고침", list(refresh_options.keys()), index=1)
refresh_interval = refresh_options[refresh_label]
if refresh_interval > 0:
    st_autorefresh(interval=refresh_interval, key="data_refresh")

view_mode = st.sidebar.radio("보기 모드", ["시장별 탭", "통합 비교"])

st.sidebar.header("필터")

# 날짜 범위
today = date.today()
default_start = today - timedelta(days=30)
col1, col2 = st.sidebar.columns(2)
start_date = col1.date_input("시작", default_start)
end_date = col2.date_input("종료", today)

df = load_data(start_date, end_date)

if df.empty:
    st.warning("데이터가 없습니다.")
    st.stop()

# 시장 선택
markets = sorted(df["market"].unique())
default_markets = [m for m in ["01.KOSPI", "02.KOSDAQ", "03.FUTURES"] if m in markets]
selected_markets = st.sidebar.multiselect("시장", markets, default=default_markets)

# 투자자 선택
investors = sorted(df["investor_type"].unique())
default_investors = [i for i in ["01.개인", "02.외국인", "03.기관계", "04.금융투자", "09.연기금"] if i in investors]
selected_investors = st.sidebar.multiselect("투자자", investors, default=default_investors)

# 필터 적용
mask = df["market"].isin(selected_markets) & df["investor_type"].isin(selected_investors)
filtered = df[mask].copy()

if filtered.empty:
    st.warning("선택한 조건에 맞는 데이터가 없습니다.")
    st.stop()

# 금액 단위 (억원)
filtered["buy_억"] = filtered["buy_amount"]
filtered["sell_억"] = filtered["sell_amount"]
filtered["net_억"] = filtered["net_amount"]


def render_market(mdf: pd.DataFrame, market: str) -> None:
    """시장 하나의 차트+테이블 렌더링."""
    # --- 당일 ---
    latest_date = mdf["date"].max()
    latest = mdf[mdf["date"] == latest_date]

    st.subheader(f"{market} 매수/매도 금액 ({latest_date})")
    bar_data = latest.melt(
        id_vars=["investor_type"],
        value_vars=["buy_억", "sell_억"],
        var_name="구분", value_name="금액(억원)",
    )
    bar_data["구분"] = bar_data["구분"].map({"buy_억": "매수", "sell_억": "매도"})
    fig_bar = px.bar(
        bar_data, x="investor_type", y="금액(억원)", color="구분",
        barmode="group",
        labels={"investor_type": "투자자"},
        color_discrete_map={"매수": "#ef553b", "매도": "#636efa"},
    )
    fig_bar.update_layout(height=350)
    st.plotly_chart(fig_bar, use_container_width=True)

    pct_cols = latest[["investor_type", "buy_억", "sell_억", "net_억"]].copy()
    total_buy = pct_cols["buy_억"].sum()
    total_sell = pct_cols["sell_억"].sum()
    pct_cols["매수비중(%)"] = (pct_cols["buy_억"] / total_buy * 100) if total_buy else 0
    pct_cols["매도비중(%)"] = (pct_cols["sell_억"] / total_sell * 100) if total_sell else 0
    pct_cols = pct_cols.rename(columns={"investor_type": "투자자", "buy_억": "매수(억)", "sell_억": "매도(억)", "net_억": "순매수(억)"})
    pct_cols = pct_cols[["투자자", "매수비중(%)", "매도비중(%)", "매수(억)", "매도(억)", "순매수(억)"]]
    pct_cols = pct_cols.sort_values("매수(억)", ascending=False)
    st.dataframe(
        pct_cols.style.format({
            "매수비중(%)": "{:.1f}",
            "매도비중(%)": "{:.1f}",
            "매수(억)": "{:,.0f}",
            "매도(억)": "{:,.0f}",
            "순매수(억)": "{:+,.0f}",
        }),
        use_container_width=True,
        hide_index=True,
    )

    # --- 기간 ---
    st.divider()

    st.subheader(f"{market} 매수/매도금액 추이")
    trade_data = mdf.melt(
        id_vars=["date", "investor_type"],
        value_vars=["buy_억", "sell_억"],
        var_name="구분", value_name="금액(억원)",
    )
    trade_data["구분"] = trade_data["구분"].map({"buy_억": "매수", "sell_억": "매도"})
    fig_trade = px.line(
        trade_data, x="date", y="금액(억원)", color="investor_type",
        line_dash="구분",
        labels={"date": "날짜", "investor_type": "투자자"},
    )
    fig_trade.update_layout(hovermode="x unified", height=400)
    st.plotly_chart(fig_trade, use_container_width=True)

    st.subheader(f"{market} 순매수금액 추이")
    fig_line = px.line(
        mdf, x="date", y="net_억", color="investor_type",
        labels={"date": "날짜", "net_억": "순매수 (억원)", "investor_type": "투자자"},
    )
    fig_line.update_layout(hovermode="x unified", height=400)
    fig_line.add_hline(y=0, line_dash="dash", line_color="gray", opacity=0.5)
    st.plotly_chart(fig_line, use_container_width=True)

    st.subheader(f"{market} 순매수 누적 ({start_date} ~ {end_date})")
    cumul = mdf.groupby("investor_type")["net_억"].sum().reset_index()
    cumul = cumul.sort_values("net_억")
    fig_cumul = px.bar(
        cumul, x="net_억", y="investor_type", orientation="h",
        labels={"net_억": "순매수 누적 (억원)", "investor_type": "투자자"},
        color="net_억",
        color_continuous_scale=["#636efa", "#eeeeee", "#ef553b"],
        color_continuous_midpoint=0,
    )
    fig_cumul.update_layout(height=300, showlegend=False)
    st.plotly_chart(fig_cumul, use_container_width=True)


def render_combined(fdf: pd.DataFrame) -> None:
    """통합 비교 뷰."""
    latest_date = fdf["date"].max()
    latest = fdf[fdf["date"] == latest_date]

    # --- 당일: 순매수 시장 비교 (facet + 그라디언트) ---
    st.subheader(f"시장별 순매수 비교 ({latest_date})")
    latest = latest.copy()
    latest["색상"] = latest["net_억"].apply(lambda x: "순매수" if x >= 0 else "순매도")
    fig_net = px.bar(
        latest, x="investor_type", y="net_억", color="색상",
        facet_col="market",
        color_discrete_map={"순매수": "#ef553b", "순매도": "#636efa"},
        labels={"investor_type": "투자자", "net_억": "순매수 (억원)"},
    )
    fig_net.update_layout(height=400)
    fig_net.add_hline(y=0, line_dash="dash", line_color="gray", opacity=0.5)
    fig_net.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
    st.plotly_chart(fig_net, use_container_width=True)

    # --- 당일: 매수/매도 금액 비교 (facet) ---
    col_buy, col_sell = st.columns(2)
    with col_buy:
        st.subheader(f"시장별 매수금액 ({latest_date})")
        fig_buy = px.bar(
            latest, x="investor_type", y="buy_억", color="market",
            barmode="group",
            labels={"investor_type": "투자자", "buy_억": "매수 (억원)", "market": "시장"},
            color_discrete_sequence=px.colors.qualitative.Set2,
        )
        fig_buy.update_layout(height=350)
        st.plotly_chart(fig_buy, use_container_width=True)
    with col_sell:
        st.subheader(f"시장별 매도금액 ({latest_date})")
        fig_sell = px.bar(
            latest, x="investor_type", y="sell_억", color="market",
            barmode="group",
            labels={"investor_type": "투자자", "sell_억": "매도 (억원)", "market": "시장"},
            color_discrete_sequence=px.colors.qualitative.Set2,
        )
        fig_sell.update_layout(height=350)
        st.plotly_chart(fig_sell, use_container_width=True)

    # --- 당일: 매수/매도 테이블 (시장 포함, 비중 직접 계산) ---
    tbl = latest[["market", "investor_type", "buy_억", "sell_억", "net_억"]].copy()
    for mkt in tbl["market"].unique():
        mask = tbl["market"] == mkt
        total_buy = tbl.loc[mask, "buy_억"].sum()
        total_sell = tbl.loc[mask, "sell_억"].sum()
        tbl.loc[mask, "매수비중(%)"] = (tbl.loc[mask, "buy_억"] / total_buy * 100) if total_buy else 0
        tbl.loc[mask, "매도비중(%)"] = (tbl.loc[mask, "sell_억"] / total_sell * 100) if total_sell else 0
    tbl = tbl.rename(columns={"market": "시장", "investor_type": "투자자", "buy_억": "매수(억)", "sell_억": "매도(억)", "net_억": "순매수(억)"})
    tbl = tbl[["시장", "투자자", "매수비중(%)", "매도비중(%)", "매수(억)", "매도(억)", "순매수(억)"]]
    tbl = tbl.sort_values(["시장", "매수(억)"], ascending=[True, False])
    st.dataframe(
        tbl.style.format({
            "매수비중(%)": "{:.1f}",
            "매도비중(%)": "{:.1f}",
            "매수(억)": "{:,.0f}",
            "매도(억)": "{:,.0f}",
            "순매수(억)": "{:+,.0f}",
        }),
        use_container_width=True,
        hide_index=True,
    )

    # --- 기간: 매수/매도 추이 (시장별 facet) ---
    st.divider()
    st.subheader("매수/매도금액 추이 (시장별)")
    trade_data = fdf.melt(
        id_vars=["date", "market", "investor_type"],
        value_vars=["buy_억", "sell_억"],
        var_name="구분", value_name="금액(억원)",
    )
    trade_data["구분"] = trade_data["구분"].map({"buy_억": "매수", "sell_억": "매도"})
    fig_trade = px.line(
        trade_data, x="date", y="금액(억원)", color="investor_type",
        line_dash="구분", facet_col="market",
        labels={"date": "날짜", "investor_type": "투자자"},
    )
    fig_trade.update_layout(hovermode="x unified", height=400)
    fig_trade.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
    st.plotly_chart(fig_trade, use_container_width=True)

    st.subheader("순매수금액 추이 (시장별)")
    fig_line = px.line(
        fdf, x="date", y="net_억", color="investor_type",
        facet_col="market",
        labels={"date": "날짜", "net_억": "순매수 (억원)", "investor_type": "투자자"},
    )
    fig_line.update_layout(hovermode="x unified", height=400)
    fig_line.add_hline(y=0, line_dash="dash", line_color="gray", opacity=0.5)
    fig_line.for_each_annotation(lambda a: a.update(text=a.text.split("=")[-1]))
    st.plotly_chart(fig_line, use_container_width=True)

    # --- 기간: 순매수 누적 (시장별 facet) ---
    st.subheader(f"순매수 누적 비교 ({start_date} ~ {end_date})")
    cumul = fdf.groupby(["market", "investor_type"])["net_억"].sum().reset_index()
    fig_cumul = px.bar(
        cumul, x="net_억", y="investor_type", color="market",
        orientation="h", barmode="group",
        labels={"net_억": "순매수 누적 (억원)", "investor_type": "투자자", "market": "시장"},
    )
    fig_cumul.update_layout(height=350)
    st.plotly_chart(fig_cumul, use_container_width=True)


# --- 렌더링 ---
if view_mode == "시장별 탭":
    tabs = st.tabs(selected_markets)
    for tab, market in zip(tabs, selected_markets):
        with tab:
            render_market(filtered[filtered["market"] == market], market)
else:
    render_combined(filtered)
