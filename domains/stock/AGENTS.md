# 股票域 · 就近说明书（子目录版）

> 只讲**股票域**。全局规矩以仓库根 `AGENTS.md` / `AI开工令.md` 为准，冲突时根文件优先。

## 这个域做什么
行情抓取 → 选股筛选 → 情绪/日报；网页有 `/stock` 与 `/stock/dashboard`，
`/stock/daily-sentiment` 对应 A 股情绪日报页面。

## 代码在哪
- `domains/stock/domain.py`：域入口
- `fetcher.py` 行情抓取 / `stock_screener.py` 选股筛选 / `stock_gui.py` 桌面视图
- 情绪日报相关产物在 `deliverables/`（由独立计划任务「A股情绪日报_每周…」生成）

## 测试怎么跑
```
E:\Python314\python.exe -m pytest tests/integration/test_stock_domain.py tests/unit/test_stock_cache_meta.py -q
```

## 红线
- 行情数据必须有时间戳；「今天的价格」不能拿历史数据冒充。
- 选股结果是**筛选**不是**推荐**，文案里不许出现「稳赚/必涨」。
- 抓不到就报错，不许返回空列表当「没有符合条件的股票」。
