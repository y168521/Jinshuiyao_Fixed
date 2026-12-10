# 基金域 · 就近说明书（子目录版）

> 只讲**基金域**。全局规矩以仓库根 `AGENTS.md` / `AI开工令.md` 为准，冲突时根文件优先。

## 这个域做什么
基金数据抓取 → 指标计算 → 风险画像 → 日报生成；网页有 `/fund` 与 `/fund/dashboard`。

## 代码在哪
- `domains/fund/domain.py`：域入口（薄委托，真实逻辑在下面这些）
- `fetcher.py` 抓数据 / `analyzer.py` 算指标 / `fund_metrics.py` 指标定义
- `fund_profile_risk.py` 风险画像 / `fund_backtest.py` 回测 / `fund_cache.py` 缓存
- `fund_gui.py` 桌面视图
- `core/dispatch/dispatch_fund.py`：AI 助手侧的分发入口（fetch→analyze→generate）

## 测试怎么跑
```
E:\Python314\python.exe -m pytest tests/unit/test_fund_domain.py tests/unit/test_fund_metrics.py tests/unit/test_fund_profile_risk.py -q
```

## 红线
- 收益率/回测数字必须能解释来源，不许用「看起来合理」的数字填空。
- 抓不到数据要显式报错降级，不许吞成空列表当「今天没数据」。
- 基金日报会发桌面通知——通知不许弹控制台黑窗（`creationflags` 必须 `0x08000000`）。
