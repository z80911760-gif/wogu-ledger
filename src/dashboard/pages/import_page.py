"""数据导入页面"""

import streamlit as st
import pandas as pd
import tempfile
import os
from pathlib import Path
from datetime import datetime
from sqlalchemy.orm import Session

from src.models import Supplier, SupplierConfig, Store
from src.ingest.supplier_parser import parse_supplier_quotes
from src.ingest.taobao_parser import parse_taobao_orders
from src.ingest.shop_product import parse_shop_products, import_shop_products
from src.services.import_service import find_or_create_supplier, save_supplier_quotes, save_taobao_orders

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def render_import(session: Session):
    st.title("📤 数据导入")
    st.caption("导入供应商报价、店铺商品、销售订单")

    # 初始化 session state
    for key in ["import_success", "import_error", "clear_upload"]:
        if key not in st.session_state:
            st.session_state[key] = None if key != "clear_upload" else False

    if st.session_state.import_success:
        st.toast(st.session_state.import_success, icon="🎉")
        st.session_state.import_success = None
    if st.session_state.import_error:
        st.toast(st.session_state.import_error, icon="❌")
        st.session_state.import_error = None

    tab1, tab2, tab3 = st.tabs(["🏭 供应商报价", "🛒 店铺商品", "📋 淘宝订单"])

    # ── Tab 1: 供应商报价 ──
    with tab1:
        _render_supplier_import(session)

    # ── Tab 2: 店铺商品 ──
    with tab2:
        _render_shop_product_import(session)

    # ── Tab 3: 淘宝订单 ──
    with tab3:
        _render_order_import(session)


def _render_supplier_import(session: Session):
    st.caption("💡 上传报价表 → 自动解析 → 一键导入")

    existing_suppliers = session.query(Supplier).all()
    supplier_options = ["+ 新建供应商"] + [f"{s.name} ({s.short_code})" for s in existing_suppliers]

    col_a, col_b = st.columns(2)
    with col_a:
        supplier_choice = st.selectbox("选择供应商", supplier_options)
    with col_b:
        if supplier_choice == "+ 新建供应商":
            new_name = st.text_input("供应商名称", placeholder="例如：复古灯饰")
            new_short = st.text_input("简称（英文）", placeholder="例如：fugu", max_chars=20)

    upload_key = "quote_upload_clear" if st.session_state.clear_upload else "quote_upload"
    quote_file = st.file_uploader(
        "📎 拖拽报价表到此处（支持 .xlsx .csv .pdf）",
        type=["xlsx", "xls", "csv", "pdf"],
        key=upload_key,
    )

    if st.session_state.clear_upload and not quote_file:
        st.session_state.clear_upload = False

    if quote_file:
        can_import, supplier_name, supplier_short = _resolve_supplier(
            supplier_choice, new_name, new_short
        )

        suffix = Path(quote_file.name).suffix
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(quote_file.getbuffer())
            tmp_path = tmp.name

        try:
            with st.spinner("🔍 正在解析报价表..."):
                df, mapping = parse_supplier_quotes(tmp_path)

            st.toast(f"✅ 解析成功！识别到 {len(df)} 个产品，{len(mapping)} 个字段", icon="✅")

            col1, col2, col3 = st.columns(3)
            col1.metric("产品数量", len(df))
            col2.metric("识别字段", len(mapping))
            total_imgs = sum(len(p) for p in df.get("image_paths", []) if isinstance(p, list))
            col3.metric("提取图片", total_imgs)

            with st.expander("📋 列名映射"):
                map_data = pd.DataFrame(
                    [[orig, std] for orig, std in mapping.items()],
                    columns=["原始列名", "标准字段"]
                )
                st.dataframe(map_data, use_container_width=True, hide_index=True)

            st.subheader("📊 数据预览")
            preview_cols = [c for c in [
                "product_name", "product_code", "dimensions",
                "material", "color", "style", "unit_price", "min_qty",
                "spec", "notes",
            ] if c in df.columns]
            st.dataframe(df[preview_cols], use_container_width=True, height=250)

            if total_imgs > 0:
                with st.expander(f"🖼️ 产品图片预览（{total_imgs}张）"):
                    img_cols = st.columns(min(6, len(df)))
                    for i, (_, row) in enumerate(df.iterrows()):
                        if i >= 6:
                            break
                        paths = row.get("image_paths", [])
                        if paths and isinstance(paths, list) and len(paths) > 0:
                            with img_cols[i]:
                                name = str(row.get("product_name", ""))[:15]
                                st.image(paths[0], caption=name, use_container_width=True)

            st.divider()
            if can_import:
                if st.button(
                    f"🚀 一键导入 {len(df)} 个产品到「{supplier_name}」",
                    type="primary",
                    use_container_width=True,
                ):
                    _do_import_quotes(session, df, mapping, supplier_name, supplier_short)

        except Exception as e:
            st.error(f"❌ 解析失败: {e}")
            st.exception(e)
        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
    else:
        st.info("👆 拖拽报价表到上方区域，支持 .xlsx / .csv / .pdf")


def _render_shop_product_import(session: Session):
    st.caption("💡 从淘宝后台导出商品列表，上传后自动导入")

    store_id = _select_store(session, key="shop_store")

    shop_file = st.file_uploader(
        "📎 拖拽店铺商品导出文件（Excel/CSV）",
        type=["xlsx", "xls", "csv"],
        key="shop_upload",
    )

    if shop_file:
        suffix = Path(shop_file.name).suffix
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
            tmp.write(shop_file.getbuffer())
            tmp_path = tmp.name

        try:
            with st.spinner("🔍 正在解析商品列表..."):
                df, mapping = parse_shop_products(tmp_path)

            st.toast(f"✅ 解析成功！识别到 {len(df)} 个SKU", icon="✅")
            st.dataframe(df.head(20), use_container_width=True)

            st.divider()
            disabled = store_id is None
            if st.button(
                f"🚀 导入 {len(df)} 个SKU",
                type="primary",
                use_container_width=True,
                disabled=disabled,
                help="请先选择归属店铺" if disabled else None,
            ):
                with st.spinner("正在导入..."):
                    imported = import_shop_products(session, tmp_path, store_id=store_id)
                st.toast(f"🎉 导入成功！{imported} 个新SKU", icon="✅")
                st.rerun()

        except Exception as e:
            st.error(f"❌ 解析失败: {e}")
        finally:
            try:
                os.unlink(tmp_path)
            except Exception:
                pass
    else:
        st.info("👆 上传店铺商品导出文件")


def _render_order_import(session: Session):
    st.caption("从淘宝后台导出的订单报表，支持 Excel/CSV")

    store_id = _select_store(session, key="order_store")

    order_file = st.file_uploader(
        "📎 订单文件",
        type=["xlsx", "xls", "csv"],
        key="order_upload",
    )

    if order_file:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=Path(order_file.name).suffix
        ) as tmp:
            tmp.write(order_file.getbuffer())
            tmp_path = tmp.name

        with st.spinner("🔍 正在解析订单..."):
            try:
                df, mapping = parse_taobao_orders(tmp_path)
                st.success(f"✅ 解析成功！识别到 {len(df)} 条订单")

                with st.expander("📋 列名映射"):
                    for orig, std in mapping.items():
                        st.text(f"  {orig} → {std}")

                st.subheader("📊 订单预览")
                st.dataframe(df.head(20), use_container_width=True)

                st.divider()
                disabled = store_id is None
                if st.button(
                    "✅ 确认导入订单",
                    type="primary",
                    use_container_width=True,
                    key="confirm_order",
                    disabled=disabled,
                    help="请先选择归属店铺" if disabled else None,
                ):
                    imported, new_skus = save_taobao_orders(session, df, store_id=store_id)
                    st.toast(f"🎉 导入 {imported} 条订单（新建 {new_skus} 个店铺SKU）", icon="✅")
                    st.rerun()

            except Exception as e:
                st.error(f"❌ 解析失败: {e}")
                st.exception(e)
            finally:
                os.unlink(tmp_path)


# ── 辅助函数 ─────────────────────────────────────

def _select_store(session: Session, key: str):
    """店铺选择器:店铺产品/订单/退货必须归属到具体店铺,否则会污染多店统计。

    Returns:
        选中的 store_id;未选则返回 None(调用方据此禁用导入按钮)。
    """
    stores = session.query(Store).order_by(Store.id).all()
    if not stores:
        st.warning("⚠️ 还没有任何店铺,请先到「店铺管理」或主看板新增店铺后再导入。")
        return None
    options = {f"{s.name}（{s.code}）": s.id for s in stores}
    label = st.selectbox("🏪 归属店铺（必选）", list(options.keys()), key=key)
    return options[label]


def _resolve_supplier(choice, new_name, new_short):
    if choice == "+ 新建供应商":
        if not new_name or not new_short:
            st.warning("⚠️ 请填写供应商名称和简称")
            return False, "", ""
        return True, new_name, new_short
    else:
        name = choice.split(" (")[0]
        short = choice.split("(")[1].rstrip(")")
        return True, name, short


def _do_import_quotes(session, df, mapping, supplier_name, supplier_short):
    import shutil
    progress = st.progress(0, text="正在写入数据库...")
    try:
        supplier = find_or_create_supplier(session, supplier_name, supplier_short)

        img_dir = Path(PROJECT_ROOT) / "data" / "images" / supplier.short_code
        img_dir.mkdir(parents=True, exist_ok=True)

        if "image_paths" in df.columns:
            new_img_paths = []
            for _, row in df.iterrows():
                paths = row.get("image_paths", [])
                if paths and isinstance(paths, list):
                    copied = []
                    for old_path in paths:
                        if old_path and os.path.exists(old_path):
                            new_name = Path(old_path).name
                            new_path = img_dir / new_name
                            if not new_path.exists():
                                shutil.copy2(old_path, new_path)
                            copied.append(str(new_path))
                    new_img_paths.append(copied)
                else:
                    new_img_paths.append([])
            df["image_paths"] = new_img_paths

        progress.progress(0.3, text="正在写入数据库...")
        imported, _, _, skipped_rows = save_supplier_quotes(session, supplier, df)
        if skipped_rows:
            st.warning(
                f"⚠️ {len(skipped_rows)} 行价格无法识别，未入库（请补上数字价格后重新导入）：\n"
                + "\n".join(f"- {r['name']}: {r['reason']}" for r in skipped_rows[:10])
            )

        config = session.query(SupplierConfig).filter(
            SupplierConfig.supplier_id == supplier.id
        ).first()
        if not config:
            config = SupplierConfig(supplier_id=supplier.id)
            session.add(config)
        config.column_mapping = str(mapping)
        config.last_import_at = datetime.now()

        session.commit()
        progress.progress(1.0, text="✅ 导入完成！")
        st.session_state.import_success = f"🎉 导入成功！{imported} 个产品已入库到「{supplier_name}」"
        st.session_state.clear_upload = True
        st.balloons()
        st.rerun()

    except Exception as e:
        session.rollback()
        st.error(f"❌ 导入失败: {e}")
        st.exception(e)