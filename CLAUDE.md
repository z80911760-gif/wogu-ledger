# CLAUDE.md — 渥古灯饰智能财务系统

## 项目概述
渥古灯饰的电商全案财务大脑。从淘宝销售订单 + 供应商报价单出发，
通过 AI 图片撞单匹配，自动计算每笔订单的真实纯利。

## 技术栈
- Python 3.11+ | SQLite (SQLAlchemy ORM) | Streamlit (看板)
- sentence-transformers (CLIP ViT-B-32) | FAISS (向量索引)
- pandas (数据清洗) | Click (CLI) | pytest (测试)

## 项目结构
```
wogu-ledger/
├── cli.py                  # CLI入口
├── src/
│   ├── models.py           # 7张核心表: suppliers, quotes, skus, orders, returns, marketing, fixed_costs
│   ├── db.py               # SQLite初始化
│   ├── ingest/             # 淘宝订单解析 + 供应商报价解析
│   ├── matcher/            # CLIP图片撞单 + 文本匹配
│   ├── finance/            # 纯利计算 + 进销存 + 对账单
│   ├── dashboard/          # Streamlit看板
│   └── alerts/             # 死货预警 + 利润率熔断
├── data/                   # 原始数据 (gitignore)
├── tests/
└── requirements.txt
```

## 编码规范
- 所有注释、docstring、CLI输出、用户界面 必须使用中文
- 类型注解: 所有函数参数和返回值必须有类型注解
- 数据模型: 使用 SQLAlchemy 2.0 style (Mapped, mapped_column)
- 错误处理: 自定义异常类，不裸抛 Exception
- 导入顺序: 标准库 → 第三方 → 本地模块

## 关键命令
```bash
pip install -r requirements.txt    # 安装依赖
pytest tests/ -v                   # 运行测试
black src/ tests/                  # 格式化
ruff check src/ tests/             # 检查
python cli.py init                 # 初始化数据库
python cli.py import --type taobao --file data/xxx.xlsx
python cli.py import --type supplier --file data/xxx.xlsx
python cli.py match --sku-id 123
python cli.py report --date 2026-06-17
streamlit run src/dashboard/app.py
```

## 测试要求
- 每个模块对应 test_*.py
- 关键路径覆盖率 > 80%
- 必须测试: 正常数据、空文件、缺列、乱码、边界值

## 工作流
1. 改代码前先跑现有测试
2. 写完功能立即写测试
3. 提交前: black + ruff + pytest 全过
4. Git commit: 中文，"模块名: 做了什么"