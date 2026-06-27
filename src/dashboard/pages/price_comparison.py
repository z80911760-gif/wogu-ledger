"""比价分析页面 — 多供应商比价 + 主次供应商选择"""

import streamlit as st
import pandas as pd
from sqlalchemy.orm import Session

from src.models import Product, SupplierQuote, Supplier
from src.finance.cost_allocator import get_product_profit_comparison
from datetime import date, timedelta


def render_price_comparison(session: Session):
    st.title("💰 比价分析")
    st.caption("同一产品多供应商比价，自动选择主次供应商")

    # ── 有多个供应商的产品 ──
    multi_products = _get_multi_supplier_products(session)

    if not multi_products:
        st.info("还没有多供应商产品。导入2个以上供应商的报价后，这里会自动出现比价。")
        return

    st.metric("多供应商产品", len(multi_products), "个产品有多家供应商")

    st.divider()

    for prod_id, prod_name, quote_count, quotes in multi_products:
        with st.container():
            st.markdown(f"### 📦 {prod_name}")
            st.caption(f"共 {quote_count} 家供应商报价")

            # 比价表格
            comp_data = []
            for q in quotes:
                supplier = session.query(Supplier).get(q.supplier_id)
                badge = "⭐ 主" if q.is_primary_supplier else ""
                comp_data.append({
                    "供应商": supplier.name if supplier else "",
                    "单价": f"¥{q.unit_price:.2f}",
                    "起订量": q.min_qty,
                    "库存": q.stock_available or "—",
                    "货期(天)": q.lead_time_days or "—",
                    "材质": q.material or "—",
                    "主次": badge,
                })

            df = pd.DataFrame(comp_data)
            st.dataframe(df, use_container_width=True, hide_index=True)

            # 操作按钮
            col1, col2 = st.columns(2)
            with col1:
                if st.button("🔄 自动定价分析", key=f"auto_price_{prod_id}"):
                    result = get_product_profit_comparison(
                        session, prod_id,
                        date.today() - timedelta(days=30),
                        date.today(),
                    )
                    st.json(result)

            with col2:
                # 手动设主供应商
                supplier_options = {f"[{q.id}] {session.query(Supplier).get(q.supplier_id).name} ¥{q.unit_price:.0f}": q
                                   for q in quotes}
                selected = st.selectbox(
                    "手动设主供应商",
                    ["自动"] + list(supplier_options.keys()),
                    key=f"primary_{prod_id}",
                )
                if selected != "自动" and st.button("✅ 确认设为主供应商", key=f"set_primary_{prod_id}"):
                    for q in quotes:
                        q.is_primary_supplier = (q == supplier_options[selected])
                    session.commit()
                    st.toast("✅ 主供应商已更新", icon="✅")
                    st.rerun()

            st.divider()


def _get_multi_supplier_products(session: Session):
    """获取有多个供应商报价的产品"""
    from sqlalchemy import func

    results = session.query(
        SupplierQuote.product_id,
        func.count(SupplierQuote.id).label("cnt"),
    ).filter(
        SupplierQuote.product_id.isnot(None),
    ).group_by(
        SupplierQuote.product_id,
    ).having(
        func.count(SupplierQuote.id) >= 2,
    ).all()

    multi = []
    for prod_id, cnt in results:
        product = session.query(Product).get(prod_id)
        if not product:
            continue
        quotes = session.query(SupplierQuote).filter(
            SupplierQuote.product_id == prod_id,
        ).order_by(SupplierQuote.unit_price).all()
        multi.append((prod_id, product.name, cnt, quotes))

    return multi