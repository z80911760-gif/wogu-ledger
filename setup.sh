#!/bin/bash
# 渥古灯饰 — 一键初始化
set -e
cd "$(dirname "$0")"

echo "=== 渥古灯饰 · 初始化 ==="

# 虚拟环境
if [ ! -d ".venv" ]; then
    python3 -m venv .venv
fi
source .venv/bin/activate
pip install -q flask flask-cors pandas openpyxl sqlalchemy streamlit 2>/dev/null

# 重建数据库
rm -f wogu_ledger.db
python -c "from src.db import init_db; init_db(); print('数据库初始化完成')"

# 导入捷觅照明真蚕丝数据
python << 'EOF'
from src.ingest.supplier_parser import parse_supplier_quotes
from src.db import init_db, get_session
from src.models import Supplier, SupplierQuote
import pandas as pd, os

init_db()
s = get_session()

supplier = Supplier(name='捷觅照明真蚕丝', short_code='JM')
s.add(supplier)
s.flush()

df, images = parse_supplier_quotes(
    os.path.expanduser('~/Desktop/真蚕丝报价表（4月24压缩更新）.xlsx'),
    supplier_name='捷觅照明真蚕丝'
)

count = 0
for _, row in df.iterrows():
    q = SupplierQuote(
        supplier_id=supplier.id,
        product_name=str(row['product_name']),
        spec=str(row.get('spec','')) if pd.notna(row.get('spec')) else None,
        dimensions=str(row.get('dimensions','')) if pd.notna(row.get('dimensions')) else None,
        is_mm_dimensions=bool(row.get('is_mm_dimensions', False)),
        packing_dimensions=str(row.get('packing_dimensions','')) if pd.notna(row.get('packing_dimensions')) else None,
        material=str(row.get('material','')) if pd.notna(row.get('material')) else None,
        color=str(row.get('color','')) if pd.notna(row.get('color')) else None,
        unit_price=float(row['unit_price']),
        notes=str(row.get('notes','')) if pd.notna(row.get('notes')) else None,
    )
    s.add(q)
    count += 1

s.commit()
print(f'导入: {count} 条报价')
s.close()
EOF

echo ""
echo "=== 初始化完成 ==="
echo "启动: ./run.sh"