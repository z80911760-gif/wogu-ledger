"""费用分摊引擎

将固定费用和营销费用按规则分摊到每个SKU。
支持多种分摊规则：按销售额比例、按订单数、按产品数等。
"""

from typing import List, Dict, Optional
from datetime import datetime, date
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ..models import (
    ShopSku, Order, MarketingCost, FixedCost, SupplierQuote, Return, StoreCostSettings,
)


@dataclass
class SkuCostAllocation:
    """单个SKU的费用分摊结果"""
    sku_id: int
    sku_title: str
    product_id: Optional[int]
    # 收入
    total_sales: float       # 销售额
    total_refunds: float     # 退款额
    net_sales: float          # 净销售额
    # 成本
    purchase_cost: float      # 采购成本（不含光源）
    light_source_cost: float  # 光源补充成本（始终精确计算）
    platform_fee: float       # 平台扣点（=销售额提成，始终精确，供展示对比）
    shipping_cost: float      # 运费（始终精确，供展示对比）
    tax_cost: float            # 税务成本（按税率精确计算，供展示对比）
    store_overhead: float      # 实际计入total_cost的店铺开支：精确模式=platform_fee+shipping_cost+tax_cost；速算模式=net_sales×估算比例
    is_estimated: bool          # 本次店铺开支是否用了速算模式
    marketing_share: float    # 推广费分摊
    fixed_cost_share: float   # 固定费用分摊
    # 结果
    total_cost: float         # 总成本
    net_profit: float         # 纯利
    profit_margin: float      # 纯利率(%)


class CostAllocator:
    """费用分摊器

    将各类费用按规则分摊到每个SKU，
    用于计算真实单SKU利润。
    """

    def __init__(self, session: Session):
        self.session = session

    def allocate_by_date_range(
        self, start_date: date, end_date: date, store_id: Optional[int] = None
    ) -> List[SkuCostAllocation]:
        """按日期范围分摊所有费用

        Args:
            start_date: 开始日期
            end_date: 结束日期（含）
            store_id: 可选，按店铺过滤

        Returns:
            每个SKU的费用分摊结果列表
        """
        # 1. 获取期间内所有订单
        start_dt = datetime.combine(start_date, datetime.min.time())
        end_dt = datetime.combine(end_date, datetime.max.time())
        order_q = self.session.query(Order).filter(
            Order.order_date >= start_dt,
            Order.order_date <= end_dt,
            Order.is_brush_order == False,
        )
        if store_id:
            order_q = order_q.filter(Order.store_id == store_id)
        orders = order_q.all()

        # 2. 获取期间内退货
        ret_q = self.session.query(Return).filter(
            Return.return_date >= start_dt,
            Return.return_date <= end_dt,
        )
        if store_id:
            ret_q = ret_q.filter(Return.store_id == store_id)
        returns = ret_q.all()

        # 3. 获取期间内营销费用
        mrk_q = self.session.query(MarketingCost).filter(
            MarketingCost.date >= start_dt,
            MarketingCost.date <= end_dt,
        )
        if store_id:
            mrk_q = mrk_q.filter(MarketingCost.store_id == store_id)
        marketing = mrk_q.all()
        total_marketing = sum(m.amount for m in marketing)

        # 4. 获取固定费用（按月分摊，按店铺）
        total_fixed = 0.0
        fc_q = self.session.query(FixedCost)
        if store_id:
            fc_q = fc_q.filter(FixedCost.store_id == store_id)
        fixed_costs = fc_q.all()
        for fc in fixed_costs:
            days = (end_date - start_date).days + 1
            month_days = 30
            total_fixed += fc.monthly_amount * (days / month_days)

        # 4a. 成本配置（税率 / 店铺开支速算模式），只查一次
        settings = self._get_cost_settings(store_id)

        # 5. 按SKU分组汇总
        sku_orders: Dict[int, List[Order]] = {}
        for order in orders:
            if order.sku_id not in sku_orders:
                sku_orders[order.sku_id] = []
            sku_orders[order.sku_id].append(order)

        total_net_sales = 0.0
        sku_sales: Dict[int, float] = {}

        for sku_id, sku_order_list in sku_orders.items():
            sales = sum(o.buyer_paid for o in sku_order_list)
            refunds = sum(
                r.loss_amount for r in returns
                if r.sku_id == sku_id
            )
            net = sales - refunds
            sku_sales[sku_id] = net
            total_net_sales += max(net, 0)

        # 6. 计算每个SKU的分摊
        results = []
        for sku_id, sku_order_list in sku_orders.items():
            sku = self.session.query(ShopSku).get(sku_id)
            if not sku:
                continue

            sales = sum(o.buyer_paid for o in sku_order_list)
            refunds = sum(
                r.loss_amount for r in returns
                if r.sku_id == sku_id
            )
            net_sales = sales - refunds

            # 平台扣点（=销售额提成，已按订单精确记录）
            platform_fee = sum(o.platform_fee for o in sku_order_list)

            # 运费
            shipping = sum(o.shipping_cost for o in sku_order_list)

            # 采购成本 + 光源补充成本（单价 × 期间销售数量）
            quantity_sold = sum(o.quantity for o in sku_order_list)
            quote = self._get_primary_quote(sku)
            unit_cost = quote.unit_price if quote else 0.0
            unit_light_cost = (
                (quote.light_source_cost or 0.0)
                if quote and not quote.includes_light_source
                else 0.0
            )
            purchase_cost = unit_cost * quantity_sold
            light_source_cost = unit_light_cost * quantity_sold

            # 税务成本（按配置税率，精确到该SKU净销售额）
            tax_cost = net_sales * settings.tax_rate

            # 店铺开支：精确模式=店铺扣点+运费+税务成本；速算模式=净销售额×预设比例
            if settings.use_estimate_mode:
                store_overhead = net_sales * settings.estimate_overhead_rate
            else:
                store_overhead = platform_fee + shipping + tax_cost

            # 营销费分摊（按净销售额占比）
            sales_ratio = net_sales / total_net_sales if total_net_sales > 0 else 0
            marketing_share = total_marketing * sales_ratio

            # 固定费用分摊
            fixed_share = total_fixed * sales_ratio

            # 总成本
            total_cost = purchase_cost + light_source_cost + store_overhead + marketing_share + fixed_share
            net_profit = net_sales - total_cost
            profit_margin = (net_profit / net_sales * 100) if net_sales > 0 else 0.0

            results.append(SkuCostAllocation(
                sku_id=sku_id,
                sku_title=sku.taobao_title,
                product_id=sku.product_id,
                total_sales=sales,
                total_refunds=refunds,
                net_sales=net_sales,
                purchase_cost=purchase_cost,
                light_source_cost=light_source_cost,
                platform_fee=platform_fee,
                shipping_cost=shipping,
                tax_cost=tax_cost,
                store_overhead=store_overhead,
                is_estimated=settings.use_estimate_mode,
                marketing_share=marketing_share,
                fixed_cost_share=fixed_share,
                total_cost=total_cost,
                net_profit=net_profit,
                profit_margin=profit_margin,
            ))

        # 按利润率排序：高利润在前
        results.sort(key=lambda x: x.profit_margin, reverse=True)
        return results

    def _get_primary_quote(self, sku: ShopSku) -> Optional[SupplierQuote]:
        """获取SKU对应的主供应商报价（用于取采购单价、光源成本等）

        优先使用主供应商报价，否则使用最低价报价，否则使用直接匹配的报价。
        """
        # 通过产品找主供应商
        if sku.product_id:
            primary_quote = self.session.query(SupplierQuote).filter(
                SupplierQuote.product_id == sku.product_id,
                SupplierQuote.is_primary_supplier == True,
            ).first()
            if primary_quote:
                return primary_quote

            # 没有主供应商，取最低价
            quotes = self.session.query(SupplierQuote).filter(
                SupplierQuote.product_id == sku.product_id,
            ).order_by(SupplierQuote.unit_price).all()
            if quotes:
                return quotes[0]

        # 通过直接匹配的报价
        if sku.matched_quote_id:
            quote = self.session.query(SupplierQuote).get(sku.matched_quote_id)
            if quote:
                return quote

        return None

    def _get_cost_settings(self, store_id: Optional[int]) -> StoreCostSettings:
        """获取店铺成本配置：按store_id查询，回退全局默认，再回退硬编码默认值"""
        settings = None
        if store_id:
            settings = self.session.query(StoreCostSettings).filter(
                StoreCostSettings.store_id == store_id
            ).first()
        if settings is None:
            settings = self.session.query(StoreCostSettings).filter(
                StoreCostSettings.store_id.is_(None)
            ).first()
        if settings is None:
            settings = StoreCostSettings(tax_rate=0.0, use_estimate_mode=False, estimate_overhead_rate=0.20)
        return settings


def get_product_profit_comparison(
    session: Session,
    product_id: int,
    start_date: date,
    end_date: date,
) -> Dict:
    """获取单个产品的多供应商利润对比

    用于比价分析：同一个产品，不同供应商的利润差异。
    """
    quotes = session.query(SupplierQuote).filter(
        SupplierQuote.product_id == product_id,
    ).all()

    if not quotes:
        return {"product_id": product_id, "quotes": []}

    # 获取期间销售数据
    skus = session.query(ShopSku).filter(
        ShopSku.product_id == product_id,
    ).all()
    sku_ids = [s.id for s in skus]

    total_quantity = 0
    total_sales = 0.0
    if sku_ids:
        orders = session.query(Order).filter(
            Order.sku_id.in_(sku_ids),
            Order.order_date >= start_date,
            Order.order_date <= end_date,
            Order.is_brush_order == False,
        ).all()
        total_quantity = sum(o.quantity for o in orders)
        total_sales = sum(o.buyer_paid for o in orders)

    result = {
        "product_id": product_id,
        "total_quantity": total_quantity,
        "total_sales": total_sales,
        "quotes": [],
    }

    for quote in quotes:
        # 估算利润：售价 - 采购价(含光源差异) - 估算扣点
        unit_light_cost = 0.0 if quote.includes_light_source else (quote.light_source_cost or 0.0)
        estimated_cost = (quote.unit_price + unit_light_cost) * total_quantity
        estimated_profit = total_sales * 0.85 - estimated_cost  # 估算扣点15%
        result["quotes"].append({
            "supplier_id": quote.supplier_id,
            "supplier_name": quote.supplier.name if quote.supplier else "",
            "unit_price": quote.unit_price,
            "includes_light_source": quote.includes_light_source,
            "light_source_cost": quote.light_source_cost,
            "estimated_cost": estimated_cost,
            "estimated_profit": estimated_profit,
            "is_primary": quote.is_primary_supplier,
        })

    return result