"""店铺SKU → 供应商报价 推荐排序

给"匹配"页的人工选择器用：根据标题文字相似度、规格/尺寸相似度、品类是否吻合，
给候选供应商报价打分排序，让最像的排在前面。**只是排序建议，不做任何自动关联**——
最终必须由人工点击"选它"才会写入关联，这是为了避免重蹈之前纯图片相似度自动匹配
产生大量误判噪音的覆辙。

当前只用文字/规格/品类信号，不引入图片相似度（CLIP 模型重、每次搜索都重新编码候选图片
会很慢，而且没有真实数据验证准确率前不应该接入实时路径）；也不引入价格信号
（ShopSku.selling_price 当前导入流程从不赋值，恒为空，做成打分项只会是个永远不触发的假功能）。
"""

from dataclasses import dataclass
from typing import List

from sqlalchemy.orm import Session

from ..ingest.normalizer import classify_product
from ..models import ShopSku, SupplierQuote
from .text_matcher import TextMatcher

_text_matcher = TextMatcher()

# 打分权重：标题最重要，规格/尺寸次之，品类吻合给固定加分
_TITLE_WEIGHT = 0.55
_SPEC_WEIGHT = 0.30
_CATEGORY_BONUS = 0.15


@dataclass
class QuoteSuggestion:
    """一条供应商报价候选及其综合打分"""
    quote_id: int
    product_name: str
    product_code: str
    supplier_name: str
    unit_price: float
    score: float


def score_sku_quote(sku: ShopSku, quote: SupplierQuote) -> float:
    """对单个(店铺SKU, 供应商报价)组合打分，范围 0~1。

    三个信号：
    1. 标题文字相似度（店铺标题 vs 供应商产品名）
    2. 规格/尺寸文字相似度（店铺规格 vs 供应商规格+尺寸）
    3. 品类吻合加分（供应商报价的品类词出现在店铺标题/规格里）
    """
    title_score = _text_matcher.similarity(sku.taobao_title or "", quote.product_name or "")

    spec_text = " ".join(filter(None, [quote.spec, quote.dimensions]))
    spec_score = _text_matcher.similarity(sku.spec or "", spec_text)

    category_bonus = 0.0
    inferred_cat = quote.category or classify_product(quote.product_name or "")
    haystack = f"{sku.taobao_title or ''} {sku.spec or ''}"
    if inferred_cat and inferred_cat in haystack:
        category_bonus = _CATEGORY_BONUS

    score = title_score * _TITLE_WEIGHT + spec_score * _SPEC_WEIGHT + category_bonus
    return min(score, 1.0)


def suggest_quotes_for_sku(
    session: Session, sku_id: int, top_n: int = 5, min_score: float = 0.15
) -> List[QuoteSuggestion]:
    """给某个店铺SKU推荐最可能对应的供应商报价，按打分从高到低排序。

    仅供人工挑选时参考排序，不做任何自动写入。

    Args:
        sku_id: 店铺SKU ID
        top_n: 最多返回几条
        min_score: 打分低于此值的不返回（避免推荐一堆完全不沾边的）

    Returns:
        QuoteSuggestion 列表，按 score 降序
    """
    sku = session.query(ShopSku).get(sku_id)
    if not sku:
        return []

    quotes = session.query(SupplierQuote).all()
    scored = []
    for q in quotes:
        s = score_sku_quote(sku, q)
        if s >= min_score:
            scored.append((s, q))
    scored.sort(key=lambda x: x[0], reverse=True)

    return [
        QuoteSuggestion(
            quote_id=q.id,
            product_name=q.product_name,
            product_code=q.product_code or "",
            supplier_name=q.supplier.name if q.supplier else "",
            unit_price=q.unit_price,
            score=round(s, 3),
        )
        for s, q in scored[:top_n]
    ]
