"""每日运营报告页面"""

import streamlit as st
from sqlalchemy.orm import Session
from datetime import date, timedelta

from src.orchestrator.daily_job import DailyJob, format_report


def render_daily_report(session: Session):
    st.title("📋 每日运营报告")
    st.caption("自动汇总销售、利润、匹配、预警")

    # ── 日期选择 ──
    col_date, col_action = st.columns([3, 1])
    with col_date:
        target_date = st.date_input("选择日期", value=date.today())
    with col_action:
        st.write("")
        run_btn = st.button("🚀 生成报告", type="primary", use_container_width=True)

    if run_btn:
        with st.spinner(f"正在生成 {target_date} 报告..."):
            job = DailyJob(session)
            report = job.run(target_date)

        # ── KPI 卡片 ──
        st.divider()
        m1, m2, m3, m4, m5 = st.columns(5)
        m1.metric("📋 订单数", report.total_orders)
        m2.metric("💰 销售额", f"¥{report.total_sales:,.0f}")
        m3.metric("📦 退货数", report.total_returns)
        m4.metric("💵 纯利润", f"¥{report.total_profit:,.0f}")
        m5.metric("📊 利润率", f"{report.avg_margin:.1f}%")

        st.divider()

        # ── 匹配状态 ──
        col_left, col_right = st.columns(2)
        with col_left:
            st.subheader("🔗 匹配状态")
            st.metric("已匹配", report.matched_count)
            st.metric("未匹配", report.unmatched_count)

        with col_right:
            st.subheader("📊 成本分析")
            if report.sku_allocations:
                import plotly.graph_objects as go
                cost_summary = {
                    "净收入": report.total_revenue,
                    "总成本": report.total_cost,
                    "纯利润": report.total_profit,
                }
                items = list(cost_summary.keys())
                values = list(cost_summary.values())
                colors = ["#22c55e", "#fbbf24", "#4F8EF7"]
                fig = go.Figure(go.Bar(
                    x=values, y=items, orientation="h",
                    marker=dict(color=colors),
                    text=[f"¥{v:,.0f}" for v in values],
                    textposition="outside",
                    hovertemplate="%{y}: ¥%{x:,.2f}<extra></extra>",
                ))
                fig.update_layout(
                    height=220, margin=dict(l=10, r=40, t=10, b=10),
                    plot_bgcolor="white", paper_bgcolor="rgba(0,0,0,0)",
                    xaxis=dict(showgrid=True, gridcolor="#eef1f6", zeroline=False),
                    yaxis=dict(showgrid=False),
                    showlegend=False,
                    font=dict(family='-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif', size=13),
                )
                st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})

        # ── 预警 ──
        st.divider()
        st.subheader("⚠️ 预警")

        if report.high_profit_skus:
            with st.expander(f"🔥 高利润产品 ({len(report.high_profit_skus)} 个) — 加大推广", expanded=True):
                for s in report.high_profit_skus:
                    st.success(s)

        if report.low_profit_skus:
            with st.expander(f"⚡ 低利润预警 ({len(report.low_profit_skus)} 个) — 需要关注", expanded=True):
                for s in report.low_profit_skus:
                    st.warning(s)

        if report.loss_skus:
            with st.expander(f"🚨 亏损产品 ({len(report.loss_skus)} 个) — 立即处理", expanded=True):
                for s in report.loss_skus:
                    st.error(s)

        if report.dead_stock_alerts:
            with st.expander(f"💀 死货预警 ({len(report.dead_stock_alerts)} 个)", expanded=True):
                for s in report.dead_stock_alerts:
                    st.warning(s)

        if not any([report.high_profit_skus, report.low_profit_skus, report.loss_skus, report.dead_stock_alerts]):
            st.info("✅ 没有需要预警的项目")

        # ── 错误 ──
        if report.errors:
            st.divider()
            with st.expander(f"❌ 错误 ({len(report.errors)})"):
                for e in report.errors:
                    st.error(e)

        # ── 文本报告 ──
        st.divider()
        with st.expander("📄 纯文本报告"):
            st.code(format_report(report), language="text")

    else:
        # 显示说明
        st.info("👆 选择日期后点击「生成报告」按钮，自动执行完整的每日调度流程")

        st.markdown("""
        ### 📋 报告包含以下内容：
        
        1. **销售数据** — 当日订单数、销售额、退货数、退款额
        2. **利润分析** — 净收入、总成本、纯利润、平均利润率
        3. **产品匹配** — 自动匹配新SKU和供应商报价
        4. **预警检查** — 高利润产品（≥30%）、低利润预警（<10%）、亏损产品、死货
        
        ### 🔄 自动化流程：
        
        ```
        拉订单 → 更新销售 → 重新匹配 → 费用分摊 → 利润计算 → 跑预警 → 生成报告
        ```
        """)

    # ── 历史报告 ──
    st.divider()
    st.subheader("📅 最近报告")
    st.caption("过去7天的报告摘要")

    for i in range(7):
        d = date.today() - timedelta(days=i)
        st.caption(f"📅 {d} — 暂无报告（点击上方按钮生成）")