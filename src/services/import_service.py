"""导入入库服务

CLI / Flask API / Streamlit 看板三处导入入口共用的核心入库逻辑。
之前这部分逻辑在三处各写一遍，新增字段（如光源成本）容易漏同步，
现在统一收敛到这里。
"""

import hashlib
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import pandas as pd
from sqlalchemy.orm import Session

from ..ingest.normalizer import clean_int, clean_price
from ..models import Order, ShopSku, Supplier, SupplierProductImage, SupplierQuote


def find_or_create_supplier(
    session: Session, name: str, short_code: Optional[str] = None
) -> Supplier:
    """按名称查找供应商，不存在则创建"""
    supplier = session.query(Supplier).filter_by(name=name).first()
    if not supplier:
        supplier = Supplier(name=name, short_code=short_code or name[:50])
        session.add(supplier)
        session.flush()
    return supplier


def save_taobao_orders(
    session: Session, df: pd.DataFrame, store_id: Optional[int] = None
) -> Tuple[int, int]:
    """将解析后的淘宝订单写入数据库

    按"商品标题+SKU规格"归并到同一个店铺SKU，订单号重复则跳过（支持重复导入）。

    Args:
        df: 标准化后的订单DataFrame，需含 order_no/product_title/sku_info/
            quantity/buyer_paid/platform_fee/shipping_cost/order_date 列
            （taobao_parser.parse_taobao_orders 的输出格式）
        store_id: 所属店铺，None表示不区分店铺

    Returns:
        (新建订单数, 新建SKU数)
    """
    order_count = 0
    sku_count = 0
    for _, row in df.iterrows():
        order_no = str(row.get("order_no", "")).strip()
        if not order_no or order_no.lower() == "nan":
            continue
        if session.query(Order).filter_by(order_no=order_no).first():
            continue

        title = str(row.get("product_title", "")).strip() or "未知商品"
        spec = str(row["sku_info"]) if pd.notna(row.get("sku_info")) else ""
        # sku_key 必须把 store_id 拌进去:否则 A店和B店卖同一款产品(相同title+spec)
        # 会算出相同的 key,导致两店的订单串到同一条SKU上(多店数据隔离致命bug)。
        sku_key = hashlib.md5(f"{store_id}|{title}|{spec}".encode()).hexdigest()

        # 查找现有SKU也必须同时按 store_id 限定,确保只在本店铺内归并
        sku = (
            session.query(ShopSku)
            .filter_by(taobao_sku_id=sku_key, store_id=store_id)
            .first()
        )
        if not sku:
            sku = ShopSku(
                taobao_sku_id=sku_key, taobao_title=title, spec=spec, store_id=store_id
            )
            session.add(sku)
            session.flush()
            sku_count += 1

        quantity = clean_int(row.get("quantity"), default=1)
        buyer_paid = clean_price(row.get("buyer_paid")) or 0.0
        # 日期兜底转换:本服务是 CLI/Flask/Streamlit 三处共用入口,不能假设调用方
        # 都已把 order_date 转成 datetime。字符串(如 "2026-06-01 10:00:00")若直接
        # 写入 DateTime 列,SQLite 会拒绝。这里统一 coerce,转不出来就用当前时间兜底。
        raw_date = row.get("order_date")
        order_date = datetime.now()
        if pd.notna(raw_date):
            parsed = pd.to_datetime(raw_date, errors="coerce")
            if pd.notna(parsed):
                order_date = parsed.to_pydatetime()

        session.add(
            Order(
                order_no=order_no,
                sku_id=sku.id,
                product_name=title,
                quantity=quantity,
                unit_price=buyer_paid / quantity if quantity else None,
                total_price=buyer_paid,
                buyer_paid=buyer_paid,
                platform_fee=clean_price(row.get("platform_fee")) or 0.0,
                shipping_cost=clean_price(row.get("shipping_cost")) or 0.0,
                order_date=order_date,
                store_id=store_id,
            )
        )
        order_count += 1

    session.commit()
    return order_count, sku_count


def save_supplier_quotes(
    session: Session,
    supplier: Supplier,
    df: pd.DataFrame,
    light_source_cost: Optional[float] = None,
) -> Tuple[int, int, int, List[Dict[str, str]]]:
    """将解析后的供应商报价（含图片）写入数据库

    价格洗不出数字的行（如"电议"、空价格）**不会入库**——存成 0 元会让
    利润计算把成本当 0、纯利虚高，比丢这行数据更危险。这些行收集在
    返回值的 skipped_rows 里，由调用方明确提示用户补录后重新导入。

    Args:
        df: 标准化后的报价DataFrame（supplier_parser.parse_supplier_quotes 的输出格式）
        light_source_cost: 当某行报价不含光源时(includes_light_source=False)，
            用此单价作为光源补充成本；未提供则留空，需事后在看板手动补填。

    Returns:
        (新建报价数, 新建图片数, 缺光源单价的报价数, 跳过的行列表[{name, reason}])
    """

    def _str_or_none(value):
        return str(value) if pd.notna(value) else None

    quote_count = 0
    image_count = 0
    missing_light_cost = 0
    skipped_rows: List[Dict[str, str]] = []
    for _, row in df.iterrows():
        product_name = str(row.get("product_name", "")).strip()
        unit_price = clean_price(row.get("unit_price"))
        if unit_price is None:
            raw = row.get("unit_price")
            raw_txt = str(raw).strip() if pd.notna(raw) else "(空)"
            skipped_rows.append(
                {
                    "name": product_name or "(无名称)",
                    "reason": f"价格无法识别: {raw_txt}",
                }
            )
            continue

        includes_light = bool(row.get("includes_light_source", True))
        quote = SupplierQuote(
            supplier_id=supplier.id,
            product_name=product_name,
            product_code=_str_or_none(row.get("product_code")),
            spec=_str_or_none(row.get("spec")),
            category=_str_or_none(row.get("category")),
            dimensions=_str_or_none(row.get("dimensions")),
            is_mm_dimensions=bool(row.get("is_mm_dimensions", False)),
            packing_dimensions=_str_or_none(row.get("packing_dimensions")),
            material=_str_or_none(row.get("material")),
            color=_str_or_none(row.get("color")),
            style=_str_or_none(row.get("style")),
            wattage=_str_or_none(row.get("wattage")),
            voltage=_str_or_none(row.get("voltage")),
            weight=_str_or_none(row.get("weight")),
            unit_price=unit_price,
            includes_light_source=includes_light,
            light_source_cost=light_source_cost if not includes_light else None,
            min_qty=clean_int(row.get("min_qty"), default=1),
            stock_available=clean_int(row.get("stock_available")),
            lead_time_days=clean_int(row.get("lead_time_days")),
            notes=_str_or_none(row.get("notes")),
        )
        session.add(quote)
        session.flush()
        quote_count += 1
        if not includes_light and light_source_cost is None:
            missing_light_cost += 1

        img_paths = row.get("image_paths", [])
        if isinstance(img_paths, list):
            for i, img_path in enumerate(img_paths):
                if img_path:
                    session.add(
                        SupplierProductImage(
                            quote_id=quote.id,
                            image_path=str(img_path),
                            image_type="main" if i == 0 else "detail",
                            sort_order=i,
                        )
                    )
                    image_count += 1

    session.commit()
    return quote_count, image_count, missing_light_cost, skipped_rows
