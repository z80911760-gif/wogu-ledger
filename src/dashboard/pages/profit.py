"""利润核算页面"""

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from sqlalchemy.orm import Session
from datetime import date, timedelta

from src.finance.profit import calculate_profit
from src.finance.cost_allocator import CostAllocator
from src.alerts.margin import check_margin, AlertLevel


def render_profit(session: Session):
    st.title("📊 利润核算")
    st.caption("实时利润计算 + 费用分摊分析")

    tab1, tab2 = st.tabs(["🧮 实时计算器", "📈 SKU利润明细"])

    with tab1:
        _render_calculator(session)

    with tab2:
        _render_sku_profit(session)


def _render_calculator(session: Session):
    st.subheader("🧮 单品利润计算器")
    st.caption("输入数字查看纯利和纯利率 — 实时计算")

    c1, c2, c3, c4 = st.columns(4)
    sales = c1.number_input("销售额", value=10000.0, step=100.0)
    refunds = c1.number_input("退款", value=0.0, step=100.0)
    cost = c2.number_input("采购成本", value=4000.0, step=100.0)
    platform = c2.number_input("平台扣点", value=500.0, step=10.0)
    shipping = c3.number_input("运费", value=300.0, step=10.0)
    marketing = c3.number_input("推广费", value=800.0, step=10.0)
    labor = c4.number_input("人工分摊", value=1000.0, step=100.0)
    rent = c4.number_input("场地分摊", value=500.0, step=100.0)
    other = st.number_input("其他固定成本", value=200.0, step=100.0)

    result = calculate_profit(
        total_sales=sales, total_refunds=refunds,
        total_cost=cost, platform_fees=platform,
        shipping_cost=shipping, marketing_cost=marketing,
        labor_cost=labor, rent_cost=rent, other_fixed=other,
    )

    st.divider()

    # 利润卡片
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("净销售额", f"¥{result.net_sales:,.2f}")
    m2.metric("纯利", f"¥{result.net_profit:,.2f}")

    margin_display = f"{result.profit_margin:.1f}%"
    m3.metric("纯利率", margin_display)

    alert = check_margin("产品", 0, result.profit_margin)
    if alert.alert_level == AlertLevel.HIGH_PROFIT:
        m4.success(alert.suggestion)
    elif alert.alert_level == AlertLevel.LOW_PROFIT:
        m4.warning(alert.suggestion)
    elif alert.alert_level == AlertLevel.LOSS:
        m4.error(alert.suggestion)
    else:
        m4.info(alert.suggestion)

    # 支出构成
    st.subheader("📈 支出构成")
    expense_data = {
        "采购成本": result.total_cost, "平台扣点": result.platform_fees,
        "运费": result.shipping_cost, "推广费": result.marketing_cost,
        "人工": result.labor_cost, "场地": result.rent_cost, "其他": result.other_fixed,
    }
    expenses_df = pd.DataFrame({
        "项目": list(expense_data.keys()),
        "金额": list(expense_data.values()),
    })
    expenses_df["占比%"] = (expenses_df["金额"] / expenses_df["金额"].sum() * 100).round(1)
    expenses_df = expenses_df.sort_values("金额", ascending=True)

    col_chart, col_table = st.columns([3, 2])
    with col_chart:
        # 横向条形图,分类标签自然横排,中文不会被挤成竖排
        fig = go.Figure(go.Bar(
            x=expenses_df["金额"], y=expenses_df["项目"], orientation="h",
            marker=dict(color="#4F8EF7"),
            text=[f"¥{v:,.0f}" for v in expenses_df["金额"]],
            textposition="outside",
            hovertemplate="%{y}: ¥%{x:,.2f}<extra></extra>",
        ))
        fig.update_layout(
            height=max(220, 36 * len(expenses_df) + 40),
            margin=dict(l=10, r=40, t=10, b=10),
            plot_bgcolor="white", paper_bgcolor="rgba(0,0,0,0)",
            xaxis=dict(showgrid=True, gridcolor="#eef1f6", zeroline=False),
            yaxis=dict(showgrid=False),
            showlegend=False,
            font=dict(family='-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif', size=13),
        )
        st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
    with col_table:
        st.dataframe(expenses_df, use_container_width=True, hide_index=True)


def _render_sku_profit(session: Session):
    st.subheader("📈 SKU利润明细")

    end_date = st.date_input("截止日期", value=date.today())
    start_date = st.date_input("开始日期", value=end_date - timedelta(days=30))

    if start_date > end_date:
        st.error("开始日期不能晚于截止日期")
        return

    if st.button("🔍 查询", type="primary"):
        allocator = CostAllocator(session)
        with st.spinner("正在计算费用分摊..."):
            allocations = allocator.allocate_by_date_range(start_date, end_date)

        if not allocations:
            st.info("该期间内没有销售数据")
            return

        # 汇总指标
        total_sales = sum(a.total_sales for a in allocations)
        total_profit = sum(a.net_profit for a in allocations)
        avg_margin = sum(a.profit_margin for a in allocations if a.net_sales > 0) / max(len([a for a in allocations if a.net_sales > 0]), 1)

        m1, m2, m3 = st.columns(3)
        m1.metric("总销售额", f"¥{total_sales:,.2f}")
        m2.metric("总纯利", f"¥{total_profit:,.2f}")
        m3.metric("平均利润率", f"{avg_margin:.1f}%")

        st.divider()

        # 明细表
        data = []
        for a in allocations[:50]:
            data.append({
                "SKU": a.sku_title[:30],
                "销售额": f"¥{a.total_sales:,.0f}",
                "退款": f"¥{a.total_refunds:,.0f}",
                "采购成本": f"¥{a.purchase_cost:,.0f}",
                "平台扣点": f"¥{a.platform_fee:,.0f}",
                "推广公摊": f"¥{a.marketing_share:,.0f}",
                "固定公摊": f"¥{a.fixed_cost_share:,.0f}",
                "纯利": f"¥{a.net_profit:,.0f}",
                "利润率": f"{a.profit_margin:.1f}%",
            })

        st.dataframe(
            pd.DataFrame(data),
            use_container_width=True,
            height=500,
            hide_index=True,
        )