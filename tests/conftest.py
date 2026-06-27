"""pytest 配置

test_integration.py / test_real_supplier.py / test_e2e.py 是脚本式自检文件
（用自己的 check()/print() 计数体系，不是 pytest 测试函数，跑到最后会
sys.exit(1) 报告失败数），直接被 pytest 收集会在 import 阶段触发
INTERNALERROR 让整个 `pytest tests/` 崩溃。排除它们后仍可用
`python tests/xxx.py` 直接当脚本跑。
"""

collect_ignore = [
    "test_integration.py",
    "test_real_supplier.py",
    "test_e2e.py",
]
