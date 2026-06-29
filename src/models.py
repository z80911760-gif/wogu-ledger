from datetime import datetime
from typing import List, Optional
from sqlalchemy import ForeignKey, func, String, Float, Boolean, Integer, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship
from .db import Base


# ════════════════════════════════════════════════════════════════
# 统一产品主数据 — 整个系统的核心锚点
# ════════════════════════════════════════════════════════════════

class Product(Base):
    """统一产品主数据表

    所有供应商报价和店铺SKU都关联到同一个Product，
    实现多供应商比价和跨店铺产品追踪。
    """
    __tablename__ = 'products'
    __table_args__ = (Index('ix_products_unified_name', 'unified_name'),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), comment="产品名称")
    unified_name: Mapped[Optional[str]] = mapped_column(String(200), nullable=True, comment="标准化名称（用于去重匹配）")
    category: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="产品分类")
    brand: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="品牌")
    status: Mapped[str] = mapped_column(String(20), default="active", comment="状态: active/inactive")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(nullable=True, onupdate=func.now())

    # 关联
    quotes: Mapped[List["SupplierQuote"]] = relationship(back_populates="product")
    shop_skus: Mapped[List["ShopSku"]] = relationship(back_populates="product")
    images: Mapped[List["ProductImage"]] = relationship(back_populates="product", cascade="all, delete-orphan")
    specs: Mapped[List["ProductSpec"]] = relationship(back_populates="product", cascade="all, delete-orphan")
    match_records: Mapped[List["MatchRecord"]] = relationship(back_populates="product", cascade="all, delete-orphan")


class ProductImage(Base):
    """产品统一图片表

    存储产品的主图和详情图，支持感知哈希用于图片匹配。
    """
    __tablename__ = 'product_images'

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey('products.id', ondelete='CASCADE'))
    image_path: Mapped[str] = mapped_column(String(500), comment="图片文件路径")
    image_hash: Mapped[Optional[str]] = mapped_column(String(64), nullable=True, comment="dHash感知哈希值")
    is_main: Mapped[bool] = mapped_column(Boolean, default=False, comment="是否主图")
    source: Mapped[str] = mapped_column(String(20), default="supplier", comment="图片来源: supplier/store")
    sort_order: Mapped[int] = mapped_column(default=0, comment="排序")

    # 关联
    product: Mapped["Product"] = relationship(back_populates="images")


class ProductSpec(Base):
    """产品规格参数表

    灵活存储产品的各种规格参数（颜色、尺寸、材质、功率等）。
    """
    __tablename__ = 'product_specs'

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey('products.id', ondelete='CASCADE'))
    spec_name: Mapped[str] = mapped_column(String(100), comment="规格名称，如: 颜色/尺寸/材质/功率")
    spec_value: Mapped[str] = mapped_column(String(200), comment="规格值，如: 金色/60cm/全铜/12W")

    # 关联
    product: Mapped["Product"] = relationship(back_populates="specs")


class MatchRecord(Base):
    """匹配记录表

    记录每次产品匹配操作的详细日志，支持人工确认流程。
    """
    __tablename__ = 'match_records'

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey('products.id'))
    source_type: Mapped[str] = mapped_column(String(20), comment="来源类型: supplier_quote/shop_sku")
    source_id: Mapped[int] = mapped_column(comment="来源记录ID")
    confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="匹配置信度 0-1")
    match_method: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="匹配方法: image/text/hybrid/manual")
    verified: Mapped[bool] = mapped_column(Boolean, default=False, comment="是否人工确认")
    verified_by: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="确认人")
    status: Mapped[str] = mapped_column(String(20), default="pending", comment="状态: pending/confirmed/rejected")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # 关联
    product: Mapped["Product"] = relationship(back_populates="match_records")


class Supplier(Base):
    """供应商信息表

    包含供应商基础信息及联系方式
    """
    __tablename__ = 'suppliers'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    short_code: Mapped[str] = mapped_column(String(50), unique=True)
    contact: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)
    phone: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    address: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    notes: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    # 关联
    quotes: Mapped[List["SupplierQuote"]] = relationship(back_populates="supplier")
    config: Mapped[Optional["SupplierConfig"]] = relationship(back_populates="supplier", uselist=False)


class SupplierQuote(Base):
    """供应商报价表 — 产品库核心

    记录每个供应商产品的完整信息：
    名称、规格、尺寸、材质、颜色、风格、价格、图片等
    """
    __tablename__ = 'supplier_quotes'
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey('suppliers.id'))

    # 基础信息
    product_name: Mapped[str] = mapped_column(String(200), comment="产品名称")
    product_code: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="供应商货号/编码")
    spec: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="规格描述")
    category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="灯具类型/类别，如 吊灯/吸顶灯/壁灯；来源可为工作表页签名，为空时按产品名推断")

    # 灯饰专属属性
    dimensions: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="尺寸，如 直径60cm*高40cm")
    is_mm_dimensions: Mapped[bool] = mapped_column(default=False, comment="原始尺寸是否为毫米单位")
    packing_dimensions: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="包装尺寸(CM)")
    material: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="材质，如 全铜/铁艺/水晶/实木")
    color: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="颜色/色温，如 金色/暖白3000K")
    style: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="风格，如 北欧/工业/中式/轻奢")
    wattage: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="功率/瓦数")
    voltage: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="电压")
    weight: Mapped[Optional[str]] = mapped_column(String(50), nullable=True, comment="重量")

    # 商务信息
    unit_price: Mapped[float] = mapped_column(Float, comment="采购单价")
    min_qty: Mapped[int] = mapped_column(default=1, comment="最小起订量")
    stock_available: Mapped[Optional[int]] = mapped_column(nullable=True, comment="当前库存")
    lead_time_days: Mapped[Optional[int]] = mapped_column(nullable=True, comment="供货周期(天)")

    # 光源成本（部分供应商报价不含光源，需单独补一笔每件成本）
    includes_light_source: Mapped[bool] = mapped_column(Boolean, default=True, comment="单价是否已含光源")
    light_source_cost: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="光源补充成本(每件)，includes_light_source=False时计入采购成本")

    # 匹配标记
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False, comment="是否主供应商")
    product_id: Mapped[Optional[int]] = mapped_column(ForeignKey('products.id'), nullable=True, comment="关联统一产品")
    is_primary_supplier: Mapped[bool] = mapped_column(Boolean, default=False, comment="是否主供应商（比价后自动标记）")
    notes: Mapped[Optional[str]] = mapped_column(String(1000), nullable=True, comment="备注")
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[Optional[datetime]] = mapped_column(nullable=True, onupdate=func.now())

    # 关联
    supplier: Mapped["Supplier"] = relationship(back_populates="quotes")
    images: Mapped[List["SupplierProductImage"]] = relationship(back_populates="quote", cascade="all, delete-orphan")
    product: Mapped[Optional["Product"]] = relationship(back_populates="quotes")


class SupplierProductImage(Base):
    """供应商产品图片表

    一个产品可以有多张图片：正面图、细节图、场景图等
    """
    __tablename__ = 'supplier_product_images'
    id: Mapped[int] = mapped_column(primary_key=True)
    quote_id: Mapped[int] = mapped_column(ForeignKey('supplier_quotes.id', ondelete='CASCADE'))
    image_path: Mapped[str] = mapped_column(String(500), comment="图片文件路径")
    image_type: Mapped[str] = mapped_column(String(20), default="main", comment="图片类型: main/detail/scene/packaging")
    sort_order: Mapped[int] = mapped_column(default=0, comment="排序")

    # 关联
    quote: Mapped["SupplierQuote"] = relationship(back_populates="images")


class Store(Base):
    """店铺表

    每个店铺独立管理产品和订单。供应商是大池子，不属于特定店铺。
    """
    __tablename__ = 'stores'
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True, comment="店铺名")
    code: Mapped[str] = mapped_column(String(50), comment="店铺代号")
    platform: Mapped[str] = mapped_column(String(50), default='淘宝', comment="平台")
    created_at: Mapped[datetime] = mapped_column(default=datetime.now)


class StoreCostSettings(Base):
    """店铺成本配置

    管理税率与"店铺开支速算模式"参数。store_id为空表示全局默认配置。
    """
    __tablename__ = 'store_cost_settings'
    id: Mapped[int] = mapped_column(primary_key=True)
    store_id: Mapped[Optional[int]] = mapped_column(ForeignKey('stores.id'), nullable=True, unique=True, comment="所属店铺，为空表示全局默认")
    tax_rate: Mapped[float] = mapped_column(Float, default=0.0, comment="税务成本占销售额比例")
    use_estimate_mode: Mapped[bool] = mapped_column(Boolean, default=False, comment="店铺开支是否启用速算模式")
    estimate_overhead_rate: Mapped[float] = mapped_column(Float, default=0.20, comment="速算模式下，店铺开支占销售额比例")
    updated_at: Mapped[Optional[datetime]] = mapped_column(nullable=True, onupdate=func.now())


class ShopSku(Base):
    """淘宝商品SKU表

    关联平台商品与供应商报价。
    taobao_sku_id 在「单个店铺内」唯一,但不同店铺允许相同(各平台ID体系独立,
    且A店B店可能卖一模一样的产品)——所以用 (store_id, taobao_sku_id) 复合唯一,
    而不是 taobao_sku_id 全局唯一。
    """
    __tablename__ = 'shop_skus'
    __table_args__ = (
        UniqueConstraint('store_id', 'taobao_sku_id', name='uq_shopsku_store_taobaoid'),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    taobao_sku_id: Mapped[str] = mapped_column(String(100))
    taobao_title: Mapped[str] = mapped_column(String(500))
    spec: Mapped[str] = mapped_column(String(500))
    image_path: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    # 定价
    selling_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="售价")
    cost_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="采购成本")
    # 库存
    stock_qty: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="当前库存")
    last_sale_date: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, comment="最后销售日期")
    monthly_avg_sales: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, comment="月均销量")
    # 匹配
    matched_quote_id: Mapped[Optional[int]] = mapped_column(ForeignKey('supplier_quotes.id'), nullable=True)
    match_confidence: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    match_method: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    is_isolated: Mapped[bool] = mapped_column(Boolean, default=False)
    product_id: Mapped[Optional[int]] = mapped_column(ForeignKey('products.id'), nullable=True, comment="关联统一产品")
    store_id: Mapped[Optional[int]] = mapped_column(ForeignKey('stores.id'), nullable=True, comment="所属店铺")

    # 关联
    store: Mapped["Store"] = relationship()
    matched_quote: Mapped[Optional["SupplierQuote"]] = relationship()
    product: Mapped[Optional["Product"]] = relationship(back_populates="shop_skus")
    orders: Mapped[List["Order"]] = relationship(back_populates="sku")


class Order(Base):
    """销售订单表

    记录每笔订单的详细交易数据
    """
    __tablename__ = 'orders'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[str] = mapped_column(String(100), unique=True)
    sku_id: Mapped[int] = mapped_column(ForeignKey('shop_skus.id'))
    product_name: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="产品名称")
    quantity: Mapped[int] = mapped_column(default=1)
    unit_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="单价")
    total_price: Mapped[Optional[float]] = mapped_column(Float, nullable=True, comment="总价")
    buyer_paid: Mapped[float] = mapped_column(Float)
    platform_fee: Mapped[float] = mapped_column(Float, default=0.0)
    coupon_discount: Mapped[float] = mapped_column(Float, default=0.0)
    coin_deduction: Mapped[float] = mapped_column(Float, default=0.0)
    shipping_cost: Mapped[float] = mapped_column(Float, default=0.0)
    order_date: Mapped[datetime] = mapped_column()
    is_brush_order: Mapped[bool] = mapped_column(Boolean, default=False)
    store_id: Mapped[Optional[int]] = mapped_column(ForeignKey('stores.id'), nullable=True, comment="所属店铺")

    # 关联
    sku: Mapped["ShopSku"] = relationship(back_populates="orders")


class Return(Base):
    """退货记录表

    记录订单退货及全链路损失明细
    退货可能来自CSV导入，不一定有关联订单
    
    退货总损失 = 退款金额 + 原单运费(沉没) + 退货寄回运费 + 退货包装费
                 - 平台扣点返还
    """
    __tablename__ = 'returns'
    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[Optional[str]] = mapped_column(String(100), nullable=True, comment="关联订单号，可能为空")
    sku_id: Mapped[Optional[int]] = mapped_column(ForeignKey('shop_skus.id'), nullable=True)
    product_name: Mapped[Optional[str]] = mapped_column(String(500), nullable=True, comment="退货产品名")
    return_type: Mapped[str] = mapped_column(String(50))  # 退货退款/仅退款/换货
    reason: Mapped[Optional[str]] = mapped_column(String(200), nullable=True)  # 退货原因
    
    # ── 退款明细 ──
    return_amount: Mapped[float] = mapped_column(Float, default=0.0)  # 退给买家的金额
    
    # ── 已发生不可收回成本 ──
    original_shipping_sunk: Mapped[float] = mapped_column(Float, default=0.0)  # 原单发货运费（沉没）
    original_packaging_sunk: Mapped[float] = mapped_column(Float, default=0.0)  # 原单包装费（沉没）
    
    # ── 退货新增成本 ──
    return_shipping_cost: Mapped[float] = mapped_column(Float, default=0.0)  # 退货寄回运费
    return_packaging_cost: Mapped[float] = mapped_column(Float, default=0.0)  # 退货入库包装翻新费
    
    # ── 平台扣点返还 ──
    platform_fee_returned: Mapped[float] = mapped_column(Float, default=0.0)  # 平台退还的扣点
    
    # ── 汇总 ──
    loss_amount: Mapped[float] = mapped_column(Float)  # 总损失（可自动计算）
    return_date: Mapped[datetime] = mapped_column()
    store_id: Mapped[Optional[int]] = mapped_column(ForeignKey('stores.id'), nullable=True, comment="所属店铺")

    # 关联
    sku: Mapped["ShopSku"] = relationship()


class MarketingCost(Base):
    """营销费用表

    记录各渠道营销投入
    """
    __tablename__ = 'marketing_costs'
    id: Mapped[int] = mapped_column(primary_key=True)
    cost_type: Mapped[str] = mapped_column(String(100))
    amount: Mapped[float] = mapped_column(Float)
    channel: Mapped[str] = mapped_column(String(100))
    date: Mapped[datetime] = mapped_column()
    notes: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    store_id: Mapped[Optional[int]] = mapped_column(ForeignKey('stores.id'), nullable=True, comment="所属店铺")


class FixedCost(Base):
    """固定成本表

    记录需按月分摊的固定成本，每个店铺独立
    """
    __tablename__ = 'fixed_costs'
    id: Mapped[int] = mapped_column(primary_key=True)
    cost_type: Mapped[str] = mapped_column(String(100))
    monthly_amount: Mapped[float] = mapped_column(Float)
    allocation_rule: Mapped[str] = mapped_column(String(500))
    store_id: Mapped[Optional[int]] = mapped_column(ForeignKey('stores.id'), nullable=True, comment="所属店铺")


class SupplierConfig(Base):
    """供应商配置表

    记录每个供应商的Excel列名映射规则，
    下次导入时自动识别，无需手动映射。
    """
    __tablename__ = 'supplier_configs'
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey('suppliers.id'), unique=True)
    # JSON格式存储列名映射: {"product_name": "产品名称", "unit_price": "报价", ...}
    column_mapping: Mapped[Optional[str]] = mapped_column(String(2000), nullable=True)
    has_images: Mapped[bool] = mapped_column(Boolean, default=False)
    image_column: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    last_import_at: Mapped[Optional[datetime]] = mapped_column(nullable=True)

    supplier: Mapped["Supplier"] = relationship(back_populates="config")


class Inventory(Base):
    """进销存记录表

    记录每个SKU的库存变动：
    - 销售出库 → quantity为负
    - 退货入库 → quantity为正
    - 采购入库 → quantity为正
    """
    __tablename__ = 'inventory'
    __table_args__ = (Index('ix_inventory_sku_date', 'sku_id', 'record_date'),)

    id: Mapped[int] = mapped_column(primary_key=True)
    sku_id: Mapped[int] = mapped_column(ForeignKey('shop_skus.id'))
    change_type: Mapped[str] = mapped_column(String(20))  # sale/return/purchase/adjust
    quantity: Mapped[int] = mapped_column()  # 正数入库，负数出库
    related_order_no: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    record_date: Mapped[datetime] = mapped_column()
    notes: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)

    sku: Mapped["ShopSku"] = relationship()