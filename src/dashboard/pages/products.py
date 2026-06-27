"""产品总库页面 — 统一产品视图 + 供应商产品卡片"""

import streamlit as st
import os
import base64
from pathlib import Path
from typing import Optional
from sqlalchemy.orm import Session

from src.models import (
    Supplier, SupplierQuote, SupplierProductImage,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def render_products(session: Session):
    st.title("📦 产品总库")
    st.caption("统一产品视图 — 所有供应商报价汇总")

    # ── 筛选栏 ──
    with st.container():
        fc1, fc2, fc3, fc4 = st.columns([2, 2, 1.5, 1])
        with fc1:
            suppliers = session.query(Supplier).all()
            supplier_names = ["全部"] + [s.name for s in suppliers]
            selected_supplier = st.selectbox("供应商", supplier_names, key="prod_supplier")
        with fc2:
            search = st.text_input("🔍 搜索", placeholder="产品名、货号、材质...", key="prod_search")
        with fc3:
            materials = session.query(SupplierQuote.material).distinct().all()
            material_list = sorted(set(m[0] for m in materials if m[0]))
            selected_material = st.selectbox("材质", ["全部"] + material_list, key="prod_material")
        with fc4:
            page_size = st.selectbox("每页", [21, 42, 63], index=0, key="prod_page_size")

    # 构建查询
    query = session.query(SupplierQuote)
    if selected_supplier != "全部":
        sup = next(s for s in suppliers if s.name == selected_supplier)
        query = query.filter(SupplierQuote.supplier_id == sup.id)
    if search:
        like = f"%{search}%"
        query = query.filter(
            (SupplierQuote.product_name.ilike(like))
            | (SupplierQuote.product_code.ilike(like))
            | (SupplierQuote.material.ilike(like))
            | (SupplierQuote.color.ilike(like))
            | (SupplierQuote.style.ilike(like))
        )
    if selected_material != "全部":
        query = query.filter(SupplierQuote.material == selected_material)

    all_quotes = query.order_by(SupplierQuote.id.desc()).all()
    total = len(all_quotes)

    # 分页
    if "prod_page" not in st.session_state:
        st.session_state.prod_page = 0
    total_pages = max(1, (total + page_size - 1) // page_size)
    if st.session_state.prod_page >= total_pages:
        st.session_state.prod_page = 0

    start = st.session_state.prod_page * page_size
    end = min(start + page_size, total)
    page_quotes = all_quotes[start:end]

    # 统计 & 分页控件
    col_info, col_pager = st.columns([2, 3])
    with col_info:
        matched_count = session.query(SupplierQuote).filter(SupplierQuote.product_id.isnot(None)).count()
        st.caption(f"共 **{total}** 个产品 · 已匹配 **{matched_count}** 个 · 第 {start+1}-{end} 个")

    with col_pager:
        if total_pages > 1:
            btns = st.columns(5)
            if btns[0].button("⏮", disabled=(st.session_state.prod_page == 0)):
                st.session_state.prod_page = 0
            if btns[1].button("◀", disabled=(st.session_state.prod_page == 0)):
                st.session_state.prod_page -= 1
            btns[2].markdown(
                f"<div style='text-align:center;padding-top:4px;color:#666'>{st.session_state.prod_page+1}/{total_pages}</div>",
                unsafe_allow_html=True,
            )
            if btns[3].button("▶", disabled=(st.session_state.prod_page >= total_pages - 1)):
                st.session_state.prod_page += 1
            if btns[4].button("⏭", disabled=(st.session_state.prod_page >= total_pages - 1)):
                st.session_state.prod_page = total_pages - 1

    st.divider()

    if not page_quotes:
        st.info("没有匹配的产品，请先导入数据")
        return

    # 产品卡片网格
    COLS_PER_ROW = 3
    for row_start in range(0, len(page_quotes), COLS_PER_ROW):
        row_items = page_quotes[row_start:row_start + COLS_PER_ROW]
        cols = st.columns(COLS_PER_ROW)

        for i, q in enumerate(row_items):
            main_img = session.query(SupplierProductImage).filter(
                SupplierProductImage.quote_id == q.id,
                SupplierProductImage.image_type == "main",
            ).first()
            if not main_img:
                main_img = session.query(SupplierProductImage).filter(
                    SupplierProductImage.quote_id == q.id,
                ).first()

            img_base64 = None
            if main_img and main_img.image_path:
                img_base64 = _get_image_base64(main_img.image_path)

            supplier = session.query(Supplier).filter(Supplier.id == q.supplier_id).first()
            supplier_name = supplier.name if supplier else ""

            with cols[i]:
                if img_base64:
                    img_html = f'<img src="{img_base64}" alt="{q.product_name}">'
                else:
                    img_html = '<span style="color:#bbb;font-size:13px;text-align:center;display:block;line-height:220px">📷<br/>暂无图片</span>'

                material_str = str(q.material or "—")[:12]
                color_str = str(q.color or "—")[:12]

                match_badge = ""
                if q.product_id:
                    match_badge = '<span style="background:#e8f5e9;color:#2e7d32;padding:2px 8px;border-radius:4px;font-size:10px;margin-left:6px">已匹配</span>'

                card_html = f'''
                <div class="product-card">
                    <div class="img-box">
                        {img_html}
                    </div>
                    <div class="info">
                        <div class="name" title="{q.product_name}">{q.product_name}{match_badge}</div>
                        <div class="meta">
                            <span class="tag">{material_str}</span>
                            <span class="tag">{color_str}</span>
                            <span class="tag">🏭 {supplier_name}</span>
                        </div>
                        <div style="display:flex;justify-content:space-between;align-items:baseline">
                            <span class="price">¥{q.unit_price:.0f}<span class="unit">/件</span></span>
                            <span style="font-size:10px;color:#bbb">起订{q.min_qty}</span>
                        </div>
                    </div>
                </div>
                '''
                st.markdown(card_html, unsafe_allow_html=True)

                with st.expander("📋 详情"):
                    st.caption(f"货号: {q.product_code or '—'}")
                    st.caption(f"尺寸: {q.dimensions or '—'}")
                    st.caption(f"规格: {q.spec or '—'}")
                    st.caption(f"风格: {q.style or '—'}")
                    st.caption(f"起订量: {q.min_qty} | 库存: {q.stock_available or '—'}")
                    st.caption(f"货期: {q.lead_time_days}天" if q.lead_time_days else "货期: —")
                    if q.notes:
                        st.caption(f"备注: {q.notes}")

                    all_imgs = session.query(SupplierProductImage).filter(
                        SupplierProductImage.quote_id == q.id
                    ).order_by(SupplierProductImage.sort_order).all()
                    if len(all_imgs) > 1:
                        img_cols = st.columns(min(len(all_imgs), 4))
                        for j, img in enumerate(all_imgs[:4]):
                            try:
                                img_cols[j].image(img.image_path, use_container_width=True)
                            except Exception:
                                pass


def _get_image_base64(image_path: str) -> "Optional[str]":
    """将图片转为 base64 data URI"""
    abs_path = str(Path(PROJECT_ROOT) / image_path) if not os.path.isabs(image_path) else image_path
    if not os.path.exists(abs_path):
        return None
    try:
        with open(abs_path, "rb") as f:
            img_bytes = f.read()
        ext = os.path.splitext(abs_path)[1].lower()
        mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png" if ext == ".png" else "image/webp" if ext == ".webp" else "image/jpeg"
        return f"data:{mime};base64,{base64.b64encode(img_bytes).decode()}"
    except Exception:
        return None