"""图片处理器 — 管理供应商产品图片的存储、关联和检索"""

import shutil
from pathlib import Path
from typing import Dict, List, Optional


# 图片存储根目录
IMAGES_ROOT = Path("data/supplier_images")


class ImageHandler:
    """处理供应商产品图片的存储和关联"""

    def __init__(self, base_dir: str = None):
        """初始化图片处理器"""
        self.base_dir = Path(base_dir) if base_dir else IMAGES_ROOT
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def import_from_folder(
        self, folder_path: str, supplier_name: str
    ) -> Dict[str, str]:
        """从文件夹导入图片，按文件名关联产品。

        Args:
            folder_path: 图片文件夹路径
            supplier_name: 供应商名称

        Returns:
            {产品名: 图片路径} 的映射
        """
        src = Path(folder_path)
        if not src.exists():
            raise FileNotFoundError(f"图片文件夹不存在: {folder_path}")

        # 为该供应商创建子目录
        supplier_dir = self.base_dir / supplier_name
        supplier_dir.mkdir(exist_ok=True)

        mapping = {}
        for img_file in src.glob("*"):
            if img_file.suffix.lower() in [".jpg", ".jpeg", ".png", ".webp", ".bmp"]:
                # 文件名（不含扩展名）作为产品名关键词
                product_key = img_file.stem
                dest = supplier_dir / img_file.name
                shutil.copy2(img_file, dest)
                mapping[product_key] = str(dest)

        return mapping

    def add_image(
        self, source_path: str, supplier_name: str, product_name: str
    ) -> str:
        """添加单张产品图片。

        Args:
            source_path: 源图片路径
            supplier_name: 供应商名称
            product_name: 产品名称（用于命名）

        Returns:
            存储后的图片路径
        """
        src = Path(source_path)
        if not src.exists():
            raise FileNotFoundError(f"图片文件不存在: {source_path}")

        supplier_dir = self.base_dir / supplier_name
        supplier_dir.mkdir(exist_ok=True)

        # 用产品名+原始扩展名重命名
        ext = src.suffix.lower()
        safe_name = product_name.replace("/", "_").replace(" ", "_")[:50]
        dest = supplier_dir / f"{safe_name}{ext}"

        # 避免覆盖，加序号
        counter = 1
        while dest.exists():
            dest = supplier_dir / f"{safe_name}_{counter}{ext}"
            counter += 1

        shutil.copy2(src, dest)
        return str(dest)

    def find_image(self, product_name: str, supplier_name: str = None) -> Optional[str]:
        """按产品名查找图片。

        Args:
            product_name: 产品名称关键词
            supplier_name: 供应商名称，为None则搜索所有

        Returns:
            找到的图片路径，未找到返回None
        """
        search_dirs = (
            [self.base_dir / supplier_name]
            if supplier_name
            else list(self.base_dir.iterdir())
        )

        for d in search_dirs:
            if not d.is_dir():
                continue
            for img in d.glob("*"):
                # 模糊匹配文件名
                if product_name.lower() in img.stem.lower():
                    return str(img)

        return None

    def list_supplier_images(self, supplier_name: str) -> List[str]:
        """列出某供应商的所有图片"""
        supplier_dir = self.base_dir / supplier_name
        if not supplier_dir.exists():
            return []
        return [str(p) for p in supplier_dir.glob("*") if p.suffix.lower() in
                [".jpg", ".jpeg", ".png", ".webp", ".bmp"]]