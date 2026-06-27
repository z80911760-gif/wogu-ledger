"""智能匹配页面 — 图片+文本混合匹配 + 人工确认"""

import streamlit as st
from pathlib import Path
from sqlalchemy.orm import Session

from src.models import (
    Supplier, SupplierQuote, SupplierProductImage, ShopSku, Product, MatchRecord,
)
from src.matcher.match_workflow import MatchWorkflow

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def render_matching(session: Session):
    st.title("🔄 智能匹配")
    st.caption("AI 自动匹配供应商产品与店铺SKU，支持人工确认")

    # ── 状态栏 ──
    total_quotes = session.query(SupplierQuote).count()
    matched_quotes = session.query(SupplierQuote).filter(SupplierQuote.product_id.isnot(None)).count()
    total_skus = session.query(ShopSku).count()
    matched_skus = session.query(ShopSku).filter(ShopSku.product_id.isnot(None)).count()
    product_count = session.query(Product).count()

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("📦 统一产品", product_count)
    m2.metric("🏭 供应商报价", total_quotes, delta=f"{matched_quotes}/{total_quotes} 已匹配")
    m3.metric("🛒 店铺SKU", total_skus, delta=f"{matched_skus}/{total_skus} 已匹配" if total_skus > 0 else None)
    m4.metric("📋 匹配记录", session.query(MatchRecord).count())

    st.divider()

    tab1, tab2, tab3 = st.tabs(["🔍 图片匹配", "📋 匹配队列", "✅ 人工确认"])

    # ── Tab 1: 图片匹配 ──
    with tab1:
        _render_image_matching(session)

    # ── Tab 2: 匹配队列 ──
    with tab2:
        _render_match_queue(session)

    # ── Tab 3: 人工确认 ──
    with tab3:
        _render_manual_confirm(session)


def _render_image_matching(session: Session):
    quotes_with_images = _get_quotes_with_images(session)

    if not quotes_with_images:
        st.warning("⚠️ 供应商产品库中没有图片，请先导入带图片的报价表")
        return

    shop_images = st.file_uploader(
        "📎 拖拽店铺产品图片到此处（可多选）",
        type=["jpg", "jpeg", "png", "webp"],
        accept_multiple_files=True,
        key="match_upload",
    )

    if shop_images:
        upload_dir = Path(PROJECT_ROOT) / "data" / "uploads" / "match"
        upload_dir.mkdir(parents=True, exist_ok=True)

        saved = []
        for img in shop_images:
            dest = upload_dir / img.name
            dest.write_bytes(img.getbuffer())
            saved.append((str(dest), img.name))

        with st.spinner("🔍 正在加载 AI 图片识别模型（首次加载约30秒）..."):
            from src.matcher.image_matcher import ImageMatcher
            matcher = ImageMatcher()

        with st.spinner(f"📊 正在建立 {len(quotes_with_images)} 个供应商产品索引..."):
            supplier_image_paths = [q["image_path"] for q in quotes_with_images]
            matcher.add_images(supplier_image_paths)

        st.toast(f"✅ 索引就绪：{len(matcher)} 个供应商产品", icon="✅")
        st.divider()
        st.subheader(f"🎯 匹配结果（{len(saved)} 个产品）")

        for i, (img_path, img_name) in enumerate(saved):
            results = matcher.search(img_path, top_k=3)

            with st.container():
                st.markdown(f"#### 店铺产品 {i+1}: `{img_name}`")

                if not results:
                    st.warning("未找到匹配的供应商产品")
                    st.divider()
                    continue

                col_shop, col_match1, col_match2, col_match3 = st.columns([2, 2, 2, 2])
                with col_shop:
                    st.image(img_path, caption="📷 店铺产品", use_container_width=True)

                for j, (matched_path, score) in enumerate(results):
                    matched_info = next(
                        (q for q in quotes_with_images if q["image_path"] == matched_path),
                        None
                    )
                    target_col = [col_match1, col_match2, col_match3][j]

                    with target_col:
                        try:
                            st.image(matched_path, use_container_width=True)
                        except Exception:
                            st.markdown(
                                "<div style='height:200px;background:#f5f5f5;border-radius:8px;display:flex;"
                                "align-items:center;justify-content:center;color:#aaa'>📷</div>",
                                unsafe_allow_html=True,
                            )

                        if matched_info:
                            pct = score * 100
                            badge = "🟢" if pct >= 70 else ("🟡" if pct >= 50 else "🟠")
                            st.caption(f"{badge} 匹配度 {pct:.0f}%")
                            st.markdown(f"**{matched_info['product_name'][:20]}**")
                            st.caption(f"🏭 {matched_info['supplier_name']}")
                            st.caption(f"💰 ¥{matched_info['unit_price']:.0f}")

                            if st.button("✅ 确认匹配", key=f"match_{i}_{j}"):
                                existing = session.query(ShopSku).filter(
                                    ShopSku.taobao_sku_id == f"manual_{img_name}"
                                ).first()
                                if not existing:
                                    sku = ShopSku(
                                        taobao_sku_id=f"manual_{img_name}",
                                        taobao_title=img_name,
                                        spec="",
                                        image_path=img_path,
                                        matched_quote_id=matched_info["quote_id"],
                                        match_confidence=score,
                                        match_method="image_clip",
                                    )
                                    session.add(sku)
                                else:
                                    existing.matched_quote_id = matched_info["quote_id"]
                                    existing.match_confidence = score
                                    existing.image_path = img_path
                                session.commit()
                                st.toast(f"🎉 匹配成功！{img_name} → {matched_info['product_name']}", icon="✅")
                                st.rerun()

                st.divider()


def _render_match_queue(session: Session):
    """显示待匹配的报价和SKU"""
    unmatched_quotes = session.query(SupplierQuote).filter(
        SupplierQuote.product_id.is_(None)
    ).all()

    unmatched_skus = session.query(ShopSku).filter(
        ShopSku.product_id.is_(None),
        ShopSku.is_isolated == False,
    ).all()

    st.subheader(f"⏳ 待匹配供应商报价 ({len(unmatched_quotes)} 个)")
    if unmatched_quotes:
        if st.button("🚀 批量匹配全部", type="primary"):
            workflow = MatchWorkflow(session)
            with st.spinner("正在执行批量匹配..."):
                results = workflow.batch_match_all_quotes()
            st.toast(f"🎉 匹配完成！处理了 {len(results)} 个报价", icon="✅")
            st.rerun()

        for q in unmatched_quotes[:10]:
            supplier = session.query(Supplier).get(q.supplier_id)
            st.caption(f"📌 {q.product_name[:40]} — {supplier.name if supplier else ''} — ¥{q.unit_price:.0f}")
    else:
        st.success("✅ 所有供应商报价已匹配")

    st.divider()
    st.subheader(f"⏳ 待匹配店铺SKU ({len(unmatched_skus)} 个)")
    if unmatched_skus:
        for s in unmatched_skus[:10]:
            st.caption(f"🛒 {s.taobao_title[:50]}")
    else:
        st.success("✅ 所有店铺SKU已匹配")


def _render_manual_confirm(session: Session):
    """人工确认匹配关系"""
    st.subheader("📝 匹配关系管理")

    products = session.query(Product).filter(Product.status == "active").all()
    if not products:
        st.info("还没有创建统一产品")
        return

    # 选择一个产品，查看其关联
    product_options = {f"[{p.id}] {p.name}": p for p in products}
    selected = st.selectbox("选择产品", list(product_options.keys()))

    if selected:
        product = product_options[selected]
        st.markdown(f"**产品**: {product.name} | 分类: {product.category or '—'} | 品牌: {product.brand or '—'}")

        quotes = session.query(SupplierQuote).filter(
            SupplierQuote.product_id == product.id
        ).all()
        skus = session.query(ShopSku).filter(
            ShopSku.product_id == product.id
        ).all()

        c1, c2 = st.columns(2)
        with c1:
            st.caption(f"关联供应商报价: {len(quotes)} 个")
            for q in quotes:
                supplier = session.query(Supplier).get(q.supplier_id)
                st.caption(f"  🏭 {supplier.name if supplier else ''} | {q.product_name[:30]} | ¥{q.unit_price:.0f}")
        with c2:
            st.caption(f"关联店铺SKU: {len(skus)} 个")
            for s in skus:
                st.caption(f"  🛒 {s.taobao_title[:40]}")

        st.divider()

        # 手动添加关联
        st.subheader("🔗 手动关联")
        unmatched_quotes = session.query(SupplierQuote).filter(
            SupplierQuote.product_id.is_(None)
        ).all()
        unmatched_skus = session.query(ShopSku).filter(
            ShopSku.product_id.is_(None),
            ShopSku.is_isolated == False,
        ).all()

        col_q, col_s = st.columns(2)
        with col_q:
            if unmatched_quotes:
                q_options = {f"报价[{q.id}] {q.product_name[:30]}": q for q in unmatched_quotes}
                selected_q = st.selectbox("关联供应商报价", ["—"] + list(q_options.keys()))
                if selected_q != "—" and st.button("✅ 关联报价", key="link_quote"):
                    q_options[selected_q].product_id = product.id
                    session.add(MatchRecord(
                        product_id=product.id,
                        source_type="supplier_quote",
                        source_id=q_options[selected_q].id,
                        confidence=1.0,
                        match_method="manual",
                        verified=True,
                        verified_by="human",
                    ))
                    session.commit()
                    st.rerun()

        with col_s:
            if unmatched_skus:
                s_options = {f"SKU[{s.id}] {s.taobao_title[:30]}": s for s in unmatched_skus}
                selected_s = st.selectbox("关联店铺SKU", ["—"] + list(s_options.keys()))
                if selected_s != "—" and st.button("✅ 关联SKU", key="link_sku"):
                    s_options[selected_s].product_id = product.id
                    s_options[selected_s].match_confidence = 1.0
                    s_options[selected_s].match_method = "manual"
                    session.add(MatchRecord(
                        product_id=product.id,
                        source_type="shop_sku",
                        source_id=s_options[selected_s].id,
                        confidence=1.0,
                        match_method="manual",
                        verified=True,
                        verified_by="human",
                    ))
                    session.commit()
                    st.rerun()


def _get_quotes_with_images(session: Session):
    """获取有图片的供应商报价"""
    all_quotes = session.query(SupplierQuote).all()
    result = []
    for q in all_quotes:
        imgs = session.query(SupplierProductImage).filter(
            SupplierProductImage.quote_id == q.id
        ).order_by(SupplierProductImage.sort_order).all()
        if imgs:
            supplier = session.query(Supplier).filter(Supplier.id == q.supplier_id).first()
            result.append({
                "quote_id": q.id,
                "product_name": q.product_name,
                "unit_price": q.unit_price,
                "supplier_name": supplier.name if supplier else "",
                "image_path": imgs[0].image_path,
            })
    return result