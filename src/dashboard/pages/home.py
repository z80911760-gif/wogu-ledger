"""首页概览 — 数据总览仪表板"""

import streamlit as st
import plotly.graph_objects as go
from sqlalchemy.orm import Session
import pandas as pd

from src.models import Supplier, SupplierQuote, Product, ShopSku, Order, MatchRecord


def _horizontal_bar(categories, values, color="#4F8EF7", height=280):
    """生成横向条形图,X轴是数值,Y轴是分类(分类标签自然横排,中文不会被挤成竖排)"""
    fig = go.Figure(
        go.Bar(
            x=values, y=categories, orientation="h",
            marker=dict(color=color),
            text=values, textposition="outside",
            hovertemplate="%{y}: %{x}<extra></extra>",
        )
    )
    fig.update_layout(
        height=height,
        margin=dict(l=10, r=20, t=10, b=10),
        plot_bgcolor="white",
        paper_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(showgrid=True, gridcolor="#eef1f6", zeroline=False),
        yaxis=dict(showgrid=False, autorange="reversed"),
        showlegend=False,
        font=dict(family='-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif', size=13),
    )
    return fig


def _stacked_horizontal_bar(categories, matched, unmatched, height=200):
    """生成横向堆叠条形图(已匹配/未匹配对比)"""
    fig = go.Figure()
    fig.add_trace(go.Bar(
        x=matched, y=categories, orientation="h", name="已匹配",
        marker=dict(color="#22c55e"),
        text=matched, textposition="inside",
        hovertemplate="%{y} · 已匹配: %{x}<extra></extra>",
    ))
    fig.add_trace(go.Bar(
        x=unmatched, y=categories, orientation="h", name="未匹配",
        marker=dict(color="#fbbf24"),
        text=unmatched, textposition="inside",
        hovertemplate="%{y} · 未匹配: %{x}<extra></extra>",
    ))
    fig.update_layout(
        height=height, barmode="stack",
        margin=dict(l=10, r=20, t=10, b=10),
        plot_bgcolor="white", paper_bgcolor="rgba(0,0,0,0)",
        xaxis=dict(showgrid=True, gridcolor="#eef1f6", zeroline=False),
        yaxis=dict(showgrid=False, autorange="reversed"),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
        font=dict(family='-apple-system, "PingFang SC", "Microsoft YaHei", sans-serif', size=13),
    )
    return fig


def render_home(session: Session):
    st.title("🏠 渥古灯饰 · 运营总览")
    st.caption("系统核心数据一览，掌控全局")

    # ── KPI 卡片 ──
    col1, col2, col3, col4, col5 = st.columns(5)

    product_count = session.query(Product).filter(Product.status == "active").count()
    quote_count = session.query(SupplierQuote).count()
    sku_count = session.query(ShopSku).count()
    matched_count = session.query(ShopSku).filter(ShopSku.product_id.isnot(None)).count()
    supplier_count = session.query(Supplier).count()

    col1.metric("📦 统一产品", product_count, delta=None)
    col2.metric("🏭 供应商报价", quote_count)
    col3.metric(
        "🛒 店铺SKU",
        sku_count,
        delta=f"{matched_count}/{sku_count} 已匹配" if sku_count > 0 else None,
    )
    col4.metric("🏢 供应商", supplier_count)
    col5.metric("📋 订单", session.query(Order).count())

    st.divider()

    # ── 匹配状态 ──
    col_left, col_right = st.columns([1, 1])

    with col_left:
        st.subheader("🔗 匹配状态")
        unmatched_skus = sku_count - matched_count
        unmatched_quotes = session.query(SupplierQuote).filter(
            SupplierQuote.product_id.is_(None)
        ).count()

        categories = ["店铺SKU", "供应商报价"]
        matched = [matched_count, quote_count - unmatched_quotes]
        unmatched = [unmatched_skus, unmatched_quotes]
        st.plotly_chart(
            _stacked_horizontal_bar(categories, matched, unmatched),
            use_container_width=True,
            config={"displayModeBar": False},
        )

        if unmatched_quotes > 0 or unmatched_skus > 0:
            st.info(f"📌 还有 {unmatched_quotes} 个供应商报价和 {unmatched_skus} 个店铺SKU未匹配，请到「🔄 智能匹配」页面处理")

    with col_right:
        st.subheader("📊 产品风格分布")
        # 风格分布
        styles = session.query(SupplierQuote.style).filter(
            SupplierQuote.style.isnot(None)
        ).all()
        style_counts = {}
        for s in styles:
            val = s[0] if s[0] else "其他"
            style_counts[val] = style_counts.get(val, 0) + 1
        if style_counts:
            # 按数量降序排列
            sorted_items = sorted(style_counts.items(), key=lambda x: x[1], reverse=True)
            cats = [k for k, _ in sorted_items]
            vals = [v for _, v in sorted_items]
            st.plotly_chart(
                _horizontal_bar(cats, vals, height=max(200, 36 * len(cats) + 40)),
                use_container_width=True,
                config={"displayModeBar": False},
            )
        else:
            st.info("还没有产品风格数据")

    # ── 最近活动 ──
    st.divider()
    st.subheader("📋 最近匹配记录")

    recent_matches = session.query(MatchRecord).order_by(
        MatchRecord.created_at.desc()
    ).limit(10).all()

    if recent_matches:
        rows = []
        for m in recent_matches:
            product = session.query(Product).get(m.product_id)
            rows.append({
                "时间": m.created_at.strftime("%m-%d %H:%M") if m.created_at else "",
                "产品": product.name[:30] if product else "—",
                "来源": m.source_type,
                "置信度": f"{m.confidence:.0%}" if m.confidence else "—",
                "方法": m.match_method or "—",
                "确认": "✅" if m.verified else "⏳",
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else:
        st.info("还没有匹配记录，请先导入数据并执行匹配")