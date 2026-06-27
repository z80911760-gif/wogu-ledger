"""死货预警 — 检测库存积压和滞销产品

死货定义：
- 库存天数 > threshold_days（默认90天）且无销量
- 或库存量 > 安全库存的3倍且月销量 < 库存量的10%
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class DeadStockAlert:
    """死货预警"""
    product_name: str
    sku_id: int
    current_stock: int          # 当前库存
    days_in_stock: int          # 库存天数
    last_sale_date: str         # 最后销售日期
    monthly_sales: int          # 月销量
    suggestion: str


def check_dead_stock(
    product_name: str,
    sku_id: int,
    current_stock: int,
    last_sale_date: str,        # 格式: YYYY-MM-DD
    monthly_sales: int = 0,
    threshold_days: int = 90,   # 90天无销量视为死货
    stock_ratio: float = 3.0,   # 库存/月销量 > 3倍视为积压
) -> Optional[DeadStockAlert]:
    """检查单个产品是否死货。

    Args:
        product_name: 产品名称
        sku_id: SKU ID
        current_stock: 当前库存量
        last_sale_date: 最后销售日期
        monthly_sales: 月均销量
        threshold_days: 死货天数阈值，默认90天
        stock_ratio: 库存积压倍数，默认3倍

    Returns:
        DeadStockAlert 或 None（非死货）
    """
    today = datetime.today()
    last_sale = datetime.strptime(last_sale_date, "%Y-%m-%d")
    days_since = (today - last_sale).days

    # 情况1: 超过阈值天数无销售
    if days_since > threshold_days and current_stock > 0:
        return DeadStockAlert(
            product_name=product_name,
            sku_id=sku_id,
            current_stock=current_stock,
            days_in_stock=days_since,
            last_sale_date=last_sale_date,
            monthly_sales=monthly_sales,
            suggestion=f"⚠️ 已{days_since}天无销售，库存{current_stock}件。建议：降价清仓或下架处理",
        )

    # 情况2: 库存积压（库存远大于月销量）
    if monthly_sales > 0 and current_stock > monthly_sales * stock_ratio:
        turnover_months = current_stock / monthly_sales
        return DeadStockAlert(
            product_name=product_name,
            sku_id=sku_id,
            current_stock=current_stock,
            days_in_stock=days_since,
            last_sale_date=last_sale_date,
            monthly_sales=monthly_sales,
            suggestion=f"⚠️ 库存积压，当前库存{current_stock}件，月销仅{monthly_sales}件，需要{ turnover_months:.1f}个月消化。建议：减少进货或促销",
        )

    return None


def batch_check_dead_stock(
    products: list[tuple],  # [(产品名, sku_id, 库存, 最后销售日期, 月销量), ...]
    threshold_days: int = 90,
) -> list[DeadStockAlert]:
    """批量检查死货。

    Args:
        products: 产品列表
        threshold_days: 死货天数阈值

    Returns:
        死货预警列表
    """
    alerts = []
    for item in products:
        name, sku_id, stock, last_date, monthly = item
        alert = check_dead_stock(name, sku_id, stock, last_date, monthly, threshold_days)
        if alert:
            alerts.append(alert)
    return alerts