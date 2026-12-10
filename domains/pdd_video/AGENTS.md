# 拼多多视频域 · 就近说明书（子目录版）

> 只讲**拼多多视频域**。全局规矩以仓库根 `AGENTS.md` / `AI开工令.md` 为准，冲突时根文件优先。

## 这个域做什么
带货短视频流水线：选品 → 素材 → 脚本 → 拍摄清单 → 合规检查。
对应文件一眼能看出分工：`product_filter.py`（选品）、`material_source.py`（素材来源）、
`script_builder.py`（脚本）、`shoot_checklist.py`（拍摄清单）、`compliance.py`（合规）、
`harvest.py`（采集）、`models.py`（数据结构）。

**没有独立网页 Hub**，走模块调用。

## 测试怎么跑
```
E:\Python314\python.exe -m pytest tests/unit/test_pdd_compliance.py tests/unit/test_pdd_product_filter.py tests/unit/test_pdd_script_and_checklist.py -q
```

## 红线
- **合规优先**：`compliance.py` 判不通过的素材/话术，不许为了出片而绕过。
- 平台规则会变：改合规规则要写清「依据哪条规则、什么时候看到的」，别凭印象。
- 采集要限速、要能中断；不许把平台内容整站抓下来。
