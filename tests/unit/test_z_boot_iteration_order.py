"""JS-20261203-36：开机自迭代必须先抓数据、再复盘。

原来只 sleep(60) 就触发复盘，正好和调度器的 data_refresh 首跑（同样 60 秒）
撞在同一秒——复盘拿着旧数据空转（日志"已复盘 0 / 未开奖跳过 86"），
且新开奖号码根本没抓下来。
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))))

import launch_jinshuiyao as L  # noqa: E402


def test_boot_fetches_before_review(monkeypatch):
    order = []
    done = threading.Event()

    class FakeSched:
        def run_once(self, name, wait=False, timeout=None):
            order.append(name)
            return {"reviews": 1} if name == "auto_review" else {"fetched": 5}

    import core.infra.scheduler as sched_mod
    monkeypatch.setattr(sched_mod, "get_scheduler", lambda: FakeSched())

    import engines.self_iteration as si

    def fake_run_self_iteration(data_dir=None, review_fn=None,
                                knowledge_refresh_fn=None, **kwargs):
        if callable(review_fn):
            review_fn()          # 真实流程里先复盘
        order.append("iter")     # 复盘之后才是链路探测
        done.set()
        return {"mismatch": False}

    monkeypatch.setattr(si, "run_self_iteration", fake_run_self_iteration)

    L._boot_self_iteration(boot_wait=0)
    assert done.wait(5), "自迭代应在测试时间内跑完"

    assert order, "自迭代没有产生任何调用"
    assert order[0] == "data_refresh", "必须先抓数据，实际首个调用是 %s" % order[0]
    assert "auto_review" in order, "抓完之后必须复盘"
    assert order.index("data_refresh") < order.index("auto_review"), \
        "抓取必须在复盘之前：%s" % order
    assert order[-1] == "iter", "最后才做链路探测：%s" % order
