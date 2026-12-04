# -*- coding: utf-8 -*-
"""拼多多视频子系统（PDD Video Domain）

把 domains/pdd_video/ 下已建好的能力（合规校验 / 选品 / 脚本生成 / 拍摄清单）
包装成 DomainBase 标准契约，接入金水谣统一调度。

设计原则（JS-20261205-14）：
    - **只做适配，不改原有逻辑**：ProductFilter / ScriptBuilder / ComplianceGuard
      / ShootChecklist 全部原样调用，本文件只负责把它们串成标准生命周期。
    - 拿不到数据时**明确降级**（返回 success=False + 原因），不编造结果。
    - 不写任何业务数据文件，纯计算 + 只读。
"""
from __future__ import annotations

import os

from domains.base import DomainBase
from domains.pdd_video.models import ProductItem
from domains.pdd_video.product_filter import ProductFilter
from domains.pdd_video.script_builder import ScriptBuilder
from domains.pdd_video.compliance import ComplianceGuard
from domains.pdd_video.shoot_checklist import ShootChecklist


class PddVideoDomain(DomainBase):
    """拼多多视频带货子系统

    能力：候选商品筛选 → 脚本生成 → 合规校验 → 拍摄清单。
    完全遵循 DomainBase 契约，可由内核统一调度。
    """

    DOMAIN_ID = "pdd_video"
    DESCRIPTION = "拼多多视频带货（选品/脚本/合规/拍摄清单）"

    def __init__(self, config=None):
        super().__init__(config)
        self._filter = None
        self._script = None
        self._compliance = None
        self._checklist = None
        self._status = {}

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------

    def setup(self):
        """初始化四个能力组件（缺依赖不报错，只记降级状态）。"""
        try:
            self._filter = ProductFilter()
            self._status["product_filter"] = "可用"
        except Exception as e:
            self._status["product_filter"] = "降级: %s" % e

        try:
            self._script = ScriptBuilder()
            self._status["script_builder"] = "可用"
        except Exception as e:
            self._status["script_builder"] = "降级: %s" % e

        try:
            self._compliance = ComplianceGuard()
            self._status["compliance"] = "可用"
        except Exception as e:
            self._status["compliance"] = "降级: %s" % e

        try:
            self._checklist = ShootChecklist()
            self._status["shoot_checklist"] = "可用"
        except Exception as e:
            self._status["shoot_checklist"] = "降级: %s" % e

        self._initialized = True
        return True

    def teardown(self):
        """释放组件引用（无外部句柄，置空即可）。"""
        self._filter = self._script = self._compliance = self._checklist = None
        self._initialized = False
        return True

    # ------------------------------------------------------------------
    # 核心流程
    # ------------------------------------------------------------------

    def fetch(self, products=None, **kwargs):
        """接收候选商品清单。

        拼多多选品的真实抓取不在此层（涉及平台与合规），本层只接收
        已给定的候选清单；没有则明确返回空并说明，不编造商品。
        """
        items = []
        for p in (products or []):
            if isinstance(p, ProductItem):
                items.append(p)
            elif isinstance(p, dict):
                try:
                    items.append(ProductItem(**p))
                except Exception:
                    continue
        if not items:
            return {"success": True, "data": [],
                    "message": "未提供候选商品（本层不自行抓取，需外部传入 products）"}
        return {"success": True, "data": items, "message": "接收 %d 个候选商品" % len(items)}

    def analyze(self, data=None, **kwargs):
        """对候选商品做合规筛选 + 打分排序。"""
        items = data or []
        if not items:
            return {"success": False, "error": "无候选商品可分析"}
        if not self._filter:
            return {"success": False, "error": "选品组件未就绪"}
        try:
            ranked = self._filter.filter(items)
            passed = []
            for item, result in ranked:
                passed.append({
                    "goods_id": getattr(item, "goods_id", ""),
                    "goods_name": getattr(item, "goods_name", ""),
                    "score": getattr(result, "score", None),
                    "blocked": getattr(result, "blocked", False),
                    "reasons": getattr(result, "reasons", []),
                })
            return {"success": True, "data": passed,
                    "message": "筛选 %d 个商品" % len(passed)}
        except Exception as e:
            return {"success": False, "error": "选品分析异常: %s" % e}

    def generate(self, params=None, **kwargs):
        """为指定商品生成带货脚本。

        params: {"product": ProductItem|dict, "selling_points": [...], "category": str}
        脚本生成必须提供卖点清单（原 ScriptBuilder.build 的必需输入），
        缺卖点时明确报错，不编造卖点。
        """
        params = params or {}
        product = params.get("product")
        if isinstance(product, dict):
            try:
                product = ProductItem(**product)
            except Exception as e:
                return {"success": False, "error": "商品参数不合法: %s" % e}
        if not product:
            return {"success": False, "error": "缺少 product 参数"}
        selling_points = params.get("selling_points") or kwargs.get("selling_points")
        if not isinstance(selling_points, (list, tuple)) or not selling_points:
            return {"success": False,
                    "error": "缺少 selling_points（卖点清单，必填，不编造）"}
        if not self._script:
            return {"success": False, "error": "脚本组件未就绪"}
        try:
            draft = self._script.build(
                product, list(selling_points),
                category=params.get("category", ""))
            return {"success": True, "data": draft, "message": "脚本已生成"}
        except Exception as e:
            return {"success": False, "error": "脚本生成异常: %s" % e}

    def review(self, predictions=None, actual=None, **kwargs):
        """对脚本/商品做合规复核，判断能否发布。"""
        text = kwargs.get("text") or (actual or {}).get("text") if isinstance(actual, dict) else kwargs.get("text")
        category = kwargs.get("category", "")
        if not text:
            return {"success": False, "error": "缺少待复核文本 text"}
        if not self._compliance:
            return {"success": False, "error": "合规组件未就绪"}
        try:
            violations = self._compliance.check_text(text, category=category)
            publishable = len(violations) == 0
            return {"success": True,
                    "data": {"publishable": publishable,
                             "violations": [getattr(v, "word", str(v)) for v in violations]},
                    "message": "合规：%s（%d 处问题）" % ("可发布" if publishable else "需修改", len(violations))}
        except Exception as e:
            return {"success": False, "error": "合规复核异常: %s" % e}

    def status(self):
        """返回各组件可用状态。"""
        return {
            "ready": self._initialized,
            "domain_id": self.DOMAIN_ID,
            "description": self.DESCRIPTION,
            "components": dict(self._status),
            "note": "本域不自行抓取平台数据，选品需外部传入候选清单",
            "errors": [],
        }

    # ------------------------------------------------------------------
    # 额外便捷入口
    # ------------------------------------------------------------------

    def checklist(self, category=""):
        """返回该品类的拍摄清单项。"""
        if not self._checklist:
            return {"success": False, "error": "拍摄清单组件未就绪"}
        try:
            items = self._checklist.items(category=category)
            return {"success": True,
                    "data": [getattr(i, "name", str(i)) for i in items],
                    "face_required": self._checklist.face_required(category)}
        except Exception as e:
            return {"success": False, "error": "拍摄清单异常: %s" % e}
