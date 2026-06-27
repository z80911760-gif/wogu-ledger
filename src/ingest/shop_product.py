"""店铺商品导入器

从电商平台下载/导入商品列表，含所有SKU。
支持：淘宝CSV导出、Excel格式、API对接（预留）。
"""

import pandas as pd
from pathlib import Path
from typing import Dict, List, Tuple, Optional

from sqlalchemy.orm import Session

from ..models import ShopSku
from ..ingest.column_mapper import ColumnMapper


# ── 淘宝商品CSV列名模式 ──────────────────────────────
# ColumnMapper(patterns=...) 要求 Dict[标准字段, 别名列表]，之前误写成
# list of tuples，导致 auto_map() 内部调用 .items() 必崩，从未在真实数据上跑通过。
SHOP_PRODUCT_PATTERNS = {
    "sku_id": ["商家编码", "sku编码", "SKU", "sku_id", "商家SKU"],
    "title": ["商品标题", "宝贝标题", "商品名称", "标题", "title"],
    "spec": ["规格", "销售规格", "sku规格", "spec", "规格属性"],
    "price": ["价格", "售价", "一口价", "price", "销售价"],
    "stock": ["库存", "可售库存", "stock", "库存数量"],
    "image_url": ["图片", "主图", "图片链接", "image", "image_url"],
    "product_id": ["商品ID", "宝贝ID", "product_id", "item_id"],
    "status": ["状态", "商品状态", "status", "销售状态"],
}


def parse_shop_products(file_path: str) -> Tuple[pd.DataFrame, Dict[str, str]]:
    """解析店铺商品导出文件

    支持淘宝/天猫后台导出的商品列表（Excel/CSV）。

    Args:
        file_path: 商品导出文件路径

    Returns:
        (规范化DataFrame, 列名映射)
    """
    path = Path(file_path)
    if path.suffix.lower() in [".xlsx", ".xls"]:
        df = pd.read_excel(file_path)
    elif path.suffix.lower() == ".csv":
        df = pd.read_csv(file_path)
    else:
        raise ValueError(f"不支持的文件格式: {path.suffix}")

    if df.empty:
        raise ValueError(f"文件为空: {file_path}")

    # 自动映射列名
    mapper = ColumnMapper(patterns=SHOP_PRODUCT_PATTERNS)
    mapping = mapper.auto_map(df)

    # 重命名
    df_renamed = df[list(mapping.keys())].rename(columns=mapping)

    return df_renamed, mapping


def import_shop_products(
    session: Session,
    file_path: str,
    auto_match: bool = True,
    store_id: Optional[int] = None,
) -> int:
    """导入店铺商品到数据库

    Args:
        session: 数据库会话
        file_path: 商品导出文件路径
        auto_match: 是否自动尝试匹配已有产品
        store_id: 所属店铺，None表示不区分店铺

    Returns:
        导入的SKU数量
    """
    df, mapping = parse_shop_products(file_path)

    imported = 0
    skipped = 0

    for _, row in df.iterrows():
        sku_id = str(row.get("sku_id", ""))
        if not sku_id:
            skipped += 1
            continue

        # 检查是否已存在(必须限定本店铺:同一平台货号在不同店铺是不同的SKU)
        existing = session.query(ShopSku).filter(
            ShopSku.taobao_sku_id == sku_id,
            ShopSku.store_id == store_id,
        ).first()
        if existing:
            # 更新已有记录
            existing.taobao_title = str(row.get("title", existing.taobao_title))
            existing.spec = str(row.get("spec", existing.spec))
            if pd.notna(row.get("image_url")):
                existing.image_path = str(row.get("image_url"))
            skipped += 1
            continue

        # 创建新SKU
        sku = ShopSku(
            taobao_sku_id=sku_id,
            taobao_title=str(row.get("title", "")),
            spec=str(row.get("spec", "")),
            image_path=str(row.get("image_url", "")) if pd.notna(row.get("image_url")) else None,
            match_confidence=None,
            match_method=None,
            is_isolated=False,
            store_id=store_id,
        )
        session.add(sku)
        imported += 1

    session.commit()
    return imported


def get_unmatched_skus(session: Session) -> List[ShopSku]:
    """获取所有未匹配的店铺SKU"""
    return session.query(ShopSku).filter(
        ShopSku.product_id.is_(None),
        ShopSku.is_isolated == False,
    ).all()


def get_skus_by_product(session: Session, product_id: int) -> List[ShopSku]:
    """获取指定产品关联的所有店铺SKU"""
    return session.query(ShopSku).filter(
        ShopSku.product_id == product_id
    ).all()