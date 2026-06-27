"""每日调度引擎

核心流程：拉订单 → 更新销售 → 重新匹配 → 费用分摊 → 利润计算 → 跑预警 → 生成报告
"""

import logging
from datetime import date, datetime
from typing import List, Optional
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from ..models import (
    Order, Return, ShopSku, SupplierQuote, Product,
)
from ..finance.cost_allocator import CostAllocator, SkuCostAllocation
from ..alerts.margin import check_margin, AlertLevel
from ..alerts.dead_stock import check_dead_stock
from ..matcher.match_workflow import MatchWorkflow
from ..db import init_db, get_session

logger = logging.getLogger(__name__)


@dataclass
class DailyReport:
    """每日运营报告"""
    date: date
    # 销售
    total_orders: int = 0
    total_sales: float = 0.0
    total_returns: int = 0
    total_refunds: float = 0.0
    # 利润
    total_revenue: float = 0.0
    total_cost: float = 0.0
    total_profit: float = 0.0
    avg_margin: float = 0.0
    # 匹配
    matched_count: int = 0
    unmatched_count: int = 0
    # 预警
    high_profit_skus: List[str] = field(default_factory=list)   # ≥30%
    low_profit_skus: List[str] = field(default_factory=list)     # <10%
    loss_skus: List[str] = field(default_factory=list)           # 亏损
    dead_stock_alerts: List[str] = field(default_factory=list)   # 死货
    # 明细
    sku_allocations: List[SkuCostAllocation] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class DailyJob:
    """每日调度任务

    执行完整的每日运营分析流程：
    1. 统计当日销售
    2. 执行产品匹配
    3. 费用分摊
    4. 利润计算
    5. 预警检查
    6. 更新主供应商
    """

    def __init__(self, session: Session):
        self.session = session
        self.cost_allocator = CostAllocator(session)
        self.match_workflow = MatchWorkflow(session)

    def run(self, target_date: Optional[date] = None) -> DailyReport:
        """执行完整的每日调度"""
        if target_date is None:
            target_date = date.today()

        report = DailyReport(date=target_date)
        logger.info(f"开始每日调度: {target_date}")

        try:
            self._step_sales_summary(target_date, report)
            self._step_product_matching(report)
            self._step_cost_allocation(target_date, report)
            self._step_profit_calculation(report)
            self._step_alerts(report)
            self._step_update_primary_supplier()
        except Exception as e:
            logger.error(f"每日调度失败: {e}", exc_info=True)
            report.errors.append(str(e))

        logger.info(f"每日调度完成: {target_date}, 利润={report.total_profit:.2f}")
        return report

    def _step_sales_summary(self, target_date: date, report: DailyReport):
        """统计当日销售和退货"""
        start = datetime.combine(target_date, datetime.min.time())
        end = datetime.combine(target_date, datetime.max.time())

        orders = self.session.query(Order).filter(
            Order.order_date >= start,
            Order.order_date <= end,
            Order.is_brush_order == False,
        ).all()

        report.total_orders = len(orders)
        report.total_sales = sum(o.buyer_paid for o in orders)

        returns = self.session.query(Return).filter(
            Return.return_date >= start,
            Return.return_date <= end,
        ).all()
        report.total_returns = len(returns)
        report.total_refunds = sum(r.loss_amount for r in returns)

    def _step_product_matching(self, report: DailyReport):
        """对未匹配的SKU和报价执行匹配

        复用 MatchWorkflow.run_full_match()（先报价后SKU的正确顺序），
        与 Flask 的"一键执行匹配"共用同一套逻辑，避免两处各写一份导致行为不一致。
        """
        report.unmatched_count = self.session.query(ShopSku).filter(
            ShopSku.product_id.is_(None),
            ShopSku.is_isolated == False,
        ).count()

        try:
            result = self.match_workflow.run_full_match()
            report.matched_count = result["skus_matched"]
        except Exception as e:
            report.errors.append(f"匹配失败: {e}")

    def _step_cost_allocation(self, target_date: date, report: DailyReport):
        """按SKU分摊各类费用"""
        try:
            allocations = self.cost_allocator.allocate_by_date_range(
                target_date, target_date
            )
            report.sku_allocations = allocations
            report.total_revenue = sum(a.net_sales for a in allocations)
            report.total_cost = sum(a.total_cost for a in allocations)
            report.total_profit = sum(a.net_profit for a in allocations)
        except Exception as e:
            report.errors.append(f"费用分摊失败: {e}")

    def _step_profit_calculation(self, report: DailyReport):
        """计算平均利润率"""
        if report.sku_allocations:
            margins = [a.profit_margin for a in report.sku_allocations if a.net_sales > 0]
            report.avg_margin = sum(margins) / len(margins) if margins else 0.0

    def _step_alerts(self, report: DailyReport):
        """执行利润率预警和死货预警"""
        for alloc in report.sku_allocations:
            alert = check_margin(alloc.sku_title, alloc.sku_id, alloc.profit_margin)
            if alert.alert_level == AlertLevel.HIGH_PROFIT:
                report.high_profit_skus.append(
                    f"{alloc.sku_title[:30]} (利润率 {alloc.profit_margin:.1f}%)"
                )
            elif alert.alert_level == AlertLevel.LOSS:
                report.loss_skus.append(
                    f"{alloc.sku_title[:30]} (亏损 {alloc.profit_margin:.1f}%)"
                )
            elif alert.alert_level == AlertLevel.LOW_PROFIT:
                report.low_profit_skus.append(
                    f"{alloc.sku_title[:30]} (利润率 {alloc.profit_margin:.1f}%)"
                )

        # 死货预警（简化版：检查全部SKU）
        try:
            skus = self.session.query(ShopSku).all()
            for s in skus:
                stock = s.stock_qty or 0
                last_sale = s.last_sale_date or "2026-01-01"
                monthly = s.monthly_avg_sales or 0
                alert = check_dead_stock(
                    s.taobao_title, s.id, stock, last_sale, monthly
                )
                if alert:
                    report.dead_stock_alerts.append(
                        f"{alert.product_name[:30]} (库存{stock}, {alert.days_in_stock}天无销售)"
                    )
        except Exception as e:
            report.errors.append(f"死货预警失败: {e}")

    def _step_update_primary_supplier(self):
        """对每个产品，自动选择主供应商（最低价）"""
        products = self.session.query(Product).filter(
            Product.status == "active"
        ).all()

        for product in products:
            quotes = self.session.query(SupplierQuote).filter(
                SupplierQuote.product_id == product.id,
            ).order_by(SupplierQuote.unit_price).all()

            if len(quotes) <= 1:
                if quotes:
                    quotes[0].is_primary_supplier = True
                continue

            for q in quotes:
                q.is_primary_supplier = False
            quotes[0].is_primary_supplier = True

        self.session.commit()


# ── CLI 入口 ──────────────────────────────────────

def run_daily_job(
    db_path: str = "wogu_ledger.db",
    target_date: Optional[date] = None,
) -> DailyReport:
    """从命令行运行每日调度"""
    init_db(db_path)
    session = get_session()
    job = DailyJob(session)
    report = job.run(target_date)
    session.close()
    return report


def format_report(report: DailyReport) -> str:
    """格式化报告为可读文本"""
    lines = [
        "=" * 50,
        "📊 渥古灯饰 每日运营报告",
        f"📅 日期: {report.date}",
        "=" * 50,
        "",
        "━━━ 销售数据 ━━━",
        f"  订单数: {report.total_orders}",
        f"  销售额: ¥{report.total_sales:,.2f}",
        f"  退货数: {report.total_returns}",
        f"  退款额: ¥{report.total_refunds:,.2f}",
        "",
        "━━━ 利润分析 ━━━",
        f"  净收入: ¥{report.total_revenue:,.2f}",
        f"  总成本: ¥{report.total_cost:,.2f}",
        f"  纯利润: ¥{report.total_profit:,.2f}",
        f"  平均利润率: {report.avg_margin:.1f}%",
        "",
        "━━━ 产品匹配 ━━━",
        f"  已匹配: {report.matched_count}",
        f"  未匹配: {report.unmatched_count}",
        "",
    ]

    if report.high_profit_skus:
        lines.append("━━━ 🔥 高利润产品 (≥30%) ━━━")
        for s in report.high_profit_skus:
            lines.append(f"  ✅ {s}")

    if report.low_profit_skus:
        lines.append("")
        lines.append("━━━ ⚠️ 低利润预警 (<10%) ━━━")
        for s in report.low_profit_skus:
            lines.append(f"  ⚡ {s}")

    if report.loss_skus:
        lines.append("")
        lines.append("━━━ 🚨 亏损产品 ━━━")
        for s in report.loss_skus:
            lines.append(f"  ❌ {s}")

    if report.dead_stock_alerts:
        lines.append("")
        lines.append("━━━ 💀 死货预警 ━━━")
        for s in report.dead_stock_alerts:
            lines.append(f"  💀 {s}")

    if report.errors:
        lines.append("")
        lines.append("━━━ ❌ 错误 ━━━")
        for e in report.errors:
            lines.append(f"  ❌ {e}")

    lines.append("")
    lines.append("=" * 50)
    return "\n".join(lines)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="渥古灯饰每日调度")
    parser.add_argument("--date", type=str, help="日期 YYYY-MM-DD")
    parser.add_argument("--db", type=str, default="wogu_ledger.db", help="数据库路径")
    args = parser.parse_args()

    target = date.fromisoformat(args.date) if args.date else date.today()
    report = run_daily_job(args.db, target)
    print(format_report(report))