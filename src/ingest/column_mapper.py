import difflib
import pandas as pd
from typing import Dict, List


# 供应商报价单常见列名模式（持续扩充）
SUPPLIER_COLUMN_PATTERNS = {
    "product_name": ["产品名称", "产品型号", "商品名", "名称", "品名", "灯饰名称", "产品", "商品", "款式", "型号"],
    "product_code": ["货号", "编码", "产品编码", "SKU", "供应商编码", "编号"],
    "spec": ["规格", "光源", "描述", "材质描述", "产品规格", "光源类型"],
    "dimensions": ["尺寸", "规格（MM）", "规格(mm)", "长宽高", "直径", "规格尺寸", "大小", "外形尺寸", "产品尺寸"],
    "packing_dimensions": ["包装尺寸（CM）", "包装尺寸(cm)", "包装尺寸", "外箱尺寸", "装箱尺寸"],
    "material": ["材质", "材料", "主体材质", "灯体材质", "用料"],
    "color": ["颜色", "主要颜色", "色温", "灯光颜色", "表面处理", "电镀", "金色", "银色", "颜色分类"],
    "style": ["风格", "款式风格", "设计风格", "分类"],
    "wattage": ["功率", "瓦数", "瓦", "W", "光源功率", "额定功率"],
    "voltage": ["电压", "额定电压", "输入电压", "V"],
    "weight": ["重量", "净重", "毛重", "产品重量", "KG"],
    "unit_price": ["单价", "带光源价", "报价", "价格", "采购价", "成本价", "进货价", "拿货价", "出厂价", "带光源", "不含光源价"],
    "min_qty": ["起订量", "最小起订", "MOQ", "起批", "最小订单", "最小数量", "起批量"],
    "stock_available": ["库存", "现货", "库存量", "现货数量", "可售库存"],
    "lead_time_days": ["货期", "交期", "供货周期", "生产周期", "交货天数", "出货天数"],
    "image": ["图片", "产品图片", "图片路径", "图片链接", "产品图", "商品图", "附图", "主图"],
    "notes": ["备注", "说明", "描述", "详细信息", "补充说明"],
}

# 淘宝订单常见列名模式
TAOBAO_COLUMN_PATTERNS = {
    "order_no": ["订单编号", "订单号", "编号"],
    "product_title": ["商品标题", "宝贝标题", "商品名称", "宝贝名称", "产品"],
    "sku_info": ["SKU", "规格", "宝贝属性", "销售属性", "产品规格"],
    "quantity": ["数量", "销量", "件数", "购买数量"],
    "buyer_paid": ["实付款", "买家实付", "实付金额", "买家支付", "实收"],
    "platform_fee": ["平台扣点", "佣金", "技术服务费", "平台服务费"],
    "shipping_cost": ["运费", "快递费", "物流费"],
    "order_date": ["下单时间", "订单时间", "交易时间", "创建时间", "日期"],
}


class ColumnMappingError(Exception):
    """列映射过程中发生的错误"""
    pass


class ColumnMapper:
    """
    列名映射器，用于将原始数据中的列名自动或交互式映射到标准列名。

    支持两种使用方式：
    1. 传入 standard_columns 列表，纯模糊匹配
    2. 传入 patterns 字典，按业务语义匹配
    """

    def __init__(self, standard_columns: List[str] = None, patterns: Dict[str, List[str]] = None):
        """
        初始化列名映射器。

        Args:
            standard_columns: 系统定义的标准列名列表（简单模式）
            patterns: 标准字段名→中文别名列表的映射（语义模式）
        """
        self.standard_columns = standard_columns or []
        self.patterns = patterns or {}

    def auto_map(self, df: pd.DataFrame) -> Dict[str, str]:
        """
        自动将DataFrame的列名映射到标准列名。
        优先使用 patterns 语义匹配，fallback 到模糊匹配。

        Args:
            df: 包含原始列名的DataFrame

        Returns:
            匹配结果字典，键为原始列名，值为标准列名
        """
        mapping = {}
        threshold = 0.6

        if self.patterns:
            # 语义模式：两轮匹配
            # 第一轮：精确匹配（别名 == 列名）
            for col in df.columns:
                col_lower = col.strip().lower()
                for std_name, aliases in self.patterns.items():
                    for alias in aliases:
                        if alias.strip().lower() == col_lower:
                            mapping[col] = std_name
                            break
                    if col in mapping:
                        break

            # 第二轮：子串匹配（别名 in 列名 或 列名 in 别名）
            for col in df.columns:
                if col in mapping:
                    continue
                col_lower = col.strip().lower()
                for std_name, aliases in self.patterns.items():
                    for alias in aliases:
                        alias_lower = alias.strip().lower()
                        if alias_lower in col_lower or col_lower in alias_lower:
                            mapping[col] = std_name
                            break
                    if col in mapping:
                        break

        if self.standard_columns:
            # 模糊匹配模式：对未匹配的列做模糊匹配
            for col in df.columns:
                if col in mapping:
                    continue
                best_match = None
                highest_ratio = 0
                for std_col in self.standard_columns:
                    ratio = difflib.SequenceMatcher(None, col, std_col).ratio()
                    if ratio > highest_ratio:
                        highest_ratio = ratio
                        best_match = std_col
                if highest_ratio >= threshold:
                    mapping[col] = best_match

        return mapping

    def get_unmapped_columns(self, df: pd.DataFrame) -> List[str]:
        """获取未映射的列名列表"""
        mapping = self.auto_map(df)
        return [col for col in df.columns if col not in mapping]

    def get_sample_data(self, df: pd.DataFrame, n: int = 3) -> pd.DataFrame:
        """获取前N行样本数据用于预览"""
        return df.head(n)

    def interactive_map(self, df: pd.DataFrame) -> Dict[str, str]:
        """
        交互式列名映射。当自动匹配置信度低时，提示用户确认映射关系。

        Args:
            df: 包含原始列名的DataFrame

        Returns:
            用户确认后的列名映射字典
        """
        mapping = self.auto_map(df)
        unmapped_columns = [col for col in df.columns if col not in mapping]

        if not unmapped_columns:
            return mapping

        print("\n以下列名无法自动匹配，请手动选择对应的标准列名：")
        for col in unmapped_columns:
            print(f"\n原始列名: '{col}'")
            for i, std_col in enumerate(self.standard_columns, 1):
                print(f"  {i}. {std_col}")

            while True:
                try:
                    choice = input("请选择对应的标准列名编号 (0=跳过, 默认1): ").strip()
                    if choice == "" or choice == "1":
                        mapping[col] = self.standard_columns[0]
                        break
                    elif choice == "0":
                        break
                    else:
                        choice_idx = int(choice) - 1
                        if 0 <= choice_idx < len(self.standard_columns):
                            mapping[col] = self.standard_columns[choice_idx]
                            break
                        else:
                            print(f"无效输入，请输入0-{len(self.standard_columns)}之间的数字")
                except ValueError:
                    print("请输入有效的数字")

        return mapping