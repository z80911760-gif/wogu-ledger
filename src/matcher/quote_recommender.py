"""店铺SKU → 供应商报价 推荐排序

给"匹配"页的人工选择器用：给候选供应商报价打分排序，让最像的排在前面。
**只是排序建议，不做任何自动关联**——最终必须由人工点击"选它"才会写入关联，
这是为了避免重蹈之前纯图片相似度自动匹配产生大量误判噪音的覆辙。

打分用**领域关键词结构化信号**而不是整句文字相似度：淘宝标题长且营销噪音多
（"2026新款""客厅卧室"），供应商报价名短且以型号为主，字符级相似度在这种
长度悬殊的配对上区分度极差（实测正确配对 0.14~0.33、错误配对 0.05~0.10，
排序基本失效）。改用品类/材质/尺寸/风格四个结构化信号后，错误配对直接归 0，
正确配对 0.45 以上。

不引入图片相似度（CLIP 模型重、未经真实数据验证准确率前不接入实时路径）；
也不引入价格信号（ShopSku.selling_price 当前导入流程从不赋值，恒为空）。
"""

import re
from dataclasses import dataclass
from typing import List, Set, Tuple

from sqlalchemy.orm import Session

from ..ingest.normalizer import MATERIAL_MAP, classify_product
from ..models import ShopSku, SupplierQuote
from .text_matcher import TextMatcher

_text_matcher = TextMatcher()

# 打分权重：品类是最强信号(一致大加分、冲突大扣分)，材质次之，
# 尺寸(统一成cm后)再次，风格和整句文字相似度只做辅助微调
_CATEGORY_MATCH = 0.45
_CATEGORY_CONFLICT = -0.45
_MATERIAL_MATCH = 0.25
_DIMENSION_MATCH = 0.20
_DIMENSION_CONFLICT = -0.10
_STYLE_MATCH = 0.10
_TEXT_SIM_WEIGHT = 0.15

# 灯饰电商标题常见风格词（只用于加分，不全也不影响其它信号）
_STYLE_WORDS = [
    "北欧",
    "法式",
    "美式",
    "中式",
    "新中式",
    "日式",
    "现代",
    "简约",
    "轻奢",
    "复古",
    "工业风",
    "奶油风",
    "极简",
    "侘寂",
    "宫廷",
    "田园",
]


def _extract_dims_cm(text: str) -> Set[int]:
    """从产品文本里提取尺寸数字并统一到厘米。

    供应商写 600/800(毫米)，淘宝标题写 60cm/80cm(厘米)，数值≥200 的按毫米
    处理除以10。只保留 10~150cm 的灯具常见尺寸区间，过滤年份/瓦数等杂数。
    """
    dims: Set[int] = set()
    for m in re.findall(r"\d{2,4}", text):
        v = int(m)
        if v >= 200:
            v //= 10
        if 10 <= v <= 150:
            dims.add(v)
    return dims


def _extract_signals(text: str) -> Tuple[str, Set[str], Set[str], Set[int]]:
    """从产品文本提取结构化信号: (品类, 材质集合, 风格集合, 尺寸cm集合)"""
    t = str(text or "")
    lower = t.lower()
    category = classify_product(t)
    materials = {std for alias, std in MATERIAL_MAP.items() if alias in lower}
    styles = {w for w in _STYLE_WORDS if w in t}
    return category, materials, styles, _extract_dims_cm(t)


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

    信号（按权重从大到小）：
    1. 品类：双方都能识别时，一致大加分、冲突大扣分（吊灯配落地灯直接出局）
    2. 材质：材质词典归一化后有交集加分（"全铜"="纯铜"="黄铜"）
    3. 尺寸：数字统一成cm后有交集加分，双方都有尺寸但完全对不上则小扣分
    4. 风格：北欧/法式等风格词吻合小加分
    5. 整句文字相似度：小权重辅助，用于区分系列名（"宫阙"/"千里江山"）
    """
    sku_text = f"{sku.taobao_title or ''} {sku.spec or ''}"
    quote_text = " ".join(
        filter(None, [quote.product_name, quote.spec, quote.dimensions])
    )

    sku_cat, sku_mats, sku_styles, sku_dims = _extract_signals(sku_text)
    q_cat_raw = quote.category or classify_product(quote.product_name or "")
    _, q_mats, q_styles, q_dims = _extract_signals(quote_text)
    q_cat = q_cat_raw if q_cat_raw else "其他"

    score = 0.0
    if sku_cat != "其他" and q_cat != "其他":
        score += _CATEGORY_MATCH if sku_cat == q_cat else _CATEGORY_CONFLICT
    if sku_mats & q_mats:
        score += _MATERIAL_MATCH
    if sku_dims and q_dims:
        score += _DIMENSION_MATCH if sku_dims & q_dims else _DIMENSION_CONFLICT
    if sku_styles & q_styles:
        score += _STYLE_MATCH

    score += (
        _text_matcher.similarity(sku.taobao_title or "", quote.product_name or "")
        * _TEXT_SIM_WEIGHT
    )

    return max(0.0, min(score, 1.0))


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
    sku = session.get(ShopSku, sku_id)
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
