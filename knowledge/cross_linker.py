# -*- coding: utf-8 -*-
"""
金水谣双库交叉链接器（胼胝体）
================================
连接左脑（MiroFish模型知识库）和右脑（用户知识库），
自动发现两库间的知识关联，支持手动补充。

存储：knowledge/crosslinks.json
算法：标签Jaccard + 标题关键词重叠 + 领域匹配

用法：
    from knowledge.cross_linker import CrossLinker
    linker = CrossLinker()
    linker.discover()           # 自动发现关联
    links = linker.get_links("miro", "a1b2c3d4")  # 查某卡片的跨库链接
"""
import os
import re
import json
import hashlib
import logging
from datetime import datetime

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOWLEDGE_DIR = os.path.join(BASE_DIR, "knowledge")
USER_KB_DIR = os.path.join(KNOWLEDGE_DIR, "用户知识库")
MIROFISH_DB_PATH = os.path.join(KNOWLEDGE_DIR, "mirofish_db.json")
CROSSLINKS_PATH = os.path.join(KNOWLEDGE_DIR, "crosslinks.json")

# 相似度阈值：超过此值才建立链接
# JS-20261206-04：0.25 是拍脑袋定的、从没校准过——实测两库所有配对
# 最高仅 0.187（且那 0.187 是测试残留卡"问答：probe"），真相关的
# "知识库架构优化 ↔ 左脑知识库技术"只有 0.142 → 0 条链接，任务空转。
# 按实测分布校准到 0.13：能连上真相关的知识库主题，仍能挡住无关卡
# （实测"双色球遗漏 ↔ 烤蛋糕"相似度 < 0.02）。
SIMILARITY_THRESHOLD = 0.13

# 测试/占位卡标题特征——这些不该参与跨库关联（JS-20261206-04）
PLACEHOLDER_TITLES = ("probe", "test", "测试", "t")


class CrossLinker:
    """双库交叉链接管理器"""

    def __init__(self):
        self._mirofish_cards = None
        self._user_kb_cards = None

    # ------------------------------------------------------------------
    # 数据加载
    # ------------------------------------------------------------------
    def _load_mirofish(self):
        """加载MiroFish卡片（精简字段）"""
        if self._mirofish_cards is not None:
            return self._mirofish_cards
        cards = []
        try:
            with open(MIROFISH_DB_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            for c in data.get("cards", []):
                cards.append({
                    "id": c.get("id", ""),
                    "title": c.get("title", ""),
                    "tags": c.get("tags", []),
                    "domain": c.get("domain", "general"),
                    "category": c.get("category", ""),
                    "content_preview": c.get("content", "")[:200],
                })
        except (IOError, json.JSONDecodeError) as e:
            logger.error("加载MiroFish失败: %s", e)
        self._mirofish_cards = cards
        return cards

    def _load_user_kb(self):
        """加载用户知识库卡片（从INDEX.json + 文件内容）"""
        if self._user_kb_cards is not None:
            return self._user_kb_cards
        cards = []
        index_path = os.path.join(USER_KB_DIR, "INDEX.json")
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                index = json.load(f)
        except (IOError, json.JSONDecodeError):
            index = []

        for entry in index:
            title = entry.get("title", "")
            tags = entry.get("tags", [])
            filename = entry.get("file", "")
            # 读取文件前200字作为内容预览
            content_preview = ""
            filepath = os.path.join(USER_KB_DIR, filename)
            if os.path.isfile(filepath):
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        content_preview = f.read(400)
                except IOError:
                    pass
            cards.append({
                "id": hashlib.md5(filename.encode()).hexdigest()[:8],
                "title": title,
                "tags": tags,
                "domain": "general",
                "category": "user_kb",
                "content_preview": content_preview,
                "file": filename,
            })
        self._user_kb_cards = cards
        return cards

    # ------------------------------------------------------------------
    # 相似度计算
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize_tags(tags):
        """把整串 tag 拆成单个 tag（JS-20261206-04）。

        实证：右脑库把 `'#workbuddy #大模型agent开发 #Qclaw'` 整串塞进
        tags 的一个元素，Jaccard 永远算不出交集 → 双库链接长期 0 条。
        """
        out = set()
        for t in (tags or []):
            for part in str(t).split():
                part = part.strip().lstrip("#").strip().lower()
                if part:
                    out.add(part)
        return out

    @staticmethod
    def _tokenize(text):
        """中文分词（简易：按标点和空格切 + 2字bigram）"""
        # 去除标点，保留中文、英文、数字
        clean = re.sub(r'[^\w\u4e00-\u9fff]', ' ', text.lower())
        words = set(clean.split())
        # 对中文部分生成bigram
        chinese = re.findall(r'[\u4e00-\u9fff]+', text.lower())
        for seg in chinese:
            for i in range(len(seg) - 1):
                words.add(seg[i:i+2])
        return words

    def _similarity(self, card_a, card_b):
        """计算两张卡片的综合相似度（0~1）"""
        score = 0.0

        # 1. 标签Jaccard（权重0.4）——先规范化整串 tag（JS-20261206-04）
        tags_a = self._normalize_tags(card_a.get("tags", []))
        tags_b = self._normalize_tags(card_b.get("tags", []))
        if tags_a and tags_b:
            jaccard = len(tags_a & tags_b) / len(tags_a | tags_b)
            score += jaccard * 0.4

        # 2. 标题关键词重叠（权重0.35）
        title_a = self._tokenize(card_a.get("title", ""))
        title_b = self._tokenize(card_b.get("title", ""))
        if title_a and title_b:
            overlap = len(title_a & title_b) / min(len(title_a), len(title_b))
            score += overlap * 0.35

        # 2b. 关键词命中（JS-20261206-04，权重0.15）：
        # 长标题里 bigram 集合大，交集占比被稀释；但"知识库/AI/模型"这类
        # 高信息量词同时出现，是跨库关联的强信号。用倒排式命中奖励补回。
        # 要求命中词 >=2 个且每个长度>=2，避免"的/了"这类噪声误连。
        common = title_a & title_b
        meaningful = {w for w in common if len(w) >= 2 and not w.isdigit()}
        if len(meaningful) >= 2:
            score += min(len(meaningful) / 8.0, 1.0) * 0.15

        # 3. 内容预览关键词重叠（权重0.15）
        content_a = self._tokenize(card_a.get("content_preview", ""))
        content_b = self._tokenize(card_b.get("content_preview", ""))
        if content_a and content_b:
            # 取交集占较小集合的比例
            overlap = len(content_a & content_b) / min(len(content_a), len(content_b))
            score += min(overlap, 1.0) * 0.15

        # 4. 领域匹配加分（权重0.1）
        if card_a.get("domain") == card_b.get("domain") and card_a.get("domain") != "general":
            score += 0.1

        return round(score, 4)

    # ------------------------------------------------------------------
    # 核心功能：自动发现链接
    # ------------------------------------------------------------------
    def discover(self, threshold=None, save=True):
        """
        自动发现两库间的关联。

        返回:
            {
                "new_links": [...],     # 新发现的链接
                "total_links": int,     # 链接总数
                "mirofish_count": int,
                "user_kb_count": int,
            }
        """
        if threshold is None:
            threshold = SIMILARITY_THRESHOLD

        # 重置缓存，确保读最新数据
        self._mirofish_cards = None
        self._user_kb_cards = None

        miro_cards = self._load_mirofish()
        user_cards = self._load_user_kb()

        # 加载已有链接
        existing = self._load_links()
        existing_pairs = set()
        for link in existing.get("links", []):
            pair = (link["source_id"], link["target_id"])
            existing_pairs.add(pair)

        new_links = []
        for uc in user_cards:
            # 跳过测试残留卡（"t"、"问答：probe"），
            # 否则它们会因为标题短、bigram 占比高而虚假霸榜（JS-20261206-04）
            title_lower = str(uc.get("title", "")).lower().strip()
            if title_lower in PLACEHOLDER_TITLES or any(
                    p in title_lower for p in ("probe", "测试")):
                continue
            for mc in miro_cards:
                pair = (mc["id"], uc["id"])
                if pair in existing_pairs:
                    continue
                sim = self._similarity(mc, uc)
                if sim >= threshold:
                    new_links.append({
                        "source_id": mc["id"],
                        "source_lib": "mirofish",
                        "source_title": mc["title"],
                        "target_id": uc["id"],
                        "target_lib": "user_kb",
                        "target_title": uc["title"],
                        "target_file": uc.get("file", ""),
                        "similarity": sim,
                        "relation": "auto_similar",
                        "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                    })

        # 按相似度降序
        new_links.sort(key=lambda x: x["similarity"], reverse=True)

        # 空转必须告警，不许"完成 0 条"静默过去（JS-20261206-04）
        # JS-20261207-01：带上已有链接数，否则"已连好、本轮无新增"会每轮假警。
        self._warn_if_empty({
            "new_links": new_links,
            "existing_links": len(existing.get("links", [])),
            "mirofish_count": len(miro_cards),
            "user_kb_count": len(user_cards),
        })

        # 合并保存
        if save and new_links:
            all_links = existing.get("links", []) + new_links
            self._save_links(all_links)

        return {
            "new_links": new_links,
            "total_links": len(existing.get("links", [])) + len(new_links),
            # JS-20261207-01：带上已有链接数——否则「已连好、本轮无新增」会被
            # 误判成「信号失真」，每轮正常同步都弹假警（狼来了）。
            "existing_links": len(existing.get("links", [])),
            "mirofish_count": len(miro_cards),
            "user_kb_count": len(user_cards),
        }

    def _warn_if_empty(self, result):
        """两库都有卡却一条链接都没发现 → 告警（空转不能被"完成"掩盖）。

        注意：已有链接 ≠ 空转。第二次跑 discover 时新链接必然是 0，
        这是幂等，不是故障。只有「已有 + 新增」都为 0 才值得告警。
        """
        if result.get("new_links"):
            return
        if result.get("existing_links", 0) > 0:
            return
        m = result.get("mirofish_count", 0)
        u = result.get("user_kb_count", 0)
        if m > 0 and u > 0:
            logger.warning(
                "[双库链接] 两库共 %d/%d 张卡，且库中原本 0 条链接——"
                "阈值或 tag/关键词信号可能失真，别让空转当成'完成'",
                m, u)

    # ------------------------------------------------------------------
    # 查询链接
    # ------------------------------------------------------------------
    def get_links(self, lib, card_id):
        """
        获取某张卡片的所有跨库链接。

        参数:
            lib: "mirofish" 或 "user_kb"
            card_id: 卡片ID

        返回:
            [{"target_id", "target_lib", "target_title", "target_file",
              "similarity", "relation", "created"}, ...]
        """
        data = self._load_links()
        results = []
        for link in data.get("links", []):
            if link["source_lib"] == lib and link["source_id"] == card_id:
                results.append({
                    "target_id": link["target_id"],
                    "target_lib": link["target_lib"],
                    "target_title": link["target_title"],
                    "target_file": link.get("target_file", ""),
                    "similarity": link["similarity"],
                    "relation": link["relation"],
                    "created": link["created"],
                })
            elif link["target_lib"] == lib and link["target_id"] == card_id:
                results.append({
                    "target_id": link["source_id"],
                    "target_lib": link["source_lib"],
                    "target_title": link["source_title"],
                    "target_file": "",
                    "similarity": link["similarity"],
                    "relation": link["relation"],
                    "created": link["created"],
                })
        # 按相似度降序
        results.sort(key=lambda x: x["similarity"], reverse=True)
        return results

    def get_all_links(self):
        """获取全部链接"""
        data = self._load_links()
        return data.get("links", [])

    def get_stats(self):
        """交叉链接统计"""
        data = self._load_links()
        links = data.get("links", [])
        auto_count = sum(1 for l in links if l.get("relation") == "auto_similar")
        manual_count = sum(1 for l in links if l.get("relation") == "manual")
        return {
            "total_links": len(links),
            "auto_links": auto_count,
            "manual_links": manual_count,
            "last_discovery": data.get("last_discovery", ""),
        }

    # ------------------------------------------------------------------
    # 手动管理
    # ------------------------------------------------------------------
    def add_manual_link(self, source_lib, source_id, source_title,
                        target_lib, target_id, target_title, target_file=""):
        """手动添加一条跨库链接"""
        data = self._load_links()
        links = data.get("links", [])

        # 去重
        for l in links:
            if (l["source_id"] == source_id and l["target_id"] == target_id):
                return {"ok": False, "message": "链接已存在"}

        links.append({
            "source_id": source_id,
            "source_lib": source_lib,
            "source_title": source_title,
            "target_id": target_id,
            "target_lib": target_lib,
            "target_title": target_title,
            "target_file": target_file,
            "similarity": 1.0,
            "relation": "manual",
            "created": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        })
        self._save_links(links)
        return {"ok": True, "message": "链接已添加"}

    def remove_link(self, source_id, target_id):
        """删除一条链接"""
        data = self._load_links()
        links = data.get("links", [])
        new_links = [l for l in links
                     if not (l["source_id"] == source_id and l["target_id"] == target_id)]
        if len(new_links) == len(links):
            return {"ok": False, "message": "未找到该链接"}
        self._save_links(new_links)
        return {"ok": True, "message": "链接已删除"}

    # ------------------------------------------------------------------
    # 存储
    # ------------------------------------------------------------------
    def _load_links(self):
        """加载链接数据"""
        if not os.path.isfile(CROSSLINKS_PATH):
            return {"version": "1.0", "links": [], "last_discovery": ""}
        try:
            with open(CROSSLINKS_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except (IOError, json.JSONDecodeError):
            return {"version": "1.0", "links": [], "last_discovery": ""}

    def _save_links(self, links):
        """保存链接数据（原子写入）"""
        data = {
            "version": "1.0",
            "description": "金水谣双库交叉链接（左脑MiroFish ↔ 右脑用户知识库）",
            "links": links,
            "last_discovery": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        try:
            from utils.safe_json import safe_write_json
            safe_write_json(CROSSLINKS_PATH, data)
        except ImportError:
            import tempfile
            tmp = CROSSLINKS_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CROSSLINKS_PATH)


# ---------------------------------------------------------------------------
# 便捷入口
# ---------------------------------------------------------------------------
_linker_instance = None

def get_linker():
    """获取全局交叉链接器单例"""
    global _linker_instance
    if _linker_instance is None:
        _linker_instance = CrossLinker()
    return _linker_instance
