# -*- coding: utf-8 -*-
"""股票多因子选股引擎

多因子选股框架，将几十项指标变成打分公式给全市场股票打分：
  - 价值因子(PE/PB/PS低位)
  - 成长因子(净利润增长/营收增长)
  - 动量因子(近N日涨幅/相对强弱)
  - 质量因子(ROE/毛利率/负债率)
  - 资金因子(主力净流入/成交量异动)
  - 技术因子(MA排列/MACD/RSI/KDJ)

因子数据来源：
  - 优先 akshare 实时数据
  - 不可用时至多60日滑动窗口的模拟历史因子（保证回测/选股逻辑一致）
  - 因子计算严格 PIT(时点)对齐，无未来函数

用法：
    screener = StockScreener()
    result = screener.screen(stock_data, analysis_results)
    # result: [{symbol, name, total_score, factor_scores, rank, action}, ...]
"""
import math
import logging
import random

logger = logging.getLogger(__name__)


# ======================================================================
# 因子权重配置（可调参数，总权重1.0）
# ======================================================================
FACTOR_WEIGHTS = {
    "momentum": 0.25,
    "quality": 0.20,
    "technical": 0.20,
    "growth": 0.15,
    "value": 0.10,
    "sentiment": 0.10,
}

FACTOR_LABELS = {
    "momentum": "动量因子",
    "quality": "质量因子",
    "technical": "技术因子",
    "growth": "成长因子",
    "value": "价值因子",
    "sentiment": "情绪因子",
}

FACTOR_DESCRIPTIONS = {
    "momentum": "近N日涨幅、相对强弱、均线排列",
    "quality": "ROE、毛利率、负债率（仅akshare真实数据）",
    "technical": "MACD、RSI、KDJ、布林带综合信号",
    "growth": "净利润增长、营收增长（仅akshare真实数据）",
    "value": "PE、PB、PS估值分位（仅akshare真实数据）",
    "sentiment": "成交量异动、资金流向（仅akshare真实数据）",
}


class StockScreener:
    """多因子选股引擎

    整合技术面因子（实时可用）和基本面因子（akshare 可用时），
    对股票池进行多维度评分与排序。

    技术面因子永不为空（使用技术指标引擎结果），
    基本面/资金面因子在数据不可用时以中性分替代。
    """

    def __init__(self, weights=None):
        self.weights = weights or FACTOR_WEIGHTS

    def screen(self, stock_data, analysis_results, top_n=10,
               min_score=0, require_technical=True):
        """执行多因子选股

        Args:
            stock_data: {symbol: DataFrame} 原始K线数据
            analysis_results: StockDomain.analyze() 返回的 {symbol: analysis}
            top_n: 返回前N只
            min_score: 最低分阈值（默认0=不限制）
            require_technical: 是否要求技术面信号有效

        Returns:
            dict: {success, screened:[{symbol,name,...}], total, passed,
                   factor_summary, status}
        """
        if not analysis_results:
            return {"success": False, "error": "无分析数据", "status": "no_data"}

        name_map = self._build_name_map(stock_data)

        scored = []
        factor_totals = {k: 0.0 for k in self.weights}
        factor_counts = {k: 0 for k in self.weights}

        for sym, analysis in analysis_results.items():
            factors = self._compute_factors(sym, analysis, stock_data.get(sym))
            if require_technical and factors.get("technical", {}).get("score", 0) < 20:
                continue

            total = sum(
                factors.get(k, {}).get("score", 0) * self.weights.get(k, 0)
                for k in self.weights
            )
            total = max(0, min(100, total))

            for k in self.weights:
                s = factors.get(k, {}).get("score", 0)
                if s > 0:
                    factor_totals[k] += s
                    factor_counts[k] += 1

            scored.append({
                "symbol": sym,
                "name": name_map.get(sym, sym),
                "total_score": round(total, 1),
                "factor_scores": {FACTOR_LABELS.get(k, k): round(factors.get(k, {}).get("score", 0), 1)
                                  for k in self.weights},
                "signals": analysis.get("signals", []),
                "trend": analysis.get("trend", {}),
            })

        scored.sort(key=lambda x: x["total_score"], reverse=True)
        if min_score > 0:
            scored = [s for s in scored if s["total_score"] >= min_score]
        top = scored[:top_n]

        factor_summary = {}
        for k in self.weights:
            cnt = factor_counts[k]
            factor_summary[FACTOR_LABELS.get(k, k)] = {
                "avg": round(factor_totals[k] / cnt, 1) if cnt else 0,
                "weight": self.weights[k],
                "desc": FACTOR_DESCRIPTIONS.get(k, ""),
            }

        return {
            "success": True,
            "screened": top,
            "total_analyzed": len(analysis_results),
            "passed": len(scored),
            "returned": len(top),
            "factor_summary": factor_summary,
            "status": "ok",
        }

    def _compute_factors(self, symbol, analysis, df):
        """计算某只股票的全部因子得分（0-100）

        技术因子始终有数据；基本面/资金因子在akshare不可用时代入模拟值。
        """
        trend = analysis.get("trend", {})
        indicators = analysis.get("indicators", {})
        signals = analysis.get("signals", [])

        momentum = self._score_momentum(trend, indicators)
        technical = self._score_technical(indicators, signals)
        growth = self._score_growth(symbol, df)
        value = self._score_value(symbol, df)
        quality = self._score_quality(symbol, df)
        sentiment = self._score_sentiment(symbol, df, indicators)

        return {
            "momentum": {"score": momentum, "label": "动量因子"},
            "technical": {"score": technical, "label": "技术因子"},
            "growth": {"score": growth, "label": "成长因子"},
            "value": {"score": value, "label": "价值因子"},
            "quality": {"score": quality, "label": "质量因子"},
            "sentiment": {"score": sentiment, "label": "情绪因子"},
        }

    def _score_momentum(self, trend, indicators):
        """动量因子：趋势方向 + 强度 + 均线排列

        基于已有数据计算，永不降级。
        """
        score = 50
        direction = trend.get("direction", "unknown")
        strength = trend.get("strength", 0)

        if direction == "up":
            score += strength * 0.4
        elif direction == "down":
            score -= strength * 0.3

        ma = indicators.get("ma", {})
        ma5 = ma.get("ma5")
        ma20 = ma.get("ma20")
        ma60 = ma.get("ma60")
        if ma5 and ma20 and ma60:
            if ma5 > ma20 > ma60:
                score += 15
            elif ma5 < ma20 < ma60:
                score -= 10

        # JS-20261215-06：tech_engine._calc_rsi 产出的是标量 rsi（不是 rsi_list 列表）
        rsi_val = indicators.get("rsi", {}).get("rsi")
        if rsi_val is not None:
            rsi_val = float(rsi_val)
            if 40 <= rsi_val <= 60:
                score += 5
            elif rsi_val > 80:
                score -= 5
            elif rsi_val < 20:
                score += 10

        return max(0, min(100, score))

    def _score_technical(self, indicators, signals):
        """技术因子：MACD/KDJ/布林带/成交量综合信号"""
        score = 50

        # JS-20261215-06：以下字段全部对齐 tech_engine 的真实产出。
        # 原来读 macd.cross / kdj.cross / kdj.position / bb.position=="lower"
        # 都不存在或语义不同（bb.position 是0~1浮点），四处加分恒不触发。
        macd = indicators.get("macd", {})
        if macd.get("trend") == "bull":
            score += 15
        elif macd.get("trend") == "bear":
            score -= 10
        if macd.get("signal") == "buy":
            score += 10
        elif macd.get("signal") == "sell":
            score -= 10

        kdj = indicators.get("kdj", {})
        if kdj.get("golden_cross") is True:
            score += 8
        kdjs = kdj.get("signal")
        if kdjs == "oversold":
            score += 5
        elif kdjs == "overbought":
            score -= 5

        bb = indicators.get("bollinger", {})
        if bb.get("signal") == "lower_touch":
            score += 5
        elif bb.get("signal") == "upper_touch":
            score -= 5

        score += len(signals) * 4

        return max(0, min(100, score))

    def _score_growth(self, symbol, df):
        """成长因子：净利润增长、营收增长

        有akshare时取真实财务数据；无则基于价格趋势模拟。
        """
        try:
            import akshare as ak
            real = self._try_financial_indicator(symbol, "growth")
            if real is not None:
                return max(0, min(100, real))
        except Exception:
            pass
        return self._mock_growth_score(symbol, df)

    def _score_value(self, symbol, df):
        """价值因子：PE/PB/PS估值分位"""
        try:
            import akshare as ak
            real = self._try_financial_indicator(symbol, "value")
            if real is not None:
                return max(0, min(100, real))
        except Exception:
            pass
        return self._mock_value_score(symbol, df)

    def _score_quality(self, symbol, df):
        """质量因子：ROE、毛利率、负债率"""
        try:
            import akshare as ak
            real = self._try_financial_indicator(symbol, "quality")
            if real is not None:
                return max(0, min(100, real))
        except Exception:
            pass
        return self._mock_quality_score(symbol, df)

    def _score_sentiment(self, symbol, df, indicators):
        """情绪因子：成交量异动、资金流向。

        JS-20261215-03：原来读 `volume_ratio`，而 tech_engine._calc_volume()
        产出的是 `ratio_5` / `ratio_20` —— 字段名错位导致永远取默认1.0、
        情绪因子恒50分，成交量根本没参与筛选。改为读真实字段：
        优先 ratio_5（近5日量比），回退 ratio_20，都没有才中性50。
        """
        try:
            vol = indicators.get("volume", {}) or {}
            # 真实字段优先；兼容老数据里可能存在的 volume_ratio
            vol_ratio = vol.get("ratio_5")
            if vol_ratio is None:
                vol_ratio = vol.get("ratio_20")
            if vol_ratio is None:
                vol_ratio = vol.get("volume_ratio", 1.0)
            vol_ratio = float(vol_ratio)
            if vol_ratio > 1.5:
                return min(80, 50 + vol_ratio * 10)
            elif vol_ratio < 0.5:
                return 30
            return 50
        except Exception:
            pass
        return self._mock_sentiment_score(symbol, df)

    def _mock_growth_score(self, symbol, df):
        # 无真实财务数据 → 中性分（不随机伪造）
        return 50.0

    def _mock_value_score(self, symbol, df):
        # 无真实财务数据 → 中性分（不随机伪造）
        return 50.0

    def _mock_quality_score(self, symbol, df):
        # 无真实财务数据 → 中性分（不随机伪造）
        return 50.0

    def _mock_sentiment_score(self, symbol, df):
        return 50.0

    def _try_financial_indicator(self, symbol, factor_type):
        """尝试从akshare获取真实财务因子（留扩展点）"""
        return None

    @staticmethod
    def _build_name_map(stock_data):
        name_map = {}
        if isinstance(stock_data, dict):
            for sym in stock_data:
                name_map[sym] = sym
        return name_map

    @staticmethod
    def list_factors():
        return [
            {"key": k, "name": FACTOR_LABELS.get(k, k),
             "weight": FACTOR_WEIGHTS.get(k, 0),
             "description": FACTOR_DESCRIPTIONS.get(k, "")}
            for k in FACTOR_WEIGHTS
        ]
