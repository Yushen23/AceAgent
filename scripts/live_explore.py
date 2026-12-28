"""独立工作区 + 合成库存序列，通过桌面按钮启动实际子进程，最多 4 次请求。"""

import random
import secrets
from getpass import getpass

from aceagent.llm import Model
from aceagent.store import ROOT, Store
from scripts.live import QApplication, Window, prepare_display, wait


def check(model, seed):
    rng = random.Random(seed)
    demand = [rng.randint(2, 10) for _ in range(12)]
    app = QApplication.instance() or QApplication([])
    prepare_display(app)
    st = Store(ROOT / "workspace" / "validation" / f"explore-{seed}")
    w = Window(st)
    w.model = model
    w.show()
    w.example("探索 · Python 库存")
    w.cond.setPlainText(f"demand={demand}, k=[1,9]")
    w.goal.setPlainText(
        "库存初始为零，每天先补货 k 再满足需求，缺货不结转。研究累计缺货量随 k 的变化，最低 5 个有效点。首批取 1、5、9，第二批请按实测挑两个新点并量化预测，复审时核对差值。"
    )
    w.limits["calls"].setValue(4)
    w.limits["trials"].setValue(5)
    print("seed", seed, demand, flush=True)
    w.analyze.click()
    wait(app, lambda: w.job is None, 110)
    assert w.approve.isEnabled(), w.notice.text()
    assert (
        w.draft.metric == "shortage"
        and w.draft.minimum == 5
        and sorted(w.draft.first.points) == [1, 5, 9]
    )
    w.approve.click()
    assert w.key in w.processes, w.notice.text()
    print(w.key, flush=True)
    wait(app, lambda: not w.busy(w.key), 330)
    w.poll()
    s = st.read(w.key)
    print(s["status"], s["calls"], s["events"][-4:], flush=True)
    assert s["status"] == "模型评估完成" and s["reviews"][-1]["verification"]["valid"] == 5
    assert s["reviews"][1]["previous_assessment"] == s["reviews"][0]["assessment"]
    assert "实测" in w.report.toPlainText() and w.table.rowCount() == 5
    w.close()


if __name__ == "__main__":
    check(
        Model(key=getpass("DeepSeek API key (hidden): ").strip(), thinking="high", json_mode=True),
        secrets.randbits(32),
    )
