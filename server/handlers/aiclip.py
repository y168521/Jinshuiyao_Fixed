# -*- coding: utf-8 -*-
"""AI剪辑工具 · 网页上传后端（JS-20261120）

把本机视频通过网页上传到 AI剪辑工具的本机素材库，全程不进坚果云同步树。

【为什么用分片】
  全局 MAX_BODY=1MB 挡大文件。前端把视频切成 512KB 的小片逐片 POST，
  每片 body 都远小于 1MB；后端逐片落盘到本机临时目录，最后一片合并，
  再交给 AI剪辑工具的 media_import 做安全闸门 + 去重 + 清单登记。

【安全】
  - 仅本机 + 同源（复用 handler 的 _is_local / _is_same_origin）
  - 文件类型白名单（media_import.SUPPORTED_EXT）
  - 目标路径同步盘守卫（media_import / paths 内已有）
  - 文件名消毒（只取 basename，防路径穿越）
  - 分片大小硬上限，防单次超大 body

路由（由 router.py 注册）：
  GET  /aiclip              — 上传页
  GET  /api/aiclip/list     — 已导入素材列表
  POST /api/aiclip/upload   — 分片上传（一片一个请求）
  POST /api/aiclip/delete   — 删除素材
  POST /api/aiclip/upload-abort — 放弃上传，清理临时分片
"""
import os
import sys
import json
import time
import uuid
import threading
import hashlib
import urllib.parse

# ROOT_DIR = 模型/；AI剪辑工具在 模型/AI剪辑工具/
from ..config import ROOT_DIR, HTML_DIR

_AICLIP_ROOT = os.path.join(ROOT_DIR, "AI剪辑工具")
_UPLOAD_PAGE = os.path.join(HTML_DIR, "aiclip.html")
_CHUNK_MAX = 800_000  # 单片 body 上限（< MAX_BODY 1MB，留足 multipart/字段余量）

# 让 ai 剪辑工具的 core 可被 import（懒加载，避免影响主服务启动）
if _AICLIP_ROOT not in sys.path:
    sys.path.insert(0, _AICLIP_ROOT)


def _guard(handler):
    """本机 + 同源双校验，返回 True 表示放行。"""
    if not handler._is_local():
        handler._send_json({"ok": False, "error": "安全限制：上传仅允许本机操作。"}, 403)
        return False
    origin = handler.headers.get("Origin")
    if origin and not handler._is_same_origin(origin):
        handler._send_json({"ok": False, "error": "安全限制：仅接受同源请求。"}, 403)
        return False
    return True


def _load_media():
    """加载 AI剪辑工具的 media_import / paths（懒加载，失败返回 None）。

    【为什么用 importlib 按文件路径加载】
    服务进程里 `core` 这个名字已被金水谣自己的 core 包占用（启动时就 import 了）。
    直接 `from core import media_import` 会拿到缓存的金水谣 core —— 那里没有 media_import。
    所以按绝对路径加载 AI剪辑工具的 core/paths.py 与 media_import.py，
    绕开模块名缓存冲突；中间用假包名避免污染全局 sys.modules。
    """
    try:
        import importlib.util
        core_dir = os.path.join(_AICLIP_ROOT, "core")
        paths_file = os.path.join(core_dir, "paths.py")
        media_file = os.path.join(core_dir, "media_import.py")

        def _load(name, path):
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        paths = _load("_aiclip_paths", paths_file)
        # media_import 内部 `from core import paths`，需临时把假 core 注入 sys.modules
        import types
        fake_core = types.ModuleType("core")
        fake_core.__path__ = [core_dir]
        fake_core.paths = paths
        saved = sys.modules.get("core")
        sys.modules["core"] = fake_core
        try:
            media_import = _load("_aiclip_media_import", media_file)
        finally:
            if saved is not None:
                sys.modules["core"] = saved
            else:
                sys.modules.pop("core", None)
        return media_import, paths
    except Exception as e:
        try:
            import logging
            logging.getLogger(__name__).warning("[aiclip] 加载 media_import 失败: %s", e)
        except Exception:
            pass
        return None, None


def handle_page(handler):
    """GET /aiclip — 返回上传页 HTML"""
    if not _guard(handler):
        return
    if os.path.isfile(_UPLOAD_PAGE):
        handler.send_response(200)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.end_headers()
        with open(_UPLOAD_PAGE, "rb") as f:
            handler.wfile.write(f.read())
    else:
        handler._send_json({"ok": False, "error": "上传页不存在: aiclip.html"}, 404)


def handle_list(handler):
    """GET /api/aiclip/list — 列出已导入素材 + 素材库路径"""
    if not _guard(handler):
        return
    media_import, paths = _load_media()
    if not media_import:
        handler._send_json({"ok": False, "error": "AI剪辑工具模块不可用", "items": []}, 500)
        return
    try:
        items = media_import.list_materials()
        handler._send_json({
            "ok": True,
            "items": items,
            "materials_dir": paths.MATERIALS_DIR,
            "in_sync": paths._is_sync_path(paths.MATERIALS_DIR),
        })
    except Exception as e:
        handler._send_json({"ok": False, "error": str(e), "items": []}, 500)


def _read_body_bytes(handler, max_bytes):
    """按 Content-Length 流式读 body 字节（上限 max_bytes），超限返回 None。"""
    try:
        cl = int(handler.headers.get("Content-Length", 0) or 0)
    except Exception:
        cl = 0
    if cl <= 0 or cl > max_bytes:
        return None
    return handler.rfile.read(cl)


def handle_upload(handler, parsed):
    """POST /api/aiclip/upload — 接收一个分片。

    query 参数：id=上传批号 & idx=片序号 & total=总片数 & name=文件名 & size=文件总大小
    body：该片的原始字节（octet-stream）
    """
    if not _guard(handler):
        return
    media_import, paths = _load_media()
    if not media_import:
        handler._send_json({"ok": False, "error": "AI剪辑工具模块不可用"}, 500)
        return

    q = urllib.parse.parse_qs(parsed.query)
    def g(key, default=""):
        return q.get(key, [default])[0]

    upload_id = g("id")
    name = os.path.basename(g("name"))  # 消毒：只取文件名
    try:
        idx = int(g("idx", "0"))
        total = int(g("total", "1"))
        size = int(g("size", "0"))
    except Exception:
        handler._send_json({"ok": False, "error": "分片参数非法"}, 400)
        return

    # 参数校验
    if not upload_id or not name or total < 1 or idx < 0 or idx >= total or total > 100000:
        handler._send_json({"ok": False, "error": "分片参数非法"}, 400)
        return
    if not media_import.media_kind(name):
        handler._send_json({"ok": False, "error": "不支持的文件类型，仅可上传视频/图片/音频"}, 400)
        return
    if not all(c.isalnum() or c in "-_" for c in upload_id):
        handler._send_json({"ok": False, "error": "上传批号非法"}, 400)
        return

    # 读这一片的字节（流式上限）
    chunk = _read_body_bytes(handler, _CHUNK_MAX)
    if chunk is None:
        handler._send_json({"ok": False, "error": "分片过大或为空"}, 413)
        return

    tmp_dir = os.path.join(paths.RUNTIME_ROOT, "_upload_tmp", upload_id)
    if paths._is_sync_path(tmp_dir):
        handler._send_json({"ok": False, "error": "安全拦截：临时目录在同步盘"}, 500)
        return
    try:
        os.makedirs(tmp_dir, exist_ok=True)
        with open(os.path.join(tmp_dir, "%06d.part" % idx), "wb") as f:
            f.write(chunk)
    except Exception as e:
        handler._send_json({"ok": False, "error": "写分片失败: %s" % e}, 500)
        return

    # 最后一片 → 合并 + 导入
    if idx == total - 1:
        return _finalize(handler, media_import, paths, tmp_dir, upload_id, name, size, total)

    handler._send_json({"ok": True, "done": False, "idx": idx})


def _finalize(handler, media_import, paths, tmp_dir, upload_id, name, size, total):
    """合并所有分片 → 复制成临时完整文件 → 走 media_import 安全闸门 → 清理。"""
    # 用原始文件名合并，保证进素材库后用户能认出（而不是 _merged.mp4）
    merged = os.path.join(tmp_dir, name)
    try:
        # 校验分片齐全
        parts = sorted(f for f in os.listdir(tmp_dir) if f.endswith(".part"))
        if len(parts) != total:
            handler._send_json({"ok": False, "error": "分片不齐，缺 %d 片" % (total - len(parts))}, 400)
            return
        with open(merged, "wb") as out:
            for pf in parts:
                with open(os.path.join(tmp_dir, pf), "rb") as inp:
                    while True:
                        buf = inp.read(1024 * 1024)
                        if not buf:
                            break
                        out.write(buf)

        actual_size = os.path.getsize(merged)
        if size and actual_size != size:
            handler._send_json({"ok": False, "error": "文件大小不符（期望%d，实得%d）" % (size, actual_size)}, 400)
            return

        # 交给 media_import：内含同步盘拒绝 + 类型白名单 + 去重 + 清单登记
        result = media_import.import_files([merged], rename=False)
        imported = result["imported"]
        rejected = result["rejected"]
        if imported:
            item = imported[0]
            # source_path 原本指向会被删除的临时目录，改成准确标注，避免清单里留死路径
            item["source_path"] = "网页上传(本机浏览器)"
            mf = media_import._load_manifest()
            for it in mf.get("items", []):
                if it.get("dest") == item["dest"]:
                    it["source_path"] = item["source_path"]
            media_import._save_manifest(mf)
            handler._send_json({
                "ok": True, "done": True,
                "name": item["source_name"],
                "kind": item["kind"],
                "size": item["size"],
                "dest": item["dest"],
                "in_sync": paths._is_sync_path(item["dest"]),
            })
        elif rejected:
            handler._send_json({"ok": False, "error": rejected[0].get("reason", "被安全闸门拒绝")}, 400)
        else:
            # 去重跳过也视为成功（素材库已有）
            handler._send_json({"ok": True, "done": True, "skipped": True,
                                "name": name, "reason": "素材库已有相同文件"})
    except Exception as e:
        handler._send_json({"ok": False, "error": "合并/导入失败: %s" % e}, 500)
    finally:
        # 清理整个临时目录（分片 + 合并文件），不残留占空间
        try:
            import shutil
            shutil.rmtree(tmp_dir, ignore_errors=True)
        except Exception:
            pass


def handle_upload_abort(handler, parsed):
    """POST /api/aiclip/upload-abort — 放弃上传，清理临时分片"""
    if not _guard(handler):
        return
    media_import, paths = _load_media()
    if not media_import:
        handler._send_json({"ok": False, "error": "AI剪辑工具模块不可用"}, 500)
        return
    q = urllib.parse.parse_qs(parsed.query)
    upload_id = q.get("id", [""])[0]
    if not upload_id or not all(c.isalnum() or c in "-_" for c in upload_id):
        handler._send_json({"ok": False, "error": "上传批号非法"}, 400)
        return
    tmp_dir = os.path.join(paths.RUNTIME_ROOT, "_upload_tmp", upload_id)
    try:
        import shutil
        shutil.rmtree(tmp_dir, ignore_errors=True)
        handler._send_json({"ok": True, "aborted": upload_id})
    except Exception as e:
        handler._send_json({"ok": False, "error": str(e)}, 500)


def handle_delete(handler, parsed):
    """POST /api/aiclip/delete — 把素材移出素材库（移入本机回收站，不真删）。

    【为什么改成"移动"而不是"删除"】
    运行环境带一层"安全删除"保护：一个进程里删除次数累积到阈值后会被锁死，
    之后任何真删文件的动作都会被掐断、连响应都发不出来
    （页面表现就是"点删除没反应"）。服务是长期常驻的，跑一阵必然踩到。
    改成 os.replace 移到本机 _trash 目录：既能立刻生效，又能在后悔时找回，
    也更符合"不擅自毁数据"的规矩。
    """
    if not _guard(handler):
        return
    media_import, paths = _load_media()
    if not media_import:
        handler._send_json({"ok": False, "error": "AI剪辑工具模块不可用"}, 500)
        return
    q = urllib.parse.parse_qs(parsed.query)
    name = os.path.basename(q.get("name", [""])[0])
    if not name:
        handler._send_json({"ok": False, "error": "文件名非法"}, 400)
        return
    try:
        m = media_import._load_manifest()
        before = len(m.get("items", []))
        m["items"] = [it for it in m.get("items", [])
                      if it.get("source_name") != name
                      and os.path.basename(it.get("dest", "")) != name]
        removed = before - len(m["items"])

        dest = os.path.join(paths.MATERIALS_DIR, name)
        if paths._is_sync_path(dest):
            handler._send_json({"ok": False, "error": "安全拦截：目标在同步盘"}, 500)
            return

        moved = False
        trash_dir = os.path.join(paths.RUNTIME_ROOT, "_trash")
        if os.path.isfile(dest):
            if paths._is_sync_path(trash_dir):
                handler._send_json({"ok": False, "error": "安全拦截：回收站落在同步盘"}, 500)
                return
            os.makedirs(trash_dir, exist_ok=True)
            stamp = time.strftime("%Y%m%d_%H%M%S")
            trash_path = os.path.join(trash_dir, "%s__%s" % (stamp, name))
            os.replace(dest, trash_path)  # 移动，不是删除
            moved = True

        # 清单里没有、文件也不在 → 明确报错，不再假装成功（之前就是这里骗了前端）
        if removed == 0 and not moved:
            handler._send_json({
                "ok": False,
                "error": "素材库里没有「%s」，可能已经被删过或名字对不上" % name,
            }, 404)
            return

        media_import._save_manifest(m)
        handler._send_json({
            "ok": True,
            "removed": removed,
            "moved_to_trash": moved,
            "trash_dir": trash_dir,
            "note": "已移入本机回收站，后悔可以到这个目录找回",
        })
    except Exception as e:
        handler._send_json({"ok": False, "error": "删除失败: %s" % str(e)[:200]}, 500)


# ============================================================================
# 第三步 · 出方案 / 出片（JS-20261120）
#
# 【为什么要后台线程】
#   出一条 14 秒视频的两个画幅大约要 20 秒。如果直接在这个请求里剪，
#   浏览器会一直转圈、甚至超时。所以这里起一个后台任务，立刻返回任务号，
#   网页拿到任务号后每隔一秒问一次进度，页面不卡。
# ============================================================================

_AICLIP_MODS = None
_AICLIP_LOCK = threading.Lock()

# 需要在 AI剪辑工具 core 里加载的模块（顺序无所谓，Python 自己处理依赖）
_CORE_MODULES = (
    "paths", "ffmpeg_path", "config_loader", "hotwords", "copywriter",
    "media_probe", "media_import", "silence_detect", "subtitle",
    "plan_generator", "editor", "quality_check", "intent", "enhance", "title_card",
    "scene_map", "narration",
)


def _load_aiclip():
    """一次性加载 AI剪辑工具的整套 core，之后用缓存。

    【为什么要临时换掉 sys.modules['core']】
    服务进程里 `core` 已被金水谣占用。把 AI剪辑工具目录伪装成 `core` 包，
    让它内部的 `from core import xxx` 都指向自己的目录；加载完立刻还原，
    并把 core.* 从缓存里摘干净，绝不污染金水谣自己的 core。
    模块对象已拿在手里，后续调用不再依赖 sys.modules。
    """
    global _AICLIP_MODS
    if _AICLIP_MODS is not None:
        return _AICLIP_MODS
    with _AICLIP_LOCK:
        if _AICLIP_MODS is not None:
            return _AICLIP_MODS
        try:
            import importlib
            import types
            core_dir = os.path.join(_AICLIP_ROOT, "core")
            before = {k: v for k, v in sys.modules.items()
                      if k == "core" or k.startswith("core.")}
            fake = types.ModuleType("core")
            fake.__path__ = [core_dir]
            fake.__file__ = os.path.join(core_dir, "__init__.py")
            sys.modules["core"] = fake
            try:
                mods = {name: importlib.import_module("core." + name)
                        for name in _CORE_MODULES}
            finally:
                for k in [k for k in list(sys.modules)
                          if k == "core" or k.startswith("core.")]:
                    sys.modules.pop(k, None)
                sys.modules.update(before)
            _AICLIP_MODS = mods
        except Exception as e:
            try:
                import logging
                logging.getLogger(__name__).warning("[aiclip] 加载剪辑模块失败: %s", e)
            except Exception:
                pass
            _AICLIP_MODS = None
        return _AICLIP_MODS


_JOBS = {}
_JOBS_LOCK = threading.Lock()
_JOB_KEEP_SEC = 3600  # 任务记录保留 1 小时，避免无限堆积


def _job_new(plan_id=""):
    jid = uuid.uuid4().hex[:12]
    now = time.time()
    with _JOBS_LOCK:
        # 顺手清理过期任务
        for k in [k for k, v in _JOBS.items() if now - v.get("_ts", now) > _JOB_KEEP_SEC]:
            _JOBS.pop(k, None)
        _JOBS[jid] = {
            "id": jid, "状态": "排队中", "方案编号": plan_id,
            "结果": None, "日志": [], "_ts": now,
            # 进度透明的四个字段，网页靠它们让你"看得见在动、知道还要多久"
            "阶段": "排好队了，马上开工", "百分比": 0, "明细": "", "当前画幅": "",
            "已用秒": 0, "预计剩余秒": None, "开始时间": now, "最近更新": now,
        }
    return jid


def _find_active_job(plan_id):
    """同一个方案若已经有任务在剪/排队，就复用它，别连点两次剪出两份撞车。"""
    with _JOBS_LOCK:
        for jid, j in _JOBS.items():
            if (j.get("方案编号") == plan_id
                    and j.get("状态") in ("排队中", "剪辑中")):
                return jid
    return None


def _estimate_remaining(used_sec, percent):
    """按"已花时间 / 已完成比例"线性外推个大概，给新手一个"还要等多久"的谱。

    不追求精确（编码快慢跟机器有关），只求：数字会往下走、别一开始就显示 0、
    别在 100% 时还说要等。前端会明确写"大约"。
    """
    if percent >= 100:
        return 0
    base = max(float(percent), 8.0)   # 分母兜底，开头不至于算出天文数字
    return max(3, int(round(float(used_sec) * (100.0 - base) / base)))


def _job_set(jid, **kw):
    with _JOBS_LOCK:
        if jid in _JOBS:
            _JOBS[jid].update(kw)


def _job_get(jid):
    with _JOBS_LOCK:
        job = _JOBS.get(jid)
        return dict(job) if job else None


def _read_json(handler, max_bytes=200_000):
    """读一个小 JSON body；超限/坏格式返回 None。"""
    try:
        cl = int(handler.headers.get("Content-Length", 0) or 0)
    except Exception:
        cl = 0
    if cl <= 0:
        return {}
    if cl > max_bytes:
        return None
    try:
        return json.loads(handler.rfile.read(cl).decode("utf-8", "replace"))
    except Exception:
        return None


def _as_list(v):
    if isinstance(v, (list, tuple)):
        return [str(x).strip() for x in v if str(x).strip()]
    return [x.strip() for x in str(v or "").replace("，", ",").split(",") if x.strip()]


def handle_plan(handler, parsed):
    """POST /api/aiclip/plan — 出一张方案小纸条（绝不动刀、不产视频）。"""
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    body = _read_json(handler)
    if body is None:
        handler._send_json({"ok": False, "error": "请求内容不合法"}, 400)
        return
    idea = str(body.get("idea", ""))[:500]
    product = str(body.get("product", ""))[:100]
    points = _as_list(body.get("points"))
    aspects = _as_list(body.get("aspects")) or None
    # 智能优化默认开；只有明确传 false 才关，关掉就一点都不改素材。
    enhance_on = body.get("enhance", True) is not False
    contact = str(body.get("contact", ""))[:100]
    # 配音默认关；只有明确打开才联网生成，关掉一点都不碰
    voice_on = body.get("voice", False) is True
    voice_name = str(body.get("voice_name", ""))[:40]
    try:
        p = mods["plan_generator"].build_plan(
            idea=idea, highlights=points, product=product, aspects=aspects,
            title=(idea[:16] or "店铺短视频"), enhance_on=enhance_on,
            contact=contact, voice_on=voice_on, voice_name=voice_name)
        handler._send_json({
            "ok": True,
            "plan": p,
            "summary": mods["plan_generator"].plan_summary(p),
        })
    except Exception as e:
        handler._send_json({"ok": False, "error": "出方案失败: %s" % str(e)[:300]}, 500)


def handle_plans(handler):
    """GET /api/aiclip/plans — 以前的方案列表。"""
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来", "items": []}, 500)
        return
    try:
        rows = [{"plan_id": pid, "name": name, "时间": when, "状态": status, "秒数": sec}
                for pid, name, when, status, sec in mods["plan_generator"].list_plans()]
        handler._send_json({"ok": True, "items": rows})
    except Exception as e:
        handler._send_json({"ok": False, "error": str(e)[:300], "items": []}, 500)


def handle_plan_view(handler, parsed):
    """GET /api/aiclip/plan?id=xxx — 重看某张方案小纸条。"""
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    q = urllib.parse.parse_qs(parsed.query)
    pid = q.get("id", [""])[0].strip()
    if not pid:
        handler._send_json({"ok": False, "error": "缺少方案编号"}, 400)
        return
    p = mods["plan_generator"].load_plan(pid)
    if not p:
        handler._send_json({"ok": False, "error": "找不到这个方案"}, 404)
        return
    handler._send_json({"ok": True, "plan": p,
                        "summary": mods["plan_generator"].plan_summary(p)})


def handle_render(handler, parsed):
    """POST /api/aiclip/render — 你点头后才出片；后台跑，立刻返回任务号。

    三个防坑：
      1. 连点两次：同一方案已有任务在跑，就接回原任务，不重复剪（否则两份会互相覆盖中间文件）。
      2. 素材被删过：出片前先查方案引用的文件还在不在，不在就明确说"请重出方案"，别让人干等。
      3. 进度透明：剪辑每一步都写回任务，网页能显示阶段、百分比、已用/预计剩余时间。
    """
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    body = _read_json(handler)
    if body is None:
        handler._send_json({"ok": False, "error": "请求内容不合法"}, 400)
        return
    pid = str(body.get("plan_id", "")).strip()
    if not pid:
        handler._send_json({"ok": False, "error": "缺少方案编号"}, 400)
        return

    # 连点防撞车：有在跑的任务就复用它
    active = _find_active_job(pid)
    if active:
        handler._send_json({"ok": True, "job_id": active, "reused": True,
                            "note": "这个方案已经在剪了，接着等它就好，不用重复点"})
        return

    plan = mods["plan_generator"].load_plan(pid)
    if not plan:
        handler._send_json({"ok": False, "error": "找不到这个方案，先出方案再出片"}, 404)
        return

    # 素材失效预检：素材删除后旧方案引用的文件已不在，早点说清楚
    missing = []
    for c in plan.get("片段", []):
        p = str(c.get("素材路径", ""))
        if p and not os.path.isfile(p):
            missing.append(c.get("素材名") or os.path.basename(p))
    if missing:
        handler._send_json({
            "ok": False, "stale": True,
            "error": "这张方案引用的素材已经被删掉了（%s），剪不了。"
                     "请回到第三步重新出一张方案再出片。" % "、".join(missing[:3]),
        }, 409)
        return

    jid = _job_new(pid)
    t_start = time.time()

    def on_progress(info):
        used = info.get("已用秒", round(time.time() - t_start, 1))
        pct = int(info.get("百分比", 0))
        _job_set(
            jid,
            阶段=info.get("阶段", "剪辑中"), 百分比=pct,
            明细=info.get("明细", ""), 当前画幅=info.get("当前画幅", ""),
            已用秒=used, 预计剩余秒=_estimate_remaining(used, pct),
            最近更新=time.time(),
        )

    def worker():
        try:
            _job_set(jid, 状态="剪辑中", 阶段="准备开工", 开始时间=t_start,
                     最近更新=time.time())
            mods["editor"].confirm(pid)
            r = mods["editor"].render(pid, progress=on_progress)
            st = "完成" if r.get("ok") else "有问题"
            _job_set(jid, 状态=st, 结果=r, 阶段=("出片完成" if r.get("ok") else "停下了"),
                     百分比=100, 预计剩余秒=0, 最近更新=time.time())
        except Exception as e:
            _job_set(jid, 状态="失败", 阶段="出错了", 预计剩余秒=0,
                     最近更新=time.time(),
                     结果={"ok": False, "成片": [], "失败": [], "自检": [],
                           "日志": ["出片过程出错：%s" % str(e)[:300]]})

    threading.Thread(target=worker, daemon=True, name="aiclip_" + jid).start()
    handler._send_json({"ok": True, "job_id": jid})


def handle_job(handler, parsed):
    """GET /api/aiclip/job?id=xxx — 问一次后台出片进度。

    额外回一个「距上次更新秒」：剪辑引擎每做完一小步都会刷新它。
    数字一直很小 → 确实在干活；长时间不动 → 页面会提醒你，而不是让你干等。
    """
    if not _guard(handler):
        return
    q = urllib.parse.parse_qs(parsed.query)
    jid = q.get("id", [""])[0].strip()
    job = _job_get(jid) if jid else None
    if not job:
        handler._send_json({"ok": False, "error": "找不到这个任务"}, 404)
        return
    last = job.get("最近更新") or job.get("开始时间") or time.time()
    silent = max(0, int(time.time() - last))
    job["距上次更新秒"] = silent
    # 兜底：真卡住时（哪怕是哪天冒出别的原因）也别让网页无限转圈。
    # 90 秒没有任何新进展，就把"疑似卡住"如实报给页面，由页面给用户一句明白话。
    job["疑似卡住"] = bool(job.get("状态") in ("排队中", "剪辑中") and silent > 90)
    job.pop("_ts", None)
    job.pop("开始时间", None)
    job.pop("最近更新", None)
    handler._send_json({"ok": True, **job})


def _output_dir(mods):
    return mods["paths"].OUTPUT_DIR


def handle_outputs(handler):
    """GET /api/aiclip/outputs — 列最近的成片（供网页预览）。"""
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来", "items": []}, 500)
        return
    out_dir = _output_dir(mods)
    rows = []
    try:
        if os.path.isdir(out_dir) and not mods["paths"]._is_sync_path(out_dir):
            for f in os.listdir(out_dir):
                if f.lower().endswith(".mp4"):
                    p = os.path.join(out_dir, f)
                    rows.append({"name": f, "size": os.path.getsize(p),
                                 "mtime": int(os.path.getmtime(p))})
        rows.sort(key=lambda x: x["mtime"], reverse=True)
        handler._send_json({"ok": True, "items": rows[:30], "output_dir": out_dir,
                            "in_sync": mods["paths"]._is_sync_path(out_dir)})
    except Exception as e:
        handler._send_json({"ok": False, "error": str(e)[:300], "items": []}, 500)


def handle_file(handler, parsed):
    """GET /api/aiclip/file?name=xxx.mp4 — 把成片交给网页播放（支持拖动进度）。"""
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    q = urllib.parse.parse_qs(parsed.query)
    name = os.path.basename(q.get("name", [""])[0])
    if not name.lower().endswith(".mp4"):
        handler._send_json({"ok": False, "error": "只允许读取成片文件"}, 400)
        return
    path = os.path.join(_output_dir(mods), name)
    if mods["paths"]._is_sync_path(path) or not os.path.isfile(path):
        handler._send_json({"ok": False, "error": "文件不存在"}, 404)
        return
    try:
        size = os.path.getsize(path)
        start, end = 0, size - 1
        rng = handler.headers.get("Range")
        partial = False
        if rng and rng.startswith("bytes="):
            try:
                a, _, b = rng[len("bytes="):].partition("-")
                if a.strip():
                    start = max(0, int(a))
                if b.strip():
                    end = min(size - 1, int(b))
                if start > end:
                    raise ValueError
                partial = True
            except Exception:
                start, end, partial = 0, size - 1, False
        length = end - start + 1
        handler.send_response(206 if partial else 200)
        handler.send_header("Content-Type", "video/mp4")
        handler.send_header("Accept-Ranges", "bytes")
        handler.send_header("Content-Length", str(length))
        if partial:
            handler.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        handler.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remain = length
            while remain > 0:
                buf = f.read(min(65536, remain))
                if not buf:
                    break
                handler.wfile.write(buf)
                remain -= len(buf)
    except Exception:
        # 连接被浏览器主动断开（用户拖进度条）属正常，不输出噪音
        pass


# ============================================================================
# 收尾防漏（JS-20261120）：成片清理、词表网页编辑
# ============================================================================

def _trash_dir(paths):
    return os.path.join(paths.RUNTIME_ROOT, "_trash")


def handle_output_delete(handler, parsed):
    """POST /api/aiclip/output-delete?name=xxx.mp4 — 把成片移进本机回收站。

    和素材删除一个道理：不真删（运行环境有删除次数锁，真删会没响应），
    移到本机 _trash，后悔能找回，也不占坚果云流量。
    """
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    q = urllib.parse.parse_qs(parsed.query)
    name = os.path.basename(q.get("name", [""])[0])
    if not name.lower().endswith(".mp4"):
        handler._send_json({"ok": False, "error": "只能移除 mp4 成片"}, 400)
        return
    out_dir = _output_dir(mods)
    src = os.path.join(out_dir, name)
    if mods["paths"]._is_sync_path(src):
        handler._send_json({"ok": False, "error": "安全拦截：目标在同步盘"}, 500)
        return
    if not os.path.isfile(src):
        handler._send_json({"ok": False, "error": "这个成片已经不在了"}, 404)
        return
    try:
        trash = _trash_dir(mods["paths"])
        os.makedirs(trash, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        os.replace(src, os.path.join(trash, "%s__%s" % (stamp, name)))
        handler._send_json({"ok": True, "moved_to_trash": True,
                            "note": "已移入本机回收站，后悔能找回"})
    except Exception as e:
        handler._send_json({"ok": False, "error": "移除失败: %s" % str(e)[:200]}, 500)


def _clean_hotword_map(raw):
    """把网页传来的词表洗干净：去空白、限长度、限条数，防乱写撑爆文件。"""
    out = {}
    if not isinstance(raw, dict):
        return out
    for k, v in raw.items():
        k, v = str(k).strip(), str(v).strip()
        if not k or not v or len(k) > 40 or len(v) > 40:
            continue
        out[k] = v
        if len(out) >= 100:
            break
    return out


def handle_hotwords(handler, parsed):
    """GET /api/aiclip/hotwords — 读词表；POST — 整表保存（不用手改配置文件）。

    词表是「容易写错的写法 → 正确写法」。店名、产品名、地名写进来，
    字幕和配文里出现错写就会自动改回正确写法，并且把改了哪几处摆给你看。
    """
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    hw = mods["hotwords"]
    try:
        if handler.command == "POST":
            body = _read_json(handler)
            if body is None or not isinstance(body, dict):
                handler._send_json({"ok": False, "error": "请求内容不合法"}, 400)
                return
            words = _clean_hotword_map(body.get("词表"))
            # 整体覆盖：网页上删掉的行就该真删掉，不做增量合并
            saved = hw.replace_words(words)
            handler._send_json({"ok": True, "词表": saved, "note": "已保存，下次出方案就生效"})
        else:
            words = hw.load_words()
            handler._send_json({"ok": True, "词表": words,
                                "只有示例": all(str(k).startswith("示例") for k in words) if words else True})
    except Exception as e:
        handler._send_json({"ok": False, "error": str(e)[:200]}, 500)


def handle_plan_delete(handler, parsed):
    """POST /api/aiclip/plan-delete?id=xxx — 把旧方案移进回收站，列表不再堆垃圾。"""
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    q = urllib.parse.parse_qs(parsed.query)
    pid = q.get("id", [""])[0].strip()
    if not pid:
        handler._send_json({"ok": False, "error": "缺少方案编号"}, 400)
        return
    path = mods["plan_generator"]._plan_path(pid)
    if mods["paths"]._is_sync_path(path):
        handler._send_json({"ok": False, "error": "安全拦截：方案在同步盘"}, 500)
        return
    if not os.path.isfile(path):
        handler._send_json({"ok": False, "error": "这个方案已经不在了"}, 404)
        return
    try:
        trash = _trash_dir(mods["paths"])
        os.makedirs(trash, exist_ok=True)
        stamp = time.strftime("%Y%m%d_%H%M%S")
        os.replace(path, os.path.join(trash, "%s__%s" % (stamp, os.path.basename(path))))
        handler._send_json({"ok": True, "moved_to_trash": True})
    except Exception as e:
        handler._send_json({"ok": False, "error": "移除失败: %s" % str(e)[:200]}, 500)


# ============================================================================
# 画面标注（JS-20261122-04）：看小图标产品 → 字幕跟着画面走
# ============================================================================

def _scene_frame_allowed(mods, name, plan_id=""):
    """只允许读方案里登记过的分段小图，挡住目录穿越和乱读文件。"""
    name = os.path.basename(str(name or ""))
    if not name.lower().endswith(".jpg") or not name.startswith("scene_"):
        return None
    root = os.path.join(mods["paths"].PROJECTS_DIR, "_scenes")
    path = os.path.join(root, name)
    if mods["paths"]._is_sync_path(path) or not os.path.isfile(path):
        return None
    # 若给了方案号，再核一次这个图确实属于这张方案
    if plan_id:
        p = mods["plan_generator"].load_plan(plan_id)
        if p:
            names = set()
            for c in p.get("片段", []):
                for s in c.get("画面分段", []):
                    if s.get("帧文件名"):
                        names.add(str(s["帧文件名"]))
            if name not in names:
                return None
    return path


def handle_scene_frame(handler, parsed):
    """GET /api/aiclip/scene-frame?name=scene_xxx.jpg&plan=xxx — 返回分段小图。"""
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    q = urllib.parse.parse_qs(parsed.query)
    name = q.get("name", [""])[0]
    plan_id = q.get("plan", [""])[0]
    path = _scene_frame_allowed(mods, name, plan_id)
    if not path:
        handler._send_json({"ok": False, "error": "没找到这张分段图"}, 404)
        return
    try:
        with open(path, "rb") as f:
            data = f.read()
        handler.send_response(200)
        handler.send_header("Content-Type", "image/jpeg")
        handler.send_header("Content-Length", str(len(data)))
        handler.send_header("Cache-Control", "no-store")
        handler.end_headers()
        handler.wfile.write(data)
    except Exception:
        pass


def handle_scene_marks(handler, parsed):
    """POST /api/aiclip/scene-marks — 存画面标注并重排字幕。

    body: {"plan_id": "plan_xxx", "marks": {"1": {"1": "腐竹", "2": "丸子"}}}
    """
    if not _guard(handler):
        return
    mods = _load_aiclip()
    if not mods:
        handler._send_json({"ok": False, "error": "剪辑模块没加载起来"}, 500)
        return
    body = _read_json(handler)
    if body is None:
        handler._send_json({"ok": False, "error": "请求内容不合法"}, 400)
        return
    pid = str(body.get("plan_id", ""))[:120]
    marks = body.get("marks")
    if not pid or not isinstance(marks, dict):
        handler._send_json({"ok": False, "error": "缺少方案编号或标注内容"}, 400)
        return
    try:
        plan, notes = mods["plan_generator"].update_plan(pid, {"画面标注": marks})
        if not plan:
            handler._send_json({"ok": False, "error": "找不到这张方案"}, 404)
            return
        handler._send_json({
            "ok": True, "notes": notes,
            "summary": mods["plan_generator"].plan_summary(plan),
            "片段": [{"序号": c.get("序号"),
                     "字幕句": c.get("字幕句", []),
                     "画面分段": c.get("画面分段", [])} for c in plan.get("片段", [])],
        })
    except Exception as e:
        handler._send_json({"ok": False, "error": "保存标注失败: %s" % str(e)[:300]}, 500)
