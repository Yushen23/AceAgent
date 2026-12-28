"""随机合成问题。通过桌面按钮和独立子进程验证真实模型，最多四次请求。"""

import os
import random
from getpass import getpass
from time import monotonic, sleep

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from aceagent.llm import Model
from aceagent.store import ROOT, Store
from aceagent.ui.app import QApplication, Window, prepare_display
from scripts.random_cases import choose_seed, generate


def wait(app, condition, seconds):
    start = monotonic()
    while not condition():
        if monotonic() - start > seconds:
            raise TimeoutError("界面操作等待超时")
        app.processEvents()
        sleep(0.05)


def check(model, seed, store=None):
    case = random.Random(seed).choice(list(generate(seed)))
    print("seed", seed, case.family, case.task, flush=True)
    app = QApplication.instance() or QApplication([])
    prepare_display(app)
    store = store or Store(ROOT / "workspace" / "validation" / str(seed))
    w = Window(store)
    w.show()
    w.model = model
    w.eq.setPlainText(case.task.equations)
    w.cond.setPlainText(case.task.conditions)
    w.goal.setPlainText(case.task.objective)
    w.limits["trials"].setValue(10)
    w.limits["calls"].setValue(4)
    w.analyze.click()
    wait(app, lambda: w.job is None, 105)
    assert w.approve.isEnabled(), w.notice.text()
    assert (
        w.draft.initial == case.plan.initial
        and w.draft.time == case.plan.time
        and w.draft.bounds == case.plan.bounds
    )
    w.approve.click()
    assert w.key and w.key in w.processes, w.notice.text()
    print("run", w.key, flush=True)
    wait(app, lambda: not w.busy(w.key), 360)
    w.poll()
    state = store.read(w.key)
    print(state["status"], state["batch"], state["calls"], len(state["observations"]), flush=True)
    assert state["status"] in {"模型评估完成", "有限结论"}, state["note"]
    assert (
        state["batch"] >= 2
        and state["reviews"][1]["previous_assessment"] == state["reviews"][0]["assessment"]
    )
    assert w.table.rowCount() == len(state["observations"])
    assert set(case.plan.methods) <= {
        o["trial"]["method"] for o in state["observations"] if o["verdict"] == "pass"
    }
    w.close()


if __name__ == "__main__":
    seed = choose_seed(os.environ.get("ACE_TEST_SEED"))
    check(Model(key=getpass("API key (hidden): ").strip(), thinking="high"), seed)
