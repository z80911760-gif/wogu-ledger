"""图片匹配器 — 使用 CLIP 模型提取特征 + FAISS 向量索引进行相似度搜索

⚠️ 实验性 / 未接入主界面：Flask 主看板（api_server.py）的"匹配"页已改为人工直选
供应商报价（src/services 之外，见 /api/sku/<id>/link-quote），不再调用本模块。
跨摄影棚拍摄的商品图天然存在角度/灯光/背景差异，纯图像相似度在小数据量场景下
误判率偏高，所以未作为默认路径保留。如需重新接入自动匹配，建议保留人工确认环节、
不要做成全自动确认。详见仓库 README「已知限制」。
"""

import os
from typing import List, Tuple, Optional

from sentence_transformers import SentenceTransformer


# CLIP 多语言模型，支持中文图片描述
MODEL_NAME = "clip-ViT-B-32-multilingual-v1"


class ImageMatcher:
    """基于 CLIP + FAISS 的图片相似度匹配器

    使用流程：
    1. 初始化 → 加载模型
    2. add_images(供应商图片路径列表) → 建立 FAISS 索引
    3. search(店铺产品图片) → 返回最相似的供应商产品
    """

    def __init__(self, model_name: str = MODEL_NAME):
        """初始化匹配器，加载 CLIP 模型

        faiss 必须在 sentence_transformers 模型加载完成之后才 import——
        两者各自绑定的 OpenMP 运行时在某些机器（实测本机必现）上一旦顺序反了
        就会段错误，直接杀掉整个进程（不是 Python 异常，try/except 拦不住）。
        把 import 放在这里、放在模型加载之后，从结构上保证顺序恒定正确。
        """
        self.model = SentenceTransformer(model_name)
        import faiss
        self._faiss = faiss
        self.index: Optional["faiss.IndexFlatIP"] = None
        self.image_paths: List[str] = []
        self._dim = self.model.get_sentence_embedding_dimension()

    def add_images(self, image_paths: List[str]) -> int:
        """批量添加图片到索引中。

        Args:
            image_paths: 图片文件路径列表

        Returns:
            索引中的图片总数
        """
        # 过滤不存在的图片
        valid_paths = [p for p in image_paths if os.path.exists(p)]
        if not valid_paths:
            return len(self.image_paths)

        # 提取特征向量
        embeddings = self.model.encode(valid_paths, convert_to_numpy=True, normalize_embeddings=True)

        if self.index is None:
            # 创建 FAISS 内积索引（归一化后等价于余弦相似度）
            self.index = self._faiss.IndexFlatIP(self._dim)
            self.index.add(embeddings)
        else:
            self.index.add(embeddings)

        self.image_paths.extend(valid_paths)
        return len(self.image_paths)

    def search(self, query_image: str, top_k: int = 5) -> List[Tuple[str, float]]:
        """搜索与查询图片最相似的图片。

        Args:
            query_image: 查询图片路径
            top_k: 返回前K个最相似结果

        Returns:
            [(图片路径, 相似度分数)] 列表，按相似度降序排列
        """
        if self.index is None or self.index.ntotal == 0:
            return []

        if not os.path.exists(query_image):
            return []

        # 提取查询图片特征
        query_embedding = self.model.encode(
            [query_image], convert_to_numpy=True, normalize_embeddings=True
        )

        # FAISS 搜索
        scores, indices = self.index.search(query_embedding, min(top_k, self.index.ntotal))

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx >= 0 and idx < len(self.image_paths):
                results.append((self.image_paths[idx], float(score)))

        return results

    def search_batch(
        self, query_images: List[str], top_k: int = 5
    ) -> List[List[Tuple[str, float]]]:
        """批量搜索多张查询图片。

        Args:
            query_images: 查询图片路径列表
            top_k: 每张图返回前K个结果

        Returns:
            每张查询图片的匹配结果列表
        """
        return [self.search(img, top_k) for img in query_images]

    def reset(self):
        """清空索引，重新开始"""
        self.index = None
        self.image_paths = []

    def __len__(self) -> int:
        return len(self.image_paths)