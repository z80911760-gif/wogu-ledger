# 渥古灯饰智能财务系统

电商全案财务大脑。从淘宝销售订单 + 供应商报价单出发，把"供应商报价 → 店铺产品 → 撞单关联 → 真实纯利"
这条链路打通，按店铺、按产品算出每一笔生意的真实利润。

[![CI](https://github.com/z80911760-gif/wogu-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/z80911760-gif/wogu-ledger/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

## 功能概览

- **供应商报价导入**：Excel/CSV，支持一个文件多个工作表（按年份/灯型分表），自动识别真实表头行
  （跳过公司抬头/地址等说明文字），自动按工作表名分类产品类型，自动提取报价表里的内嵌图片
  （兼容 WPS 和标准 Excel 两种图片存储格式）并按行对齐到对应产品。
- **店铺产品 / 订单 / 退货导入**：千牛后台导出的 CSV，强制按店铺隔离（同名产品在不同店铺各自独立核算）。
- **撞单匹配**：店铺产品 → 人工直接搜索并选定对应的供应商报价，精准关联，不依赖自动模糊匹配。
- **利润核算**：精确模式（用订单里的真实平台扣点/运费/税务成本逐笔计算）+ 速算模式（按净销售额固定比例估算），
  支持光源成本、推广费、固定开支（人工/场租/水电）按店铺分摊。
- **预警中心**：亏损/低利润产品预警、死货（长期无销量）预警。
- **逐条编辑**：报价 / 图库产品 / 匹配关系，均支持"解锁 → 修改文案/价格/规格/图片 → 锁定保存"的防误改流程。
- **登录门禁**：公司内网共享密码访问，避免数据完全暴露。

## 技术栈

- 后端：Python 3.9+ · Flask · SQLAlchemy 2.0 · SQLite
- 前端：原生 HTML/CSS/JS（无构建步骤，直接由 Flask 提供静态文件）
- 数据处理：pandas · openpyxl
- 辅助看板：Streamlit（次要界面，主力是 Flask 看板）
- 图片相似度匹配：CLIP + FAISS（**当前未接入主界面，见下方"已知限制"**）

## 项目结构

```
wogu-ledger/
├── cli.py                  # CLI 入口（init / import / report）
├── api_server.py           # Flask 主看板后端（端口 8899，主力界面）
├── src/
│   ├── models.py           # 核心数据模型：供应商/报价/产品/店铺SKU/订单/退货/成本设置
│   ├── db.py                # SQLite 初始化
│   ├── ingest/              # 供应商报价解析、店铺商品解析、淘宝订单解析、列名自动映射
│   ├── matcher/              # 图片/文字相似度匹配（实验性，见下方说明）
│   ├── finance/              # 成本分摊与利润计算
│   ├── alerts/                # 利润率预警、死货预警
│   ├── services/               # CLI / Flask / Streamlit 共用的导入入库逻辑
│   └── dashboard/               # Streamlit 辅助看板
├── static/                   # Flask 主看板前端（dashboard.html/js/css）
├── scripts/                  # 数据库初始化、自动备份脚本
├── tests/                    # pytest 用例
├── setup.sh / run.sh          # macOS / Linux 一键初始化与启动
└── setup.bat / run.bat         # Windows 一键初始化与启动（run.bat 可重复双击，自愈合环境）
```

## 快速开始

### macOS / Linux

```bash
git clone https://github.com/z80911760-gif/wogu-ledger.git
cd wogu-ledger
./setup.sh   # 建虚拟环境、装依赖、初始化空数据库
./run.sh     # 启动，终端会打印本机地址和局域网访问地址
```

### Windows

```
双击 run.bat
```
首次双击会自动建环境、装依赖、初始化数据库（需要几分钟）；之后每次双击直接启动。
首次启动会在窗口里打印一个随机登录密码，也可以提前用 `set WOGU_PASSWORD=你的密码` 固定密码。

启动后打开终端打印的地址（如 `http://192.168.x.x:8899`），输入密码登录即可使用。

### 部署到公司内网供全员使用

找一台公司里常年开机的电脑跑 `run.sh`/`run.bat`，员工连公司 WiFi/内网，浏览器打开终端打印的局域网地址即可。
**不要在路由器上为 8899 端口做公网端口转发**——一转发就等于把财务系统暴露在公网上。

## 关键命令

```bash
pytest tests/ -v                              # 跑测试（已排除耗时的脚本式自检文件，见 tests/conftest.py）
ruff check src/ cli.py api_server.py           # 静态检查
python cli.py init                             # 初始化数据库
python cli.py import --type taobao --file data/xxx.xlsx
python cli.py import --type supplier --file data/xxx.xlsx
python scripts/backup_db.py --keep 14          # 备份数据库（保留最近14份）
streamlit run src/dashboard/app.py             # 启动辅助看板（可选）
```

## 已知限制

- **图片自动匹配是实验性功能，未接入主界面**：`src/matcher/image_matcher.py` 用 CLIP + FAISS
  做图片相似度检索，但 Flask 主看板的"匹配"页已改为人工直选供应商报价（更准确、可控）。
  跨摄影棚拍摄的商品图天然存在角度/灯光/背景差异，纯图像相似度的自动匹配在小数据量场景下
  误判率偏高，所以目前不作为默认路径——如果你的场景图片数量很大、人工选不过来，
  可以在此基础上重新接入，建议保留人工确认这一步、不要做成全自动确认。
- **共享密码登录**：目前是全公司一个密码，不区分操作人。如需审计"谁改了什么"，需要先做成
  独立账号体系。
- **仅内网访问**：默认面向公司局域网部署，不含公网访问所需的反向代理/HTTPS/限流等配置。

## License

[MIT](LICENSE)
