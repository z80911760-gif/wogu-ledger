"""文本匹配器 — 基于字符相似度的产品名称/规格匹配"""

from difflib import SequenceMatcher


class TextMatcher:
    """文本相似度匹配器，用于产品名称和规格的模糊匹配"""

    def similarity(self, text1: str, text2: str) -> float:
        """计算两段文本的相似度（0-1）。

        使用 SequenceMatcher 做字符级比较，
        同时检查子串包含关系作为加分项。

        Args:
            text1: 第一段文本
            text2: 第二段文本

        Returns:
            相似度分数，范围 [0, 1]
        """
        if not text1 or not text2:
            return 0.0

        t1 = text1.strip().lower()
        t2 = text2.strip().lower()

        if t1 == t2:
            return 1.0

        # 序列匹配
        seq_score = SequenceMatcher(None, t1, t2).ratio()

        # 包含加分：如果一方完全包含另一方
        contain_bonus = 0.0
        if t1 in t2 or t2 in t1:
            contain_bonus = 0.2

        return min(seq_score + contain_bonus, 1.0)

    def match_best(
        self, query: str, candidates: list[str], threshold: float = 0.5
    ) -> tuple[int, float]:
        """从候选列表中找出最佳匹配。

        Args:
            query: 查询文本
            candidates: 候选文本列表
            threshold: 最低匹配阈值

        Returns:
            (最佳匹配索引, 相似度分数)，未找到返回 (-1, 0.0)
        """
        best_idx = -1
        best_score = 0.0

        for i, candidate in enumerate(candidates):
            score = self.similarity(query, candidate)
            if score > best_score:
                best_score = score
                best_idx = i

        if best_score >= threshold:
            return best_idx, best_score
        return -1, 0.0