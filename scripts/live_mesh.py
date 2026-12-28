"""新随机边值题。真实模型规划 → 界面批准 → 子进程两批监督。仅合成任务。"""

import random
import secrets
from getpass import getpass

from aceagent.llm import Model
from aceagent.store import ROOT, Store
from scripts.live import QApplication, Window, prepare_display, wait


def check(model, seed):
    r = random.Random(seed)
    a, b, m = r.randint(1, 5), r.randint(1, 6), r.randint(2, 4)
    app = QApplication.instance() or QApplication([])
    prepare_display(app)
    store = Store(ROOT / "workspace" / "validation" / f"mesh-{seed}")
    w = Window(store)
    w.show()
    w.model = model
    w.eq.setPlainText(f"-u'' + ({a}+{b}*x)*u = ({m}*pi)^2*sin({m}*pi*x)+x*(1-x)")
    w.cond.setPlainText("u(0)=0, u(1)=0")
    w.goal.setPlainText(
        "在 16 至 1024 个区间的倍增序列中，寻找首个节点偏差估计 ≤ 2e-4 的网格。首批 16、32、64。根据观测阶预估后续需要的网格并成批追加。"
    )
    w.limits["calls"].setValue(4)
    w.limits["trials"].setValue(7)
    w.analyze.click()
    wait(app, lambda: w.job is None, 110)
    if not w.approve.isEnabled():
        raise ValueError(w.notice.text())
    assert (w.draft.start, w.draft.limit, w.draft.target) == (16, 1024, 2e-4)
    w.approve.click()
    assert w.key and w.key in w.processes, w.notice.text()
    print("started", seed, w.key, flush=True)
    wait(app, lambda: not w.busy(w.key), 360)
    w.poll()
    s = store.read(w.key)
    print(s["status"], s["calls"], [(o["trial"]["point"], o["verdict"]) for o in s["observations"]])
    assert s["status"] == "模型评估完成" and len(s["reviews"]) >= 2, s["note"]
    assert s["reviews"][1]["previous_assessment"] == s["reviews"][0]["assessment"]
    assert "研究问题" in w.report.toPlainText()
    w.close()


if __name__ == "__main__":
    check(
        Model(key=getpass("DeepSeek API key (hidden): ").strip(), json_mode=True, thinking="high"),
        secrets.randbits(32),
    )
