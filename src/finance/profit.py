"""利润核算 — 纯利计算公式

纯利 = 销售额 - 退款 - 采购成本 - 平台扣点 - 运费
     - 推广费 - 人工分摊 - 场地分摊 - 其他固定成本
"""

from dataclasses import dataclass
from datetime import date


@dataclass
class ProfitReport:
    """利润报告
    
    纯利 = 净销售额 - 采购成本 - 平台扣点 - 运费
         - 退货损失 - 推广费 - 人工分摊 - 场地分摊 - 其他固定成本
    """
    report_date: date
    total_sales: float      # 总销售额（买家实付）
    total_refunds: float    # 总退款
    net_sales: float        # 净销售额 = 总销售额 - 退款
    total_cost: float       # 采购成本
    platform_fees: float    # 平台扣点
    shipping_cost: float    # 运费
    return_loss: float      # 退货损失（退货寄回运费+包装费+沉没运费）
    marketing_cost: float   # 推广费
    labor_cost: float       # 人工分摊
    rent_cost: float        # 场地分摊
    other_fixed: float      # 其他固定成本
    net_profit: float       # 纯利
    profit_margin: float    # 纯利率 (%)


def calculate_profit(
    total_sales: float,
    total_refunds: float = 0.0,
    total_cost: float = 0.0,
    platform_fees: float = 0.0,
    shipping_cost: float = 0.0,
    return_loss: float = 0.0,
    marketing_cost: float = 0.0,
    labor_cost: float = 0.0,
    rent_cost: float = 0.0,
    other_fixed: float = 0.0,
) -> ProfitReport:
    """计算纯利。

    公式：
    纯利 = 净销售额 - 采购成本 - 平台扣点 - 运费
         - 退货损失 - 推广费 - 人工分摊 - 场地分摊 - 其他固定成本

    纯利率 = 纯利 / 净销售额 * 100

    Args:
        total_sales: 总销售额（买家实付金额）
        total_refunds: 总退款金额
        total_cost: 采购总成本
        platform_fees: 平台扣点（如淘宝佣金）
        shipping_cost: 运费合计
        return_loss: 退货损失（退货寄回运费+包装费+沉没运费）
        marketing_cost: 推广费（直通车、超推等）
        labor_cost: 人工成本分摊
        rent_cost: 场地租金分摊
        other_fixed: 其他固定成本

    Returns:
        ProfitReport 利润报告
    """
    net_sales = total_sales - total_refunds
    total_expenses = (
        total_cost
        + platform_fees
        + shipping_cost
        + return_loss
        + marketing_cost
        + labor_cost
        + rent_cost
        + other_fixed
    )
    net_profit = net_sales - total_expenses
    profit_margin = (net_profit / net_sales * 100) if net_sales > 0 else 0.0

    return ProfitReport(
        report_date=date.today(),
        total_sales=total_sales,
        total_refunds=total_refunds,
        net_sales=net_sales,
        total_cost=total_cost,
        platform_fees=platform_fees,
        shipping_cost=shipping_cost,
        return_loss=return_loss,
        marketing_cost=marketing_cost,
        labor_cost=labor_cost,
        rent_cost=rent_cost,
        other_fixed=other_fixed,
        net_profit=net_profit,
        profit_margin=profit_margin,
    )


def calculate_per_product_profit(
    product_name: str,
    sales_amount: float,
    refund_amount: float = 0.0,
    cost_price: float = 0.0,
    quantity: int = 1,
    platform_rate: float = 0.05,  # 默认平台扣点 5%
    shipping_per_unit: float = 0.0,
    marketing_ratio: float = 0.0,  # 推广费占销售额比例
) -> ProfitReport:
    """计算单个产品的纯利。

    按比例分摊平台扣点和推广费。

    Args:
        product_name: 产品名称
        sales_amount: 该产品销售额
        refund_amount: 退款金额
        cost_price: 采购单价
        quantity: 销售数量
        platform_rate: 平台扣点率（默认5%）
        shipping_per_unit: 单件运费
        marketing_ratio: 推广费占销售额比例

    Returns:
        ProfitReport 利润报告
    """
    total_cost = cost_price * quantity
    platform_fee = sales_amount * platform_rate
    total_shipping = shipping_per_unit * quantity
    marketing = sales_amount * marketing_ratio

    return calculate_profit(
        total_sales=sales_amount,
        total_refunds=refund_amount,
        total_cost=total_cost,
        platform_fees=platform_fee,
        shipping_cost=total_shipping,
        marketing_cost=marketing,
    )