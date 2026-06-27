"""店铺SKU管理页面"""

import streamlit as st
import pandas as pd
from sqlalchemy.orm import Session

from src.models import ShopSku, SupplierQuote, Product, Supplier


def render_shop_sku(session: Session):
    st.title("🛒 店铺SKU管理")
    st.caption("管理所有店铺商品SKU及其匹配关系")

    skus = session.query(ShopSku).all()

    if not skus:
        st.info("还没有导入店铺SKU。请到「📤 数据导入」页面导入")
        return

    # ── 统计 ──
    total = len(skus)
    matched = sum(1 for s in skus if s.product_id is not None)
    isolated = sum(1 for s in skus if s.is_isolated)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("SKU总数", total)
    c2.metric("已匹配", matched, delta=f"{matched/total*100:.0f}%" if total > 0 else None)
    c3.metric("未匹配", total - matched - isolated)
    c4.metric("孤立", isolated)

    st.divider()

    # ── 筛选 ──
    filter_status = st.selectbox("筛选", ["全部", "已匹配", "未匹配", "孤立"])

    display_skus = skus
    if filter_status == "已匹配":
        display_skus = [s for s in skus if s.product_id is not None]
    elif filter_status == "未匹配":
        display_skus = [s for s in skus if s.product_id is None and not s.is_isolated]
    elif filter_status == "孤立":
        display_skus = [s for s in skus if s.is_isolated]

    # ── 表格 ──
    data = []
    for s in display_skus:
        product_name = ""
        supplier_name = ""
        if s.product_id:
            product = session.query(Product).get(s.product_id)
            if product:
                product_name = product.name[:30]
                # 获取主供应商
                primary = session.query(SupplierQuote).filter(
                    SupplierQuote.product_id == product.id,
                    SupplierQuote.is_primary_supplier == True,
                ).first()
                if primary:
                    sup = session.query(Supplier).get(primary.supplier_id)
                    supplier_name = sup.name if sup else ""

        data.append({
            "SKU_ID": s.taobao_sku_id[:20],
            "标题": s.taobao_title[:40],
            "规格": s.spec[:20],
            "产品": product_name,
            "主供应商": supplier_name,
            "匹配度": f"{s.match_confidence:.0%}" if s.match_confidence else "—",
            "状态": "✅" if s.product_id else ("🔒" if s.is_isolated else "⏳"),
        })

    st.dataframe(
        pd.DataFrame(data),
        use_container_width=True,
        height=500,
        hide_index=True,
        column_config={
            "SKU_ID": st.column_config.TextColumn("SKU ID", width="small"),
            "标题": st.column_config.TextColumn("标题", width="medium"),
            "规格": st.column_config.TextColumn("规格", width="small"),
            "产品": st.column_config.TextColumn("关联产品", width="medium"),
            "主供应商": st.column_config.TextColumn("主供应商", width="small"),
            "匹配度": st.column_config.TextColumn("匹配度", width="small"),
            "状态": st.column_config.TextColumn("状态", width="small"),
        },
    )