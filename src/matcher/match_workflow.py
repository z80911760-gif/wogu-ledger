"""匹配流程编排器

核心流程：供应商报价 → 图片匹配 → 候选推荐 → 人工确认 → 关联产品

⚠️ 实验性 / 未接入主界面：Flask 主看板当前的"匹配"页是人工直选供应商报价
（/api/sku/<id>/link-quote），不调用本模块。本文件保留给以后想恢复自动候选推荐时用，
当前没有被主流程引用。详见仓库 README「已知限制」。
"""

from typing import List, Optional
from dataclasses import dataclass

from sqlalchemy.orm import Session

from ..models import (
    Product, ProductImage, ProductSpec, MatchRecord,
    SupplierQuote, SupplierProductImage, ShopSku,
)
from ..matcher.text_matcher import TextMatcher
from ..ingest.normalizer import normalize_product_specs


@dataclass
class MatchCandidate:
    """匹配候选结果"""
    source_id: int
    source_type: str  # supplier_quote / shop_sku
    source_name: str
    target_product_id: Optional[int]
    target_product_name: str
    confidence: float
    method: str  # image / text / hybrid / manual
    image_path: Optional[str] = None


class MatchWorkflow:
    """匹配流程编排器

    负责将供应商报价和店铺SKU匹配到统一产品库。
    支持多级匹配策略：图片 → 文本 → 混合 → 人工
    """

    def __init__(self, session: Session):
        self.session = session
        self._image_matcher = None  # 延迟加载，避免 numpy/torch 版本冲突
        self.text_matcher = TextMatcher()

    def _get_image_matcher(self):
        """延迟加载图片匹配器"""
        if self._image_matcher is None:
            from ..matcher.image_matcher import ImageMatcher
            self._image_matcher = ImageMatcher()
        return self._image_matcher

    # ── 供应商报价 → 产品库匹配 ──────────────────────

    def match_quote_to_product(
        self, quote_id: int, auto_confirm_threshold: float = 0.90
    ) -> MatchCandidate:
        """将单个供应商报价匹配到产品库

        Args:
            quote_id: 供应商报价ID
            auto_confirm_threshold: 自动确认阈值，高于此值自动关联

        Returns:
            MatchCandidate 匹配结果
        """
        quote = self.session.query(SupplierQuote).get(quote_id)
        if not quote:
            raise ValueError(f"报价不存在: {quote_id}")

        # 获取报价图片
        quote_images = self.session.query(SupplierProductImage).filter(
            SupplierProductImage.quote_id == quote_id
        ).order_by(SupplierProductImage.sort_order).all()

        # 获取所有已有产品
        all_products = self.session.query(Product).filter(
            Product.status == "active"
        ).all()

        best_candidate = None
        best_confidence = 0.0
        best_method = "text"

        for product in all_products:
            # 获取产品的主图
            product_image = self.session.query(ProductImage).filter(
                ProductImage.product_id == product.id,
                ProductImage.is_main == True,
            ).first()

            confidence = 0.0
            method = "text"

            # 图片匹配
            has_image = False
            if product_image and quote_images:
                try:
                    self._get_image_matcher().reset()
                    self._get_image_matcher().add_images([product_image.image_path])
                    results = self._get_image_matcher().search(quote_images[0].image_path, top_k=1)
                    img_score = results[0][1] if results else 0.0
                    confidence = max(confidence, img_score * 0.7)
                    method = "image"
                    has_image = True
                except Exception:
                    pass

            # 文本匹配
            text_score = self.text_matcher.similarity(
                product.unified_name or product.name,
                normalize_product_specs(quote.product_name).get("unified_name", quote.product_name),
            )
            # 有图片时文本权重30%，无图片时文本权重100%
            text_weight = 0.3 if has_image else 1.0
            confidence = max(confidence, text_score * text_weight)

            if confidence > best_confidence:
                best_confidence = confidence
                best_candidate = product
                # method 必须跟着最高分候选一起记录，否则循环结束后 method 只剩
                # 最后一个产品的值（之前的 bug：图片匹配明明命中了，最终却显示 text）
                best_method = method

        # 创建匹配记录
        if best_candidate and best_confidence > 0.5:
            # 自动确认
            if best_confidence >= auto_confirm_threshold:
                quote.product_id = best_candidate.id
                self._record_match(
                    product_id=best_candidate.id,
                    source_type="supplier_quote",
                    source_id=quote_id,
                    confidence=best_confidence,
                    method=best_method,
                    verified=True,
                    verified_by="auto",
                )
            else:
                # 中等置信度(0.5~0.9)：记为待人工审核，不自动关联
                self._record_match(
                    product_id=best_candidate.id,
                    source_type="supplier_quote",
                    source_id=quote_id,
                    confidence=best_confidence,
                    method=best_method,
                )
            self.session.commit()

            return MatchCandidate(
                source_id=quote_id,
                source_type="supplier_quote",
                source_name=quote.product_name,
                target_product_id=best_candidate.id,
                target_product_name=best_candidate.name,
                confidence=best_confidence,
                method=best_method,
                image_path=quote_images[0].image_path if quote_images else None,
            )

        # 无匹配 — 创建新产品
        return MatchCandidate(
            source_id=quote_id,
            source_type="supplier_quote",
            source_name=quote.product_name,
            target_product_id=None,
            target_product_name="",
            confidence=0.0,
            method="none",
        )

    # ── 创建新产品 ──────────────────────────────────

    def create_product_from_quote(self, quote_id: int) -> Product:
        """从供应商报价创建新产品

        提取报价信息，创建统一产品记录、图片和规格参数。
        """
        quote = self.session.query(SupplierQuote).get(quote_id)
        if not quote:
            raise ValueError(f"报价不存在: {quote_id}")

        # 标准化名称
        specs = normalize_product_specs(
            product_name=quote.product_name,
            color=quote.color,
            material=quote.material,
            dimensions=quote.dimensions,
            style=quote.style,
            is_mm=quote.is_mm_dimensions,
        )

        # 创建产品
        product = Product(
            name=quote.product_name,
            unified_name=specs.get("unified_name"),
            category=specs.get("category", "") or quote.style or "",
            status="active",
        )
        self.session.add(product)
        self.session.flush()

        # 关联报价
        quote.product_id = product.id

        # 创建规格
        for spec_name, spec_value in specs.items():
            if spec_name != "unified_name" and spec_value:
                self.session.add(ProductSpec(
                    product_id=product.id,
                    spec_name=spec_name,
                    spec_value=spec_value,
                ))

        # 迁移图片
        quote_images = self.session.query(SupplierProductImage).filter(
            SupplierProductImage.quote_id == quote_id
        ).order_by(SupplierProductImage.sort_order).all()

        for img in quote_images:
            self.session.add(ProductImage(
                product_id=product.id,
                image_path=img.image_path,
                is_main=(img.sort_order == 0),
                source="supplier",
                sort_order=img.sort_order,
            ))

        # 匹配记录
        self._record_match(
            product_id=product.id,
            source_type="supplier_quote",
            source_id=quote_id,
            confidence=1.0,
            method="manual",
            verified=True,
            verified_by="system",
        )

        self.session.commit()
        return product

    # ── 店铺SKU → 产品库匹配 ──────────────────────

    def match_sku_to_product(self, sku_id: int) -> MatchCandidate:
        """将店铺SKU匹配到产品库"""
        sku = self.session.query(ShopSku).get(sku_id)
        if not sku:
            raise ValueError(f"SKU不存在: {sku_id}")

        all_products = self.session.query(Product).filter(
            Product.status == "active"
        ).all()

        best_candidate = None
        best_confidence = 0.0
        best_method = "text"

        for product in all_products:
            product_image = self.session.query(ProductImage).filter(
                ProductImage.product_id == product.id,
                ProductImage.is_main == True,
            ).first()

            confidence = 0.0
            method = "text"
            has_image = False

            if product_image and sku.image_path:
                try:
                    self._get_image_matcher().reset()
                    self._get_image_matcher().add_images([product_image.image_path])
                    results = self._get_image_matcher().search(sku.image_path, top_k=1)
                    img_score = results[0][1] if results else 0.0
                    confidence = max(confidence, img_score * 0.7)
                    method = "image"
                    has_image = True
                except Exception:
                    pass

            text_score = self.text_matcher.similarity(
                product.unified_name or product.name,
                sku.taobao_title,
            )
            # 有图片时文本权重30%，无图片时文本权重100%
            text_weight = 0.3 if has_image else 1.0
            confidence = max(confidence, text_score * text_weight)

            if confidence > best_confidence:
                best_confidence = confidence
                best_candidate = product
                # 同上：method 要跟着最高分候选记录，不能用循环里最后一次的值
                best_method = method

        if best_candidate and best_confidence > 0.5:
            if best_confidence >= 0.90:
                sku.product_id = best_candidate.id
                sku.match_confidence = best_confidence
                sku.match_method = best_method
                self._record_match(
                    product_id=best_candidate.id,
                    source_type="shop_sku",
                    source_id=sku_id,
                    confidence=best_confidence,
                    method=best_method,
                    verified=True,
                    verified_by="auto",
                )
            else:
                # 中等置信度(0.5~0.9)：记为待人工审核，不自动关联
                self._record_match(
                    product_id=best_candidate.id,
                    source_type="shop_sku",
                    source_id=sku_id,
                    confidence=best_confidence,
                    method=best_method,
                )
            self.session.commit()

            return MatchCandidate(
                source_id=sku_id,
                source_type="shop_sku",
                source_name=sku.taobao_title,
                target_product_id=best_candidate.id,
                target_product_name=best_candidate.name,
                confidence=best_confidence,
                method=best_method,
                image_path=sku.image_path,
            )

        return MatchCandidate(
            source_id=sku_id,
            source_type="shop_sku",
            source_name=sku.taobao_title,
            target_product_id=None,
            target_product_name="",
            confidence=0.0,
            method="none",
        )

    # ── 人工确认 ──────────────────────────────────

    def confirm_match(
        self, source_type: str, source_id: int, product_id: int
    ) -> None:
        """人工确认匹配关系

        Args:
            source_type: 来源类型 (supplier_quote / shop_sku)
            source_id: 来源记录ID
            product_id: 目标产品ID
        """
        if source_type == "supplier_quote":
            quote = self.session.query(SupplierQuote).get(source_id)
            if quote:
                quote.product_id = product_id
        elif source_type == "shop_sku":
            sku = self.session.query(ShopSku).get(source_id)
            if sku:
                sku.product_id = product_id
                sku.match_confidence = 1.0
                sku.match_method = "manual"

        self._record_match(
            product_id=product_id,
            source_type=source_type,
            source_id=source_id,
            confidence=1.0,
            method="manual",
            verified=True,
            verified_by="human",
        )
        self.session.commit()

    def reject_match(self, source_type: str, source_id: int) -> None:
        """人工拒绝一条待审核匹配候选

        报价：拒绝后视为"这不是已有产品"，自动新建产品。
        SKU：标记为孤立（is_isolated），不再参与后续自动匹配。

        Args:
            source_type: 来源类型 (supplier_quote / shop_sku)
            source_id: 来源记录ID
        """
        pending = self.session.query(MatchRecord).filter(
            MatchRecord.source_type == source_type,
            MatchRecord.source_id == source_id,
            MatchRecord.status == "pending",
        ).first()
        if pending:
            pending.status = "rejected"
            pending.verified = False
            pending.verified_by = "human"
            self.session.commit()

        if source_type == "supplier_quote":
            self.create_product_from_quote(source_id)
        elif source_type == "shop_sku":
            sku = self.session.query(ShopSku).get(source_id)
            if sku:
                sku.is_isolated = True
                self.session.commit()

    def run_full_match(self) -> dict:
        """执行一轮完整匹配：先处理报价（必要时新建产品），再匹配SKU

        先处理报价再匹配SKU，让本轮新建的产品也能被同一轮SKU匹配捕获到
        ——daily_job.py 的每日调度和 Flask 的"一键执行匹配"共用这个方法，
        避免两处各写一套匹配顺序逻辑。

        Returns:
            {"quotes_processed": int, "skus_matched": int, "pending_review": int}
        """
        quote_results = self.batch_match_all_quotes()

        unmatched_skus = self.session.query(ShopSku).filter(
            ShopSku.product_id.is_(None),
            ShopSku.is_isolated == False,
        ).all()

        skus_matched = 0
        for sku in unmatched_skus:
            try:
                result = self.match_sku_to_product(sku.id)
                if result.target_product_id and result.confidence >= 0.90:
                    skus_matched += 1
            except Exception:
                pass

        pending_review = self.session.query(MatchRecord).filter(
            MatchRecord.status == "pending"
        ).count()

        return {
            "quotes_processed": len(quote_results),
            "skus_matched": skus_matched,
            "pending_review": pending_review,
        }

    # ── 批量匹配 ──────────────────────────────────

    def batch_match_all_quotes(self) -> List[MatchCandidate]:
        """批量匹配所有未关联的供应商报价"""
        quotes = self.session.query(SupplierQuote).filter(
            SupplierQuote.product_id.is_(None)
        ).all()

        results = []
        for quote in quotes:
            try:
                result = self.match_quote_to_product(quote.id)
                results.append(result)
            except Exception:
                results.append(MatchCandidate(
                    source_id=quote.id,
                    source_type="supplier_quote",
                    source_name=quote.product_name,
                    target_product_id=None,
                    target_product_name="",
                    confidence=0.0,
                    method="error",
                ))

        # 自动创建产品
        for r in results:
            if r.confidence < 0.5:
                try:
                    self.create_product_from_quote(r.source_id)
                    r.confidence = 1.0
                    r.method = "new"
                except Exception:
                    pass

        return results

    # ── 内部方法 ──────────────────────────────────

    def _record_match(
        self,
        product_id: int,
        source_type: str,
        source_id: int,
        confidence: float,
        method: str,
        verified: bool = False,
        verified_by: Optional[str] = None,
    ) -> MatchRecord:
        """记录匹配日志

        upsert：同一来源（source_type+source_id）已有待审核(pending)记录时直接更新它，
        不无限新增——否则同一个SKU/报价每跑一轮匹配就会在审核列表里多一条"僵尸"记录。
        """
        status = "confirmed" if verified else "pending"

        existing = self.session.query(MatchRecord).filter(
            MatchRecord.source_type == source_type,
            MatchRecord.source_id == source_id,
            MatchRecord.status == "pending",
        ).first()

        if existing:
            existing.product_id = product_id
            existing.confidence = confidence
            existing.match_method = method
            existing.verified = verified
            existing.verified_by = verified_by
            existing.status = status
            return existing

        record = MatchRecord(
            product_id=product_id,
            source_type=source_type,
            source_id=source_id,
            confidence=confidence,
            match_method=method,
            verified=verified,
            verified_by=verified_by,
            status=status,
        )
        self.session.add(record)
        return record