"""利润率预警 — 自动监控产品利润率，触发推广/止损建议

阈值：
- 纯利 ≥ 30% → 🔥 高利润，建议加大推广
- 纯利 ≤ 10% → ⚠️ 低利润，需要预警
- 纯利 < 0%  → 🚨 亏损，建议立即处理
"""

from dataclasses import dataclass
from enum import Enum


class AlertLevel(Enum):
    """预警等级"""
    HIGH_PROFIT = "high"       # 高利润，可加大推广
    NORMAL = "normal"          # 正常
    LOW_PROFIT = "low"         # 低利润，需要关注
    LOSS = "loss"              # 亏损，需要处理


@dataclass
class MarginAlert:
    """利润率预警"""
    product_name: str
    sku_id: int
    profit_margin: float  # 纯利率 %
    alert_level: AlertLevel
    suggestion: str


# 利润率阈值
HIGH_PROFIT_THRESHOLD = 30.0   # 30%以上 → 高利润
LOW_PROFIT_THRESHOLD = 10.0    # 10%以下 → 低利润
LOSS_THRESHOLD = 0.0           # 0%以下 → 亏损


def check_margin(
    product_name: str,
    sku_id: int,
    profit_margin: float,
    high_threshold: float = HIGH_PROFIT_THRESHOLD,
    low_threshold: float = LOW_PROFIT_THRESHOLD,
) -> MarginAlert:
    """检查单个产品的利润率并生成预警。

    Args:
        product_name: 产品名称
        sku_id: SKU ID
        profit_margin: 纯利率（百分比）
        high_threshold: 高利润阈值，默认30%
        low_threshold: 低利润阈值，默认10%

    Returns:
        MarginAlert 预警信息
    """
    if profit_margin >= high_threshold:
        return MarginAlert(
            product_name=product_name,
            sku_id=sku_id,
            profit_margin=profit_margin,
            alert_level=AlertLevel.HIGH_PROFIT,
            suggestion=f"🔥 纯利率 {profit_margin:.1f}%，建议加大推广力度，抢占更多订单",
        )
    elif profit_margin < LOSS_THRESHOLD:
        return MarginAlert(
            product_name=product_name,
            sku_id=sku_id,
            profit_margin=profit_margin,
            alert_level=AlertLevel.LOSS,
            suggestion=f"🚨 亏损 {abs(profit_margin):.1f}%，建议立即核查：采购价是否偏高？平台扣点是否增加？是否该换供应商？",
        )
    elif profit_margin <= low_threshold:
        return MarginAlert(
            product_name=product_name,
            sku_id=sku_id,
            profit_margin=profit_margin,
            alert_level=AlertLevel.LOW_PROFIT,
            suggestion=f"⚠️ 纯利率仅 {profit_margin:.1f}%，低于{low_threshold}%预警线。建议：优化采购成本、减少优惠券、或考虑砍掉该产品",
        )
    else:
        return MarginAlert(
            product_name=product_name,
            sku_id=sku_id,
            profit_margin=profit_margin,
            alert_level=AlertLevel.NORMAL,
            suggestion=f"✅ 纯利率 {profit_margin:.1f}%，正常运营",
        )


def batch_check(
    products: list[tuple[str, int, float]],  # [(产品名, sku_id, 纯利率), ...]
) -> list[MarginAlert]:
    """批量检查利润率。

    Args:
        products: 产品列表，每项为 (产品名, sku_id, 纯利率%)

    Returns:
        预警列表，按严重程度排序（亏损 → 低利润 → 高利润 → 正常）
    """
    alerts = [check_margin(name, sku_id, margin) for name, sku_id, margin in products]

    # 排序：亏损 > 低利润 > 高利润 > 正常
    priority = {
        AlertLevel.LOSS: 0,
        AlertLevel.LOW_PROFIT: 1,
        AlertLevel.HIGH_PROFIT: 2,
        AlertLevel.NORMAL: 3,
    }
    alerts.sort(key=lambda a: priority[a.alert_level])
    return alerts


def get_actionable_alerts(alerts: list[MarginAlert]) -> list[MarginAlert]:
    """过滤出需要采取行动的预警（排除正常状态）"""
    return [a for a in alerts if a.alert_level != AlertLevel.NORMAL]