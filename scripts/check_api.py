"""单次真实规划验证。使用随机新题、临时数据库和桌面按钮，不提交求解。"""

import os
import random
from getpass import getpass
from tempfile import TemporaryDirectory
from time import monotonic

from aceagent.llm import Model
from aceagent.store import ROOT, Store
from aceagent.ui.app import QApplication, Window, prepare_display
from scripts.live import wait
from scripts.random_cases import choose_seed, generate


def check(model, seed):
    case = random.Random(seed).choice(list(generate(seed)))
    print("seed", seed, case.family, flush=True)
    app = QApplication.instance() or QApplication([])
    prepare_display(app)
    with TemporaryDirectory(dir=ROOT / "workspace") as tmp:
        w = Window(Store(tmp))
        w.show()
        w.model = model
        w.eq.setPlainText(case.task.equations)
        w.cond.setPlainText(case.task.conditions)
        w.goal.setPlainText(case.task.objective)
        start = monotonic()
        w.analyze.click()
        try:
            wait(app, lambda: w.job is None, 115)
            print("elapsed", round(monotonic() - start, 2), "s")
            assert w.approve.isEnabled() and w.pages.currentIndex() == 1, w.notice.text()
            assert not w.wait_box.isVisible() and w.store.history() == []
            p = w.draft
            assert (
                p.bounds == case.plan.bounds
                and p.initial == case.plan.initial
                and p.time == case.plan.time
            )
            print("Plan OK", p.methods, p.bounds, p.first.methods)
        finally:
            w.close()


if __name__ == "__main__":
    seed = choose_seed(os.environ.get("ACE_TEST_SEED"))
    check(Model(key=getpass("API key (hidden): ").strip()), seed)
