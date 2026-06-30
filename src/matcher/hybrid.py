"""混合匹配器 — 图片+文本双重匹配，支持一人多供分析

⚠️ 实验性 / 未接入主界面：依赖 image_matcher.py（CLIP+FAISS），同样未被
Flask 主看板的当前匹配流程调用。详见仓库 README「已知限制」。
"""

from typing import List, Tuple, Optional, Dict
from dataclasses import dataclass

from .image_matcher import ImageMatcher
from .text_matcher import TextMatcher


@dataclass
class MatchResult:
    """匹配结果"""
    quote_id: int
    supplier_name: str
    product_name: str
    unit_price: float
    image_path: Optional[str]
    image_score: float  # 图片相似度 0-1
    text_score: float   # 文本相似度 0-1
    combined_score: float  # 综合得分

    def __repr__(self) -> str:
        return (
            f"MatchResult(供应商={self.supplier_name}, 产品={self.product_name}, "
            f"单价={self.unit_price}, 综合={self.combined_score:.2f})"
        )


@dataclass
class SupplyAnalysis:
    """多供应商分析结果"""
    sku_id: int
    sku_name: str
    matches: List[MatchResult]
    primary_supplier: Optional[MatchResult]  # 主供应商
    secondary_suppliers: List[MatchResult]   # 次供应商
    price_range: Tuple[float, float]  # (最低价, 最高价)
    price_diff_pct: float  # 价差百分比

    @property
    def best_price(self) -> Optional[MatchResult]:
        """最低价供应商"""
        if self.matches:
            return min(self.matches, key=lambda m: m.unit_price)
        return None


class HybridMatcher:
    """混合匹配器：图片相似度 + 文本相似度 = 综合得分

    图片权重 0.7（灯饰外观最重要），文本权重 0.3（规格辅助）
    """

    IMAGE_WEIGHT = 0.7
    TEXT_WEIGHT = 0.3
    HIGH_CONFIDENCE = 0.7  # 高置信度阈值
    LOW_CONFIDENCE = 0.4   # 低置信度阈值

    def __init__(self):
        """初始化混合匹配器"""
        self.image_matcher = ImageMatcher()
        self.text_matcher = TextMatcher()
        self._indexed = False

    def index_supplier_images(
        self, image_paths: List[str]
    ) -> int:
        """将供应商产品图片加入索引"""
        count = self.image_matcher.add_images(image_paths)
        self._indexed = count > 0
        return count

    def match(
        self,
        query_image: str,
        query_text: str,
        candidates: List[Dict],  # [{"quote_id": 1, "product_name": "...", "image_path": "...", ...}]
        top_k: int = 5,
    ) -> List[MatchResult]:
        """对单个SKU执行混合匹配。

        Args:
            query_image: 店铺SKU图片路径
            query_text: 店铺SKU文本描述（名称+规格）
            candidates: 候选供应商报价列表
            top_k: 返回前K个结果

        Returns:
            按综合得分降序排列的匹配结果
        """
        results = []

        # 图片匹配
        candidate_images = [c.get("image_path", "") for c in candidates]
        candidate_images = [p for p in candidate_images if p and p.strip()]
        image_scores: Dict[int, float] = {}

        if query_image and candidate_images:
            # 重建索引
            self.image_matcher.reset()
            self.image_matcher.add_images(candidate_images)
            img_results = self.image_matcher.search(query_image, top_k=len(candidate_images))
            for path, score in img_results:
                # 找到对应的 candidate
                for c in candidates:
                    if c.get("image_path") == path:
                        image_scores[c["quote_id"]] = score
                        break

        # 文本匹配
        text_scores: Dict[int, float] = {}
        if query_text:
            for c in candidates:
                candidate_text = f"{c.get('product_name', '')} {c.get('spec', '')}"
                score = self.text_matcher.similarity(query_text, candidate_text)
                text_scores[c["quote_id"]] = score

        # 综合得分
        for c in candidates:
            qid = c["quote_id"]
            img_s = image_scores.get(qid, 0.0)
            txt_s = text_scores.get(qid, 0.0)
            combined = img_s * self.IMAGE_WEIGHT + txt_s * self.TEXT_WEIGHT
            results.append(MatchResult(
                quote_id=qid,
                supplier_name=c.get("supplier_name", ""),
                product_name=c.get("product_name", ""),
                unit_price=c.get("unit_price", 0.0),
                image_path=c.get("image_path"),
                image_score=img_s,
                text_score=txt_s,
                combined_score=combined,
            ))

        results.sort(key=lambda r: r.combined_score, reverse=True)
        return results[:top_k]

    def analyze_supply(
        self, sku_id: int, sku_name: str, matches: List[MatchResult]
    ) -> SupplyAnalysis:
        """分析多供应商情况，推荐主次供应商。

        Args:
            sku_id: SKU ID
            sku_name: SKU名称
            matches: 匹配结果列表

        Returns:
            供应分析结果
        """
        high_confidence = [m for m in matches if m.combined_score >= self.HIGH_CONFIDENCE]
        low_confidence = [m for m in matches if self.LOW_CONFIDENCE <= m.combined_score < self.HIGH_CONFIDENCE]

        primary = None
        if high_confidence:
            # 高置信度中选最低价作为主供应商
            primary = min(high_confidence, key=lambda m: m.unit_price)
        elif low_confidence:
            primary = min(low_confidence, key=lambda m: m.unit_price)

        secondaries = [m for m in matches if m != primary] if primary else matches

        prices = [m.unit_price for m in matches if m.unit_price > 0]
        price_range = (min(prices), max(prices)) if prices else (0.0, 0.0)
        price_diff = (
            (price_range[1] - price_range[0]) / price_range[0] * 100
            if price_range[0] > 0
            else 0.0
        )

        return SupplyAnalysis(
            sku_id=sku_id,
            sku_name=sku_name,
            matches=matches,
            primary_supplier=primary,
            secondary_suppliers=secondaries,
            price_range=price_range,
            price_diff_pct=price_diff,
        )