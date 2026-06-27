"""预警中心页面"""

import streamlit as st
from sqlalchemy.orm import Session
from datetime import date, timedelta

from src.alerts.dead_stock import check_dead_stock
from src.finance.cost_allocator import CostAllocator


def render_alerts(session: Session):
    st.title("⚠️ 预警中心")

    tab1, tab2 = st.tabs(["📉 利润率预警", "💀 死货预警"])

    with tab1:
        _render_margin_alerts(session)

    with tab2:
        _render_dead_stock(session)


def _render_margin_alerts(session: Session):
    st.subheader("📉 利润率预警")
    st.caption("纯利 ≥ 30% → 加大推广 | ≤ 10% → 预警 | < 0% → 亏损")

    st.markdown("""
    <div style="display:flex;gap:16px;margin-bottom:24px">
        <div style="flex:1;background:linear-gradient(135deg,#11998e,#38ef7d);border-radius:12px;padding:20px;color:white">
            <div style="font-size:24px;font-weight:700">🔥 高利润</div>
            <div style="font-size:14px;opacity:0.9">利润率 ≥ 30%</div>
            <div style="font-size:12px;margin-top:8px;opacity:0.8">建议：加大推广力度，抢占市场</div>
        </div>
        <div style="flex:1;background:linear-gradient(135deg,#f2994a,#f2c94c);border-radius:12px;padding:20px;color:white">
            <div style="font-size:24px;font-weight:700">⚠️ 低利润</div>
            <div style="font-size:14px;opacity:0.9">利润率 < 10%</div>
            <div style="font-size:12px;margin-top:8px;opacity:0.8">预警：检查成本，考虑提价或换供应商</div>
        </div>
        <div style="flex:1;background:linear-gradient(135deg,#eb5757,#f2994a);border-radius:12px;padding:20px;color:white">
            <div style="font-size:24px;font-weight:700">🚨 亏损</div>
            <div style="font-size:14px;opacity:0.9">利润率 < 0%</div>
            <div style="font-size:12px;margin-top:8px;opacity:0.8">立即处理：停止推广或下架产品</div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    # 实时检测
    st.divider()
    st.subheader("🔍 实时检测")

    end_date = st.date_input("查询截止日期", value=date.today(), key="alert_end")
    start_date = st.date_input("查询开始日期", value=end_date - timedelta(days=30), key="alert_start")

    if st.button("🔍 检测预警", type="primary"):
        allocator = CostAllocator(session)
        with st.spinner("正在分析..."):
            allocations = allocator.allocate_by_date_range(start_date, end_date)

        high = [a for a in allocations if a.profit_margin >= 30]
        low = [a for a in allocations if 0 < a.profit_margin < 10]
        loss = [a for a in allocations if a.profit_margin < 0]

        if high:
            st.success(f"🔥 高利润产品 ({len(high)} 个) — 建议加大推广")
            for a in high[:10]:
                st.caption(f"  ✅ {a.sku_title[:40]} — 利润率 {a.profit_margin:.1f}% — 纯利 ¥{a.net_profit:.0f}")

        if low:
            st.warning(f"⚠️ 低利润预警 ({len(low)} 个) — 需关注成本")
            for a in low[:10]:
                st.caption(f"  ⚡ {a.sku_title[:40]} — 利润率 {a.profit_margin:.1f}% — 纯利 ¥{a.net_profit:.0f}")

        if loss:
            st.error(f"🚨 亏损产品 ({len(loss)} 个) — 立即处理")
            for a in loss[:10]:
                st.caption(f"  ❌ {a.sku_title[:40]} — 亏损 {a.profit_margin:.1f}% — 净亏 ¥{a.net_profit:.0f}")

        if not high and not low and not loss:
            st.info("该期间内没有触发预警的产品")


def _render_dead_stock(session: Session):
    st.subheader("💀 死货预警")
    st.caption("90天无销售 或 库存 > 月销量3倍 → 预警")

    st.markdown("""
    <div style="background:#fff3cd;border:1px solid #ffc107;border-radius:8px;padding:16px;margin-bottom:16px">
        <b>💡 死货判定规则：</b>
        <ul style="margin:8px 0 0 0;padding-left:20px">
            <li>超过90天无销售记录 → 死货预警</li>
            <li>当前库存 > 月均销量 × 3 → 库存积压预警</li>
        </ul>
    </div>
    """, unsafe_allow_html=True)

    from src.models import ShopSku

    skus = session.query(ShopSku).all()
    if not skus:
        st.info("还没有店铺SKU数据，请先导入")
        return

    alerts = []
    for sku in skus:
        alert = check_dead_stock(
            sku.taobao_title, sku.id,
            sku.stock_qty or 0,
            sku.last_sale_date or "2026-01-01",
            sku.monthly_avg_sales or 0,
        )
        if alert:
            alerts.append(alert)

    if not alerts:
        st.success(f"✅ 全部 {len(skus)} 个SKU库存健康，无死货预警")
        return

    st.warning(f"⚠️ 共 {len(alerts)} 个SKU触发死货预警（共 {len(skus)} 个SKU）")
    for alert in sorted(alerts, key=lambda a: a.days_in_stock, reverse=True):
        st.warning(f"⚠️ **{alert.product_name}** — {alert.suggestion}")