"""
마케팅 DB 기반 Streamlit 대시보드 (로그인: SHA-256, 3회 실패 시 5분 잠금)
실행: streamlit run app.py
"""
from __future__ import annotations

import hashlib
import sqlite3
import time
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

st.set_page_config(
    page_title="마케팅 성과 대시보드",
    layout="wide",
    initial_sidebar_state="expanded",
)

DB_PATH = Path(__file__).resolve().parent / "marketing.db"

# 로그인 (비밀번호 admin1234의 SHA-256 해시)
ADMIN_ID = "admin"
ADMIN_PASSWORD_HASH = hashlib.sha256("admin1234".encode("utf-8")).hexdigest()

MAX_FAILED_ATTEMPTS = 3
LOCKOUT_SECONDS = 300

# 메인: 캠페인 매출 원차트 표시 순서 (DB `channel` 값과 동일)
CHANNEL_PIE_ORDER = [
    "Naver SA",
    "Meta Ads",
    "Google Ads",
    "Kakao Moment",
    "TikTok Ads",
]


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def init_session() -> None:
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if "failed_attempts" not in st.session_state:
        st.session_state.failed_attempts = 0
    if "lock_until" not in st.session_state:
        st.session_state.lock_until = 0.0


@st.cache_data(ttl=60)
def load_report() -> pd.DataFrame | None:
    if not DB_PATH.exists():
        return None
    conn = sqlite3.connect(DB_PATH)
    try:
        df = pd.read_sql_query("SELECT date, channel, campaign, impressions, clicks, cost, conversions, revenue FROM daily_report", conn)
    finally:
        conn.close()
    return df


def render_login() -> None:
    st.title("마케팅 성과 대시보드")
    st.caption("로그인 후 대시보드를 이용할 수 있습니다.")

    now = time.time()
    if now < st.session_state.lock_until:
        remain = int(st.session_state.lock_until - now)
        mm, ss = remain // 60, remain % 60
        st.error(f"로그인이 제한되었습니다. **{mm}분 {ss}초** 후 다시 시도하세요.")
        return

    with st.form("login_form", clear_on_submit=False):
        user_id = st.text_input("ID", autocomplete="username")
        password = st.text_input("비밀번호", type="password", autocomplete="current-password")
        submitted = st.form_submit_button("로그인", type="primary")

    if not submitted:
        return

    if not user_id or not password:
        st.warning("ID와 비밀번호를 입력하세요.")
        return

    ok = user_id == ADMIN_ID and _sha256_hex(password) == ADMIN_PASSWORD_HASH
    if ok:
        st.session_state.authenticated = True
        st.session_state.failed_attempts = 0
        st.session_state.lock_until = 0.0
        st.rerun()
        return

    st.session_state.failed_attempts += 1
    remaining = MAX_FAILED_ATTEMPTS - st.session_state.failed_attempts

    if st.session_state.failed_attempts >= MAX_FAILED_ATTEMPTS:
        st.session_state.lock_until = time.time() + LOCKOUT_SECONDS
        st.session_state.failed_attempts = 0
        st.error("3회 이상 로그인에 실패하여 **5분간** 로그인할 수 없습니다.")
        st.rerun()
        return

    st.error(f"ID 또는 비밀번호가 올바르지 않습니다. (남은 시도: **{remaining}**회)")


def render_dashboard(df: pd.DataFrame) -> None:
    st.title("광고 · 캠페인 성과")
    st.sidebar.header("필터")

    if st.sidebar.button("로그아웃", use_container_width=True):
        st.session_state.authenticated = False
        st.rerun()

    df["date"] = pd.to_datetime(df["date"])
    d_min = df["date"].min().date()
    d_max = df["date"].max().date()

    date_range = st.sidebar.date_input(
        "기간",
        value=(d_min, d_max),
        min_value=d_min,
        max_value=d_max,
    )

    if isinstance(date_range, tuple) and len(date_range) == 2:
        start, end = date_range[0], date_range[1]
    else:
        start = end = date_range

    channels = sorted(df["channel"].unique())
    campaigns_all = sorted(df["campaign"].unique())

    sel_channels = st.sidebar.multiselect("채널", channels, default=channels)
    sub = df[df["channel"].isin(sel_channels)] if sel_channels else df
    camp_opts = sorted(sub["campaign"].unique()) if not sub.empty else campaigns_all
    sel_campaigns = st.sidebar.multiselect("캠페인", camp_opts, default=camp_opts)

    f = df.copy()
    f = f[(f["date"].dt.date >= start) & (f["date"].dt.date <= end)]
    if sel_channels:
        f = f[f["channel"].isin(sel_channels)]
    if sel_campaigns:
        f = f[f["campaign"].isin(sel_campaigns)]

    if f.empty:
        st.info("선택한 필터에 맞는 데이터가 없습니다.")
        return

    total_cost = int(f["cost"].sum())
    total_rev = int(f["revenue"].sum())
    total_conv = int(f["conversions"].sum())
    roas = total_rev / total_cost if total_cost else 0.0
    total_clicks = int(f["clicks"].sum())
    ctr = (total_clicks / f["impressions"].sum() * 100) if f["impressions"].sum() else 0.0

    m1, m2, m3, m4, m5 = st.columns(5)
    m1.metric("총 비용", f"{total_cost:,}원")
    m2.metric("총 매출", f"{total_rev:,}원")
    m3.metric("ROAS", f"{roas:.2f}")
    m4.metric("전환수", f"{total_conv:,}")
    m5.metric("CTR", f"{ctr:.2f}%")

    f_day = f.assign(일자=f["date"].dt.strftime("%Y-%m-%d"))
    daily = f_day.groupby("일자", as_index=False).agg(
        cost=("cost", "sum"),
        revenue=("revenue", "sum"),
        conversions=("conversions", "sum"),
    )

    c_left, c_right = st.columns(2)
    with c_left:
        fig_line = px.line(
            daily,
            x="일자",
            y=["cost", "revenue"],
            markers=True,
            title="일별 비용 · 매출 추이",
            labels={"value": "금액 (원)", "variable": "항목", "일자": "날짜"},
        )
        fig_line.update_layout(legend_title_text="")
        st.plotly_chart(fig_line, use_container_width=True)

    with c_right:
        by_ch = f.groupby("channel", as_index=False).agg(revenue=("revenue", "sum"), cost=("cost", "sum"))
        fig_bar = px.bar(
            by_ch,
            x="channel",
            y="revenue",
            title="채널별 매출",
            labels={"channel": "채널", "revenue": "매출 (원)"},
        )
        st.plotly_chart(fig_bar, use_container_width=True)

    st.subheader("채널별 캠페인 매출 구성 (원차트)")
    st.caption("사이드바 필터(기간·채널·캠페인)가 적용된 데이터 기준입니다.")

    pie_palette = px.colors.qualitative.Set2
    row_a = st.columns(3)
    row_b = st.columns(2)
    pie_slots = [row_a[0], row_a[1], row_a[2], row_b[0], row_b[1]]

    for slot, ch_name in zip(pie_slots, CHANNEL_PIE_ORDER):
        with slot:
            part = f[f["channel"] == ch_name]
            camp_rev = part.groupby("campaign", as_index=False)["revenue"].sum()
            camp_rev = camp_rev[camp_rev["revenue"] > 0]

            if camp_rev.empty:
                st.markdown(f"**{ch_name}**")
                st.info("표시할 매출 데이터가 없습니다.")
                continue

            fig_pie = px.pie(
                camp_rev,
                names="campaign",
                values="revenue",
                hole=0.35,
                color_discrete_sequence=pie_palette,
            )
            fig_pie.update_traces(textposition="inside", textinfo="percent+label")
            fig_pie.update_layout(
                showlegend=True,
                legend=dict(orientation="h", yanchor="bottom", y=-0.35, x=0.5, xanchor="center"),
                margin=dict(t=40, b=80, l=20, r=20),
                title=dict(text=f"{ch_name} · 캠페인별 매출 비중", x=0.5, xanchor="center"),
            )
            st.plotly_chart(fig_pie, use_container_width=True)

    st.subheader("상세 데이터")
    show = (
        f.assign(일자=f["date"].dt.strftime("%Y-%m-%d"))
        .groupby("일자", as_index=False)
        .agg(
            노출=("impressions", "sum"),
            클릭=("clicks", "sum"),
            비용=("cost", "sum"),
            전환=("conversions", "sum"),
            매출=("revenue", "sum"),
        )
    )
    st.dataframe(show.sort_values("일자"), use_container_width=True, hide_index=True)


def main() -> None:
    init_session()

    if not st.session_state.authenticated:
        render_login()
        return

    df = load_report()
    if df is None:
        st.error(f"DB를 찾을 수 없습니다. `marketing.db`를 앱과 같은 폴더에 두세요.\n경로: `{DB_PATH}`")
        return
    if df.empty:
        st.warning("daily_report 테이블에 데이터가 없습니다.")
        return

    render_dashboard(df)


if __name__ == "__main__":
    main()
