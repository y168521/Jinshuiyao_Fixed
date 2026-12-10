# 足球域 · 就近说明书（子目录版）

> 只讲**足球域**。全局规矩以仓库根 `AGENTS.md` / `AI开工令.md` 为准，冲突时根文件优先。

## 这个域做什么
赛事数据抓取 → 赛果复盘 → 概率参考；网页有 `/football` 与 `/football/dashboard`。

## 代码在哪
- `domains/football/domain.py`：域入口
- `fetcher.py`：赛事数据抓取
- 历史真实赛果 CSV 只作**回测 / 复盘素材**，不是预测输入

## 测试怎么跑
```
E:\Python314\python.exe -m pytest tests/ -q -k football
```

## 红线（这个域最容易踩）
- 赛果必须来自**官方可核验来源**；缺就写缺，**禁止估算或编造**。
  `tools/auto_data_truth.py` 现在唯一的警告就来自这里（缺官方完赛结果 → 整条数据链会被判 `degraded`）。
- 概率输出只能说「参考」，不许包装成投注建议。
- 补数据时不要把「预测值」写进「实际结果」字段——这会污染全部回测。
