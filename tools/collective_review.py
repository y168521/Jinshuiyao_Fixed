# -*- coding: utf-8 -*-
"""集思广益台账（collective review）—— 把「先集思广益、再实际验证」做成可核验的记录。

为什么要有它（2026-12-15 凌晨用户批评 + 自省）
--------------------------------------------------
用户原话：「不要老是闭门造车，每次的任何东西都要先集思广益再实际验证，不能空口白牙瞎扯淡，
要有真凭实据、实际验证论证佐证。」
- 以前的"集思广益"只在文字里写「两路视角/三路视角」，**没有留下任何可核验的原始意见**；
  想写几个名字就写几个名字，没人能查是不是真的问过不同视角。
- 2026-12-15 JS-20261215-15 加的"证据链闸门"只校验文档里有字段（静态形式），
  一个人可以 30 秒编一份过闸——闸门只挡"没写"，挡不住"瞎写"。

本工具把"集思广益"落到**机器可校验的账本**（`docs/集思广益记录/CR-YYYYMMDD-NN.json`）：
  1. start  —— 开一个审议：写清议题、参考文件。
  2. ask    —— **真的调不同模型**（项目免费模型池，禁付费兜底）分别以不同视角独立作答；
               原始回答逐字存证（含 model/provider/时间/错误信息）。少于 2 个不同模型 →
               直接报错，不许同一个模型回答两次充数。
  3. screen —— 筛选甄别（JS-20261215-25 / schema=4）：每条有回答的意见都必须判
               通过/剔除并写具体理由；自动复核（太短/编造引用/空话/雷同复读）有疑点
               不许判通过；剔除的不计票。防复读、注水、假引用混进集思广益。
  4. verdict—— 逐条核实每个通过甄别的意见：采纳 / 部分采纳 / 证伪（+ 需验证，但闭环前必须改掉）。
               采纳/证伪都必须给 `文件:行号` 证据（当场校验文件存在、行号不越界、该行非空）、
               验证方法与输出摘要。空口白牙的"采纳"记不进去。
  5. close  —— 闭环并关联 JS 编号；闭环前会跑一遍 check，不合格拒绝关闭。
  6. check  —— 闸门入口（check_evidence_chain.py 会调用）：不合格即阻断提交。

用法：
    python tools/collective_review.py start "议题" [--context-file docs/x.md]
    python tools/collective_review.py ask <CR-id> [--max-models 3] [--max-tokens 600]
    python tools/collective_review.py screen <CR-id> --idx 0 --result 通过 --reason "具体依据..."
    python tools/collective_review.py verdict <CR-id> --idx 0 --verdict 采纳 \
        --evidence tools/foo.py:12 --verify "python tools/research/verify_x.py" --result "..."
    python tools/collective_review.py check <CR-id>
    python tools/collective_review.py close <CR-id> --js JS-20261215-17
    python tools/collective_review.py list

退出码：0=成功/合规；1=不合规或操作失败。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORE_DIR = os.path.join(ROOT, "docs", "集思广益记录")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# 视角按 kind 分组：互相独立、容易吵架
#   general = 一般议题（流程/机制/结论）
#   code    = 代码质量评审（JS-20261215-18 加：代码质量同样要"先集思广益再实际验证"）
PERSPECTIVES = {
    "general": (
        "数据质量与事实核查专家",
        "工程实现与成本视角",
        "反方与认知偏差视角",
    ),
    "code": (
        "代码正确性审查专家",
        "异常处理与健壮性专家",
        "可测试性与可维护性专家",
        "安全与口径单一真源专家",
    ),
}

VALID_VERDICTS = ("采纳", "部分采纳", "证伪")
PENDING_VERDICT = "需验证"
# JS-20261215-23（schema=2）：结案前必填边界清单，缺一项不许 closed。
BOUNDARY_ITEMS = (
    "空值/空输入",
    "异常路径",
    "重复/并发",
    "旧数据兼容",
    "失败与告警出口",
    "坏样本测试",
)
VALID_BOUNDARY_STATUS = ("已核实", "不适用")
# JS-20261215-23（schema=3）：完美闭环清单——除边界清单外，还必须证明这 6 环都做了。
CLOSURE_ITEMS = (
    "问题实证",
    "双向验证",
    "接入点/告警出口",
    "防漂移/防复发",
    "遗留归零",
    "事后观察",
)
VALID_CLOSURE_STATUS = ("已核实", "不适用")
# JS-20261215-25（schema=4）：筛选甄别——每条模型意见必须先被甄别（通过才计入有效视角；
# 雷同复读/编造引用/空话 → 剔除），防"参假/注水"混进集思广益。
SCREEN_RESULTS = ("通过", "剔除")
SCREEN_ITEMS = ("相关性", "具体性", "引用真实性", "独立性")
DUP_THRESHOLD = 0.60        # 两条意见相似度≥此值 → 判雷同复读，不算独立视角
MIN_SCREEN_REASON = 4       # 甄别理由至少 4 字，不许只点结果
MIN_OPINION_CHARS = 40      # 避免模型回一句"无法判断"也充数
MIN_VIEWS = 2               # 至少要 2 个不同模型的独立意见
JS_ID_RE = re.compile(r"^JS-\d{8}-\d{2}$")
CR_ID_RE = re.compile(r"^CR-\d{8}-\d{2}$")
EVIDENCE_RE = re.compile(r"^\s*(.+):(\d+)\s*$")


def _now():
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def store_dir():
    os.makedirs(STORE_DIR, exist_ok=True)
    return STORE_DIR


def review_path(rid):
    return os.path.join(store_dir(), "%s.json" % rid)


def new_id(now=None):
    """CR-YYYYMMDD-NN：按当天日期续号。"""
    day = (now or datetime.now()).strftime("%Y%m%d")
    pat = re.compile(r"^CR-%s-(\d{2})$" % day)
    nums = []
    for f in os.listdir(store_dir()):
        m = pat.match(os.path.splitext(f)[0])
        if m:
            nums.append(int(m.group(1)))
    return "CR-%s-%02d" % (day, (max(nums) + 1) if nums else 1)


def load(rid):
    p = review_path(rid)
    if not os.path.isfile(p):
        raise FileNotFoundError("找不到审议记录: %s" % rid)
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def save(d):
    p = review_path(d["id"])
    tmp = p + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    # 同步盘（坚果云）偶发短暂占用目标文件 → os.replace 短暂 PermissionError，重试几次
    last = None
    for attempt in range(5):
        try:
            os.replace(tmp, p)
            return
        except PermissionError as e:
            last = e
            import time
            time.sleep(0.2 * (attempt + 1))
    raise last


def start(topic, context_files=None, kind="general"):
    """开一个审议，返回初始记录。kind: general（一般议题）或 code（代码质量评审）。"""
    topic = (topic or "").strip()
    if len(topic) < 4:
        raise ValueError("议题太短，写清楚要审议什么")
    if kind not in PERSPECTIVES:
        raise ValueError("kind 只能是 %s" % list(PERSPECTIVES))
    rid = new_id()
    d = {
        "id": rid,
        "topic": topic,
        "kind": kind,
        "schema": 4,
        "context_files": list(context_files or []),
        "status": "open",
        "created_at": _now(),
        "views": [],
        "screening": {},
        "verdicts": [],
        "boundary": {},
        "closure": {},
        "js": "",
    }
    save(d)
    return d


def _build_prompts(d, perspective, context_chars=6000):
    extra = ""
    if d.get("kind") == "code":
        extra = (
            "这是代码质量评审：只提能落到具体文件/函数/行号的问题；"
            "每条问题必须说清「错在哪、怎么证明、建议怎么改」，没证据的猜测标明是猜测；"
            "引用你批评的原文片段以证明你读过；看不到的代码就说看不到，不许猜行号。"
        )
    sys_p = (
        "你是「%s」。请独立、严谨地回应下面的议题："
        "（1）先列你的判断；（2）每条判断给出你依据的事实或检查点；（3）不确定的地方直接说不知道，"
        "（4）用中文，300 字以内；（5）评论文件时引用原文片段或行号证明你读过，看不到就说看不到。%s"
    ) % (perspective, extra)
    ctx = ""
    for rel in d.get("context_files", [])[:3]:
        fp = os.path.join(ROOT, rel)
        if os.path.isfile(fp):
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as f:
                    ctx += "\n\n【参考文件 %s】\n%s" % (rel, f.read()[:context_chars])
            except Exception as e:
                import logging
                logging.getLogger(__name__).warning(
                    "[collective_review] 读取参考文件 %s 失败: %s", rel, e)
    usr_p = "议题：%s\n请从「%s」角度回答。%s" % (d["topic"], perspective, ctx)
    return sys_p, usr_p


def _default_ask(cfg, sys_p, usr_p, timeout, max_tokens):
    from core.ai.free_model_pool import call_ai_failover
    text, err, _used = call_ai_failover(
        [cfg], sys_p, usr_p, timeout=timeout, max_tokens=max_tokens,
        temperature=0.3, allow_paid_fallback=False)
    return text, err


def _quality_map():
    """从免费模型池配置读各模型 quality 分（读不到返回空表，不阻断）。"""
    try:
        from core.ai.free_model_pool import load_pool_config, _CONFIG_PATH
        cfg = load_pool_config(_CONFIG_PATH)
        out = {}
        for _prov, pdata in (cfg.get("providers") or {}).items():
            for m in (pdata.get("models") or []):
                if m.get("id") is not None:
                    out[str(m.get("id"))] = int(m.get("quality", 0) or 0)
        return out
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning("[collective_review] 读模型质量表失败: %s", e)
        return {}


def _order_candidates(cfg_list, quality=None):
    """模型候选排序：按 quality 从高到低，并让厂商先各出一个（JS-20261215-19 调整）。

    原来按配置的 priority 顺序取前 3 → 全是硅基 8B/9B 小模型，配置里质量 88 的
    qwen3.8-max 从没被用过（CR-02 里 9 条意见 7 条与代码事实相反，与此有关）。
    """
    quality = quality if quality is not None else _quality_map()
    seen, items = set(), []
    for c in cfg_list:
        mid = c.get("_model_id")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        items.append((quality.get(str(mid), 50), c))
    items.sort(key=lambda x: -x[0])
    ordered, picked_prov = [], set()
    for q, c in items:
        prov = c.get("_provider") or ""
        if prov not in picked_prov:
            picked_prov.add(prov)
            ordered.append((q, c))
    for q, c in items:
        if (q, c) not in ordered:
            ordered.append((q, c))
    return [c for _q, c in ordered]


def ask(rid, max_models=3, ask_fn=None, timeout=60, max_tokens=600, cfg_list=None,
        context_chars=6000):
    """真的去问不同模型：每个模型一个独立视角，原始回答逐字入账。

    JS-20261215-19 调整（来自 CR-20261215-03 集思广益、逐条核实后采纳）：
    - 候选按 quality 从高到低 + 厂商分散（不再按配置顺序只取小模型）；
    - 某个模型报错/答得太短 → 自动从候选池补位，凑够 max_models 个有效回答为止；
    - 上下文每文件 3500→6000 字（原来截断太狠，模型看不到就臆测行号）。
    """
    d = load(rid)
    if cfg_list is None:
        from core.ai.free_model_pool import get_free_provider_cfgs
        cfg_list = get_free_provider_cfgs()
    # 去重：同一 model_id 只取一条（同一模型问两次 = 自己跟自己开会，不算集思广益）
    ordered = _order_candidates(cfg_list)
    if len(ordered) < MIN_VIEWS:
        raise RuntimeError(
            "可用免费模型不足 %d 个（实际 %d 个）——集思广益至少要 %d 个不同模型的观点，"
            "不得同一个模型充数；请等免费模型池恢复后再审议"
            % (MIN_VIEWS, len(ordered), MIN_VIEWS))

    fn = ask_fn or _default_ask
    plist = PERSPECTIVES.get(d.get("kind") or "general", PERSPECTIVES["general"])
    got = 0
    for cfg in ordered:
        if got >= max_models:
            break
        persp = plist[got % len(plist)]
        sys_p, usr_p = _build_prompts(d, persp, context_chars=context_chars)
        view = {
            "perspective": persp,
            "model": cfg.get("_model_id"),
            "provider": cfg.get("_provider"),
            "at": _now(),
            "opinion": "",
            "error": None,
            "chars": 0,
        }
        try:
            text, err = fn(cfg, sys_p, usr_p, timeout, max_tokens)
        except Exception as e:
            text, err = None, "EXC:%s" % e
        view["opinion"] = (text or "").strip()
        view["error"] = err
        view["chars"] = len(view["opinion"])
        d["views"].append(view)
        if view["opinion"] and not view["error"] and len(view["opinion"]) >= MIN_OPINION_CHARS:
            got += 1

    d["asked_at"] = _now()
    save(d)
    return d


def _split_evidence(ref):
    """拆分 `文件:行号#片段` → (rel, ln, snippet|None)。兼容旧的 `文件:行号`。"""
    ref = (ref or "").strip()
    snippet = None
    if "#" in ref:
        ref, snippet = ref.split("#", 1)
    m = re.match(r"^(.+):(\d+)\s*$", ref)
    if not m:
        return None
    return m.group(1).replace("\\", "/"), int(m.group(2)), snippet


def _normalize_evidence_ref(ref):
    """JS-20261215-23：记录证据时自动附上该行关键片段 → `文件:行号#片段`，防日后行号漂移失效。"""
    if "#" in (ref or ""):
        return (ref or "").strip()
    parts = _split_evidence(ref)
    if not parts:
        return (ref or "").strip()
    rel, ln, _ = parts
    fp = os.path.join(ROOT, rel)
    try:
        with open(fp, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        if 1 <= ln <= len(lines):
            # 片段里不能含分号（它是多条证据的分隔符），取第一个分号前的部分
            snip = re.split(r"[;；]", lines[ln - 1].strip())[0].strip()[:80]
            if snip:
                return "%s:%d#%s" % (rel, ln, snip)
    except OSError as e:
        import logging
        logging.getLogger(__name__).debug("[collective_review] 读取证据行失败 %s: %s", rel, e)
    return (ref or "").strip()


def check_evidence_ref(ref):
    """校验一条证据：`文件:行号#关键片段`（新）或 `文件:行号`（旧）。

    新格式下若行号漂移（代码增删行），只要文件里还能找到该片段就仍有效（自动重定位）；
    片段彻底消失才算失效。旧格式（无片段）保持原行为：文件在、行号不越界、该行非空。
    返回 (ok, msg)。
    """
    parts = _split_evidence(ref)
    if not parts:
        return False, "证据须为 `文件:行号#关键片段`（或旧的 `文件:行号`）形态，当前=%r" % (ref,)
    rel, ln, snippet = parts
    fp = os.path.join(ROOT, rel)
    if not os.path.isfile(fp):
        return False, "证据文件不存在: %s" % rel
    try:
        with open(fp, "r", encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
    except Exception as e:
        return False, "证据文件读取失败: %s (%s)" % (rel, e)
    if snippet is not None and snippet.strip():
        snip = snippet.strip()
        if 1 <= ln <= len(lines) and snip in lines[ln - 1]:
            return True, "ok"
        for i, line in enumerate(lines, 1):
            if snip in line:
                return True, "ok（行号已漂移，按片段定位到第 %d 行）" % i
        return False, "证据片段已不存在: %s（原 %s:%d#%s）——代码改了，请更新证据" % (
            snip[:40], rel, ln, snip[:40])
    if ln < 1 or ln > len(lines):
        return False, "证据行号越界: %s（共 %d 行）" % (rel, len(lines))
    if not lines[ln - 1].strip():
        return False, "证据行是空行: %s:%d（空行证明不了任何事）" % (rel, ln)
    return True, "ok"


# ── JS-20261215-25（schema=4）：筛选甄别（防掺假/注水/复读/编造引用） ──────────

_PATH_EXT_RE = re.compile(
    r"[\w\-./\\]+\.(?:py|md|json|html|js|ps1|bat|txt|ya?ml|toml|sql|css)(?::(\d+))?",
    re.IGNORECASE)
_PROPOSAL_CUES = ("新增", "新建", "创建", "添加", "建议", "推荐", "可以加", "需新",
                  "新目录", "新文件", "加一个", "做一", "补一", "另建")
_REPO_INDEX = None


def _repo_file_index():
    """仓库文件名 → 绝对路径（惰性一次构建；用于识别模型只写文件名的情况）。"""
    global _REPO_INDEX
    if _REPO_INDEX is None:
        idx = {}
        for dp, dn, fn in os.walk(ROOT):
            dn[:] = [d for d in dn if d not in (
                ".git", "__pycache__", ".pytest_cache", "node_modules", ".mypy_cache")]
            for f in fn:
                idx.setdefault(f, os.path.join(dp, f))
        _REPO_INDEX = idx
    return _REPO_INDEX


def _resolve_ref_file(rel):
    fp = os.path.join(ROOT, rel)
    if os.path.isfile(fp):
        return fp
    if "/" not in rel and rel in _repo_file_index():
        return _repo_file_index()[rel]
    return None


def _normalize_opinion(text):
    return re.sub(
        r"[\s\u3000\"'“”‘’`.,，。；;：:!！?？、（）()\[\]【】{}<>《》—\-_/\\|]+",
        "", (text or "").lower())


def _bigrams(s):
    if len(s) >= 2:
        return {s[i:i + 2] for i in range(len(s) - 1)}
    return {s} if s else set()


def opinion_similarity(a, b):
    """两条意见的相似度（字符二元组 Jaccard；包含关系直接判 1.0）。"""
    na, nb = _normalize_opinion(a), _normalize_opinion(b)
    if not na or not nb:
        return 0.0
    if len(na) >= 40 and (na in nb or nb in na):
        return 1.0
    ba, bb = _bigrams(na), _bigrams(nb)
    if not ba or not bb:
        return 0.0
    return len(ba & bb) / float(len(ba | bb))


def _extract_repo_refs(text):
    """找出意见里引用的仓库文件（含可选行号），返回 (refs, missing, bad_lines)。"""
    text = text or ""
    refs, missing, bad_lines = [], [], []
    for m in _PATH_EXT_RE.finditer(text):
        raw = m.group(0)
        path = raw.split(":", 1)[0] if re.search(r":\d+$", raw) else raw
        ctx_before = text[max(0, m.start() - 12):m.start()]
        if any(cue in ctx_before for cue in _PROPOSAL_CUES):
            # "建议新增 xxx.md" 属于提议新建路径，不是编造引用
            continue
        ln = int(m.group(1)) if m.group(1) else None
        if ln is None:
            m2 = re.match(r"^[`\s]*(?:第\s*)?(\d+)\s*行", text[m.end():m.end() + 10])
            if m2:
                ln = int(m2.group(1))
        rel = path.replace("\\", "/").lstrip("./")
        fp = _resolve_ref_file(rel)
        if not fp:
            missing.append(rel)
            continue
        refs.append("%s%s" % (rel, ":%d" % ln if ln else ""))
        if ln is not None:
            try:
                with open(fp, "r", encoding="utf-8", errors="replace") as f:
                    lines = f.read().splitlines()
                if ln < 1 or ln > len(lines) or not lines[ln - 1].strip():
                    bad_lines.append("%s:%d（越界或空行）" % (rel, ln))
            except OSError as e:
                bad_lines.append("%s（读取失败:%s）" % (rel, e))
    return refs, missing, bad_lines


def analyze_opinion(d, idx, passed_idxs=None):
    """自动甄别一条意见：算指标 + 自动疑点 + 建议（通过/剔除）。

    passed_idxs：已判「通过」的其它意见下标；用于查雷同复读（只和通过的比，
    避免"原始意见"与"复读意见"互相拖累，复读那条无法通过即可）。
    """
    views = d.get("views") or []
    v = views[idx]
    op = (v.get("opinion") or "").strip()
    refs, missing, bad_lines = _extract_repo_refs(op)
    has_digit = bool(re.search(r"\d", op))
    has_ascii = bool(re.search(r"[A-Za-z_]{2,}", op))
    has_anchor = bool(refs) or has_digit or has_ascii
    max_sim, sim_with = 0.0, None
    for j, other in enumerate(views):
        if j == idx:
            continue
        oop = (other.get("opinion") or "").strip()
        if not oop or other.get("error"):
            continue
        s = opinion_similarity(op, oop)
        if s > max_sim:
            max_sim, sim_with = s, j
    flags = []
    if len(op) < MIN_OPINION_CHARS:
        flags.append("字数不足（%d<%d）" % (len(op), MIN_OPINION_CHARS))
    if missing:
        flags.append("引用不存在的文件：%s" % "、".join(missing[:3]))
    if bad_lines:
        flags.append("引用的行号无效：%s" % "、".join(bad_lines[:3]))
    if not has_anchor:
        flags.append("空话套话/无具体依据（无数字、无代码标识、无文件引用）")
    if passed_idxs:
        for j in passed_idxs:
            if j == idx or j < 0 or j >= len(views):
                continue
            oop = (views[j].get("opinion") or "").strip()
            if not oop:
                continue
            s = opinion_similarity(op, oop)
            if s >= DUP_THRESHOLD:
                flags.append("与第 %d 条雷同复读（相似度 %.2f≥%.2f）" % (j, s, DUP_THRESHOLD))
    tb = _bigrams(_normalize_opinion(d.get("topic") or ""))
    ob = _bigrams(_normalize_opinion(op))
    topic_overlap = (len(tb & ob) / float(len(tb))) if tb and ob else 0.0
    return {
        "chars": len(op),
        "refs": refs,
        "missing_refs": missing,
        "bad_lines": bad_lines,
        "max_sim": round(max_sim, 3),
        "sim_with": sim_with,
        "topic_overlap": round(topic_overlap, 3),
        "has_anchor": has_anchor,
        "flags": flags,
        "suggested": "剔除" if flags else "通过",
    }


def add_screen(rid, idx, result, reason=""):
    """JS-20261215-25（schema=4）：登记一条意见的筛选甄别（通过/剔除 + 具体理由）。

    防"筛选变形式"：
    - 每条有回答的意见都必须被甄别；只有判「通过」的才计入有效视角；
    - 自动疑点（太短/编造引用/空话/雷同）还在时不许判「通过」；
    - 判「通过」时自动复核，和已通过意见雷同的会被拦（复读不算独立视角）。
    """
    d = load(rid)
    views = d.get("views") or []
    if idx < 0 or idx >= len(views):
        raise ValueError("idx 越界: 当前只有 %d 条意见" % len(views))
    if result not in SCREEN_RESULTS:
        raise ValueError("甄别结果只能是 %s" % list(SCREEN_RESULTS))
    v = views[idx]
    if not (v.get("opinion") or "").strip() or v.get("error"):
        raise ValueError("第 %d 条没有有效回答（空/报错），不计入集思广益，无需甄别" % idx)
    reason = (reason or "").strip()
    if len(reason) < MIN_SCREEN_REASON:
        raise ValueError("甄别必须写明具体理由（≥%d字），不许只点个结果" % MIN_SCREEN_REASON)
    screening = d.get("screening") or {}
    passed_idxs = []
    if result == "通过":
        for k, rec in screening.items():
            if isinstance(rec, dict) and rec.get("result") == "通过" and str(k) != str(idx):
                try:
                    passed_idxs.append(int(k))
                except ValueError:
                    continue
    metrics = analyze_opinion(d, idx, passed_idxs=passed_idxs if result == "通过" else None)
    if result == "通过" and metrics["flags"]:
        raise ValueError("第 %d 条不得判「通过」：%s；应判「剔除」或重新问模型"
                         % (idx, "；".join(metrics["flags"])))
    checks = {
        "相关性": "有议题词" if metrics["topic_overlap"] > 0 else "未见议题词",
        "具体性": "有依据" if metrics["has_anchor"] else "空话套话",
        "引用真实性": "ok" if not (metrics["missing_refs"] or metrics["bad_lines"])
                      else "疑点（%s）" % "、".join((metrics["missing_refs"] + metrics["bad_lines"])[:2]),
        "独立性": "ok" if metrics["max_sim"] < DUP_THRESHOLD
                  else "与第 %s 条相似 %.2f" % (metrics["sim_with"], metrics["max_sim"]),
    }
    d.setdefault("screening", {})[str(idx)] = {
        "result": result,
        "reason": reason,
        "metrics": metrics,
        "checks": checks,
        "at": _now(),
    }
    d["schema"] = max(int(d.get("schema") or 1), 4)
    save(d)
    return d


def add_verdict(rid, idx, verdict, evidence="", verify="", result="", note=""):
    """逐条核实：采纳/部分采纳/证伪必须有可核验的真实证据。"""
    d = load(rid)
    if idx < 0 or idx >= len(d["views"]):
        raise ValueError("idx 越界: 当前只有 %d 条意见" % len(d["views"]))
    if verdict not in VALID_VERDICTS and verdict != PENDING_VERDICT:
        raise ValueError("verdict 只能是 %s 或 %s" % (list(VALID_VERDICTS), PENDING_VERDICT))
    rec = {
        "idx": idx,
        "verdict": verdict,
        "evidence": (evidence or "").strip(),
        "verify": (verify or "").strip(),
        "result": (result or "").strip(),
        "note": (note or "").strip(),
        "at": _now(),
    }
    if verdict in VALID_VERDICTS:
        if not rec["verify"] or not rec["result"]:
            raise ValueError("「%s」必须写明 验证方法(verify) 与 输出摘要(result)，空口白牙不算核实" % verdict)
        refs = [x.strip() for x in re.split(r"[;；]", rec["evidence"]) if x.strip()]
        if not refs:
            raise ValueError("「%s」必须给至少一条 `文件:行号` 证据" % verdict)
        for ref in refs:
            ok, msg = check_evidence_ref(ref)
            if not ok:
                raise ValueError(msg)
        # JS-20261215-23：自动附上关键片段（文件:行号#片段），以后代码行号漂移也能按片段定位
        rec["evidence"] = "; ".join(_normalize_evidence_ref(r) for r in refs)
    d["verdicts"] = [v for v in d["verdicts"] if v.get("idx") != idx]
    d["verdicts"].append(rec)
    d["verdicts"].sort(key=lambda v: v.get("idx", 0))
    save(d)
    return d


def add_boundary(rid, item, status, note=""):
    """JS-20261215-23（schema=2）：填一条边界清单（6 项必填；每项写说明）。"""
    d = load(rid)
    if item not in BOUNDARY_ITEMS:
        raise ValueError("边界项只能是 %s" % (list(BOUNDARY_ITEMS),))
    if status not in VALID_BOUNDARY_STATUS:
        raise ValueError("边界状态只能是 %s" % (list(VALID_BOUNDARY_STATUS),))
    note = (note or "").strip()
    if len(note) < 2:
        raise ValueError("边界项「%s」必须写核实说明（≥2字）" % item)
    d.setdefault("boundary", {})[item] = {
        "status": status, "note": note, "at": _now(),
    }
    save(d)
    return d


def add_closure(rid, item, status, note=""):
    """JS-20261215-23（schema=3）：填一条闭环清单（问题实证/双向验证/接入点/防漂移/遗留归零/事后观察）。"""
    d = load(rid)
    if item not in CLOSURE_ITEMS:
        raise ValueError("闭环项只能是 %s" % (list(CLOSURE_ITEMS),))
    if status not in VALID_CLOSURE_STATUS:
        raise ValueError("闭环状态只能是 %s" % (list(VALID_CLOSURE_STATUS),))
    note = (note or "").strip()
    if len(note) < 2:
        raise ValueError("闭环项「%s」必须写证据说明（≥2字）" % item)
    d.setdefault("closure", {})[item] = {
        "status": status, "note": note, "at": _now(),
    }
    save(d)
    return d


def check_review(d):
    """闸门校验：返回 (ok, problems)。d 可以是 record dict 或 CR-id。"""
    if isinstance(d, str):
        try:
            d = load(d)
        except Exception as e:
            return False, ["读取审议记录失败: %s" % e]
    problems = []
    views = d.get("views") or []
    schema = int(d.get("schema") or 1)

    def _is_candidate(v):
        return bool((v.get("opinion") or "").strip()) and not v.get("error")

    if schema >= 4:
        # JS-20261215-25：每条有回答的意见必须先甄别；只有判「通过」且自动复核无
        # 疑点的才算有效视角（剔除的不计票，避免复读/编造/空话凑数）。
        screening = d.get("screening") or {}
        passed = []
        for i, v in enumerate(views):
            if not _is_candidate(v):
                continue
            rec = screening.get(str(i))
            if not isinstance(rec, dict):
                problems.append("第 %d 条意见未做筛选甄别（schema4 必填：通过/剔除+理由）" % i)
                continue
            res = rec.get("result")
            if res not in SCREEN_RESULTS:
                problems.append("第 %d 条甄别结果非法: %r" % (i, res))
                continue
            if len(str(rec.get("reason") or "").strip()) < MIN_SCREEN_REASON:
                problems.append("第 %d 条甄别缺具体理由（≥%d字）" % (i, MIN_SCREEN_REASON))
            if res == "通过":
                passed.append(i)
        for i in passed:
            m = analyze_opinion(d, i)
            if m["flags"]:
                problems.append("第 %d 条甄别为通过，但自动复核发现疑点：%s"
                                % (i, "；".join(m["flags"])))
        for a in range(len(passed)):
            for b in range(a + 1, len(passed)):
                i, j = passed[a], passed[b]
                s = opinion_similarity(views[i].get("opinion"), views[j].get("opinion"))
                if s >= DUP_THRESHOLD:
                    problems.append("第 %d 与第 %d 条意见雷同复读（相似度 %.2f≥%.2f），不算独立视角"
                                    % (i, j, s, DUP_THRESHOLD))
        effective = {i for i in passed
                     if len((views[i].get("opinion") or "").strip()) >= MIN_OPINION_CHARS}
        good_idxs = effective
        good = [views[i] for i in sorted(effective)]
    else:
        good = [v for v in views
                if (v.get("opinion") or "").strip() and not v.get("error")
                and len((v.get("opinion") or "").strip()) >= MIN_OPINION_CHARS]
        good_idxs = {i for i, v in enumerate(views)
                     if (v.get("opinion") or "").strip() and not v.get("error")
                     and len((v.get("opinion") or "").strip()) >= MIN_OPINION_CHARS}
    models = {v.get("model") for v in good if v.get("model")}
    if len(good) < MIN_VIEWS:
        problems.append("有效视角不足：需要至少 %d 个不同模型的非空意见（实际有效 %d 条、共登记 %d 条）"
                        % (MIN_VIEWS, len(good), len(views)))
    if len(models) < MIN_VIEWS:
        problems.append("不同模型不足：需要至少 %d 个不同模型（实际 %s）"
                        % (MIN_VIEWS, sorted(models) or "无"))
    verdict_by_idx = {v.get("idx"): v for v in (d.get("verdicts") or [])}
    if good_idxs and not verdict_by_idx:
        problems.append("没有任何核实结论（有效意见 %d 条，verdicts 为空）" % len(good_idxs))
    for i in sorted(good_idxs):
        r = verdict_by_idx.get(i)
        if not r:
            problems.append("第 %d 条意见没有核实结论" % i)
            continue
        vd = r.get("verdict")
        if vd == PENDING_VERDICT:
            problems.append("第 %d 条仍是「需验证」，闭环前必须核实成 采纳/部分采纳/证伪" % i)
        elif vd not in VALID_VERDICTS:
            problems.append("第 %d 条 verdict 非法: %r" % (i, vd))
        else:
            if not r.get("verify") or not r.get("result"):
                problems.append("第 %d 条「%s」缺验证方法或输出摘要" % (i, vd))
            refs = [x.strip() for x in re.split(r"[;；]", r.get("evidence") or "") if x.strip()]
            if not refs:
                problems.append("第 %d 条「%s」缺 文件:行号 证据" % (i, vd))
            for ref in refs:
                ok, msg = check_evidence_ref(ref)
                if not ok:
                    problems.append("第 %d 条证据无效: %s" % (i, msg))
    # JS-20261215-23（schema=2）：边界清单 6 项必填
    if int(d.get("schema") or 1) >= 2:
        b = d.get("boundary") or {}
        for _item in BOUNDARY_ITEMS:
            _rec = b.get(_item)
            if not isinstance(_rec, dict):
                problems.append("边界清单缺项：%s（schema2 必填）" % _item)
                continue
            if _rec.get("status") not in VALID_BOUNDARY_STATUS:
                problems.append("边界清单项「%s」状态非法: %r" % (_item, _rec.get("status")))
            elif len(str(_rec.get("note") or "").strip()) < 2:
                problems.append("边界清单项「%s」缺核实说明" % _item)
    # JS-20261215-23（schema=3）：完美闭环清单 6 项必填
    if int(d.get("schema") or 1) >= 3:
        c = d.get("closure") or {}
        for _item in CLOSURE_ITEMS:
            _rec = c.get(_item)
            if not isinstance(_rec, dict):
                problems.append("闭环清单缺项：%s（schema3 必填）" % _item)
                continue
            if _rec.get("status") not in VALID_CLOSURE_STATUS:
                problems.append("闭环清单项「%s」状态非法: %r" % (_item, _rec.get("status")))
            elif len(str(_rec.get("note") or "").strip()) < 2:
                problems.append("闭环清单项「%s」缺证据说明" % _item)
    if d.get("status") != "closed":
        problems.append("审议未闭环（status=%r）" % d.get("status"))
    if not JS_ID_RE.match(str(d.get("js") or "")):
        problems.append("未关联合法 JS 编号（js=%r）" % d.get("js"))
    return (not problems), problems


def close(rid, js):
    d = load(rid)
    if not JS_ID_RE.match(js or ""):
        raise ValueError("JS 编号格式应为 JS-YYYYMMDD-NN: %r" % (js,))
    d["js"] = js
    d["status"] = "closed"
    d["closed_at"] = _now()
    ok, problems = check_review(d)
    if not ok:
        # 回滚闭环标记，避免留下"看起来闭环其实不合规"的脏记录
        d["status"] = "open"
        save(d)
        raise ValueError("闭环失败，仍不合规：\n  - " + "\n  - ".join(problems))
    save(d)
    return d


def list_reviews():
    out = []
    for f in sorted(os.listdir(store_dir())):
        if not f.endswith(".json"):
            continue
        try:
            with open(os.path.join(store_dir(), f), "r", encoding="utf-8") as fh:
                d = json.load(fh)
            out.append("%s  %s  views=%d  js=%s  %s" % (
                d.get("id"), d.get("status"), len(d.get("views") or []),
                d.get("js") or "-", (d.get("topic") or "")[:50]))
        except Exception as e:
            out.append("%s  (读取失败: %s)" % (f, e))
    return out


def model_scoreboard():
    """统计各模型历史意见的核实结果（采纳/部分采纳/证伪）——用数据选模型。

    JS-20261215-19：防"只找同意自己的模型"——看各模型被核实为真/误报的比例。
    """
    score = {}
    try:
        names = [f for f in os.listdir(store_dir()) if f.endswith(".json")]
    except OSError:
        names = []
    for f in names:
        try:
            with open(os.path.join(store_dir(), f), "r", encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            continue
        vmap = {v.get("idx"): v.get("verdict") for v in (d.get("verdicts") or [])}
        for i, v in enumerate(d.get("views") or []):
            if not (v.get("opinion") or "").strip() or v.get("error"):
                continue
            m = v.get("model") or "?"
            rec = score.setdefault(m, {"opinions": 0, "采纳": 0, "部分采纳": 0, "证伪": 0})
            rec["opinions"] += 1
            vd = vmap.get(i)
            if vd in ("采纳", "部分采纳", "证伪"):
                rec[vd] += 1
    return score


def closed_reviews_by_js():
    """{JS编号: [CR编号, ...]}：只收**经 check_review 校验合规**的已闭环记录。

    JS-20261215-21 采纳 CR-20261215-04 意见①：原来只看 status=="closed"，
    手写一份 {"status":"closed","js":"JS-..."} 的假 JSON 就能骗过覆盖率检查；
    现在必须真合规（≥2 个不同模型有效意见 + 每条有核实结论 + 真实证据行号）。
    """
    out = {}
    try:
        names = [f for f in os.listdir(store_dir()) if f.endswith(".json")]
    except OSError:
        names = []
    for f in names:
        try:
            with open(os.path.join(store_dir(), f), "r", encoding="utf-8") as fh:
                d = json.load(fh)
        except Exception:
            continue
        if d.get("status") == "closed" and d.get("js"):
            ok, _problems = check_review(d)
            if not ok:
                continue
            out.setdefault(str(d["js"]), []).append(str(d.get("id")))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="集思广益台账（多视角真实记录 + 逐条核实）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_start = sub.add_parser("start", help="开一个审议")
    p_start.add_argument("topic")
    p_start.add_argument("--context-file", action="append", default=[])
    p_start.add_argument("--kind", default="general", choices=["general", "code"],
                         help="general=一般议题；code=代码质量评审（JS-20261215-18）")

    p_ask = sub.add_parser("ask", help="调多个免费模型分别作答并存证")
    p_ask.add_argument("rid")
    p_ask.add_argument("--max-models", type=int, default=3)
    p_ask.add_argument("--timeout", type=int, default=60)
    p_ask.add_argument("--max-tokens", type=int, default=600)

    p_sc = sub.add_parser("screen", help="筛选甄别某条意见（schema4 必填：通过/剔除+理由）")
    p_sc.add_argument("rid")
    p_sc.add_argument("--idx", type=int, required=True)
    p_sc.add_argument("--result", required=True, choices=list(SCREEN_RESULTS))
    p_sc.add_argument("--reason", default="")

    p_v = sub.add_parser("verdict", help="逐条核实某条意见")
    p_v.add_argument("rid")
    p_v.add_argument("--idx", type=int, required=True)
    p_v.add_argument("--verdict", required=True, choices=list(VALID_VERDICTS) + [PENDING_VERDICT])
    p_v.add_argument("--evidence", default="")
    p_v.add_argument("--verify", default="")
    p_v.add_argument("--result", default="")
    p_v.add_argument("--note", default="")

    p_c = sub.add_parser("check", help="校验某条审议是否合规（闸门入口）")
    p_c.add_argument("rid")

    p_b = sub.add_parser("boundary", help="填边界清单（schema2 必填 6 项）")
    p_b.add_argument("rid")
    p_b.add_argument("--item", required=True, choices=list(BOUNDARY_ITEMS))
    p_b.add_argument("--status", required=True, choices=list(VALID_BOUNDARY_STATUS))
    p_b.add_argument("--note", default="")

    p_cl2 = sub.add_parser("closure", help="填完美闭环清单（schema3 必填 6 项）")
    p_cl2.add_argument("rid")
    p_cl2.add_argument("--item", required=True, choices=list(CLOSURE_ITEMS))
    p_cl2.add_argument("--status", required=True, choices=list(VALID_CLOSURE_STATUS))
    p_cl2.add_argument("--note", default="")

    p_cl = sub.add_parser("close", help="闭环并关联 JS 编号")
    p_cl.add_argument("rid")
    p_cl.add_argument("--js", required=True)

    sub.add_parser("list", help="列出所有审议")
    sub.add_parser("stats", help="各模型历史意见的核实结果（采纳/部分采纳/证伪）")

    args = ap.parse_args(argv)

    try:
        if args.cmd == "start":
            d = start(args.topic, args.context_file, kind=args.kind)
            print("已开审议 %s（kind=%s）：%s" % (d["id"], d.get("kind"), d["topic"]))
            print("下一步：python tools/collective_review.py ask %s" % d["id"])
        elif args.cmd == "ask":
            d = ask(args.rid, max_models=args.max_models, timeout=args.timeout,
                    max_tokens=args.max_tokens)
            for i, v in enumerate(d["views"]):
                print("[%d] %s | %s | %d字 | err=%s" % (
                    i, v.get("model"), v.get("perspective"), v.get("chars"), v.get("error")))
            for i, v in enumerate(d["views"]):
                if (v.get("opinion") or "").strip() and not v.get("error"):
                    m = analyze_opinion(d, i)
                    tail = ("；" + "；".join(m["flags"])) if m.get("flags") else ""
                    print("  自动甄别[%d]：建议%s%s" % (i, m["suggested"], tail))
        elif args.cmd == "screen":
            d = add_screen(args.rid, args.idx, args.result, args.reason)
            rec = d["screening"][str(args.idx)]
            print("已甄别第 %d 条 = %s（%s）；指标：%s" % (
                args.idx, rec["result"], rec["reason"], rec["checks"]))
        elif args.cmd == "verdict":
            d = add_verdict(args.rid, args.idx, args.verdict,
                            args.evidence, args.verify, args.result, args.note)
            print("已登记核实：idx=%d verdict=%s（累计 %d 条）" % (
                args.idx, args.verdict, len(d["verdicts"])))
        elif args.cmd == "check":
            ok, problems = check_review(args.rid)
            if ok:
                print("[集思广益] 通过：%s 合规" % args.rid)
            else:
                print("[集思广益] FAIL %s 不合规：" % args.rid)
                for pr in problems:
                    print("  - %s" % pr)
            return 0 if ok else 1
        elif args.cmd == "boundary":
            d = add_boundary(args.rid, args.item, args.status, args.note)
            print("已登记边界项：%s = %s（累计 %d/%d）" % (
                args.item, args.status, len(d.get("boundary") or {}), len(BOUNDARY_ITEMS)))
        elif args.cmd == "closure":
            d = add_closure(args.rid, args.item, args.status, args.note)
            print("已登记闭环项：%s = %s（累计 %d/%d）" % (
                args.item, args.status, len(d.get("closure") or {}), len(CLOSURE_ITEMS)))
        elif args.cmd == "close":
            d = close(args.rid, args.js)
            print("已闭环 %s -> %s" % (d["id"], d["js"]))
        elif args.cmd == "list":
            for line in list_reviews() or ["(暂无审议记录)"]:
                print(line)
        elif args.cmd == "stats":
            sc = model_scoreboard()
            if not sc:
                print("(暂无已核实的模型意见)")
            for m, r in sorted(sc.items(), key=lambda kv: -kv[1]["opinions"]):
                print("  %-40s 意见%2d  采纳%2d  部分采纳%2d  证伪%2d" % (
                    m, r["opinions"], r["采纳"], r["部分采纳"], r["证伪"]))
    except Exception as e:
        print("[集思广益] FAIL: %s" % e)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
