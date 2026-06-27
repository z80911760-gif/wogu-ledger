"""渥古灯饰 — 数据库初始化脚本（仅建表，不生成模拟数据）"""
import sys
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

from src.db import init_db, get_session
from sqlalchemy import text
from src.models import Base

def main():
    db_path = PROJECT / 'wogu_ledger.db'
    if db_path.exists():
        db_path.unlink()
        print(f'🗑️  已删除旧数据库: {db_path}')

    init_db()
    s = get_session()
    try:
        # 仅建表，不插数据
        s.execute(text("SELECT 1"))
        s.commit()
        print('✅ 数据库已初始化（空库，无模拟数据）')
        print('📊 表结构:')
        for t in Base.metadata.sorted_tables:
            print(f'   - {t.name}')
    finally:
        s.close()

    # 确保图片目录存在
    for d in ['data/images', 'data/thumbnails']:
        (PROJECT / d).mkdir(parents=True, exist_ok=True)

    print('✅ 初始化完成')

if __name__ == '__main__':
    main()