"""所有页面共用同一服务入口，计算运行在独立进程中。"""

import importlib
import sys
from time import monotonic, time

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from aceagent import __version__, service
from aceagent.agent.planner import propose
from aceagent.agent.retrieval import References
from aceagent.contracts import Budget, ResearchTask
from aceagent.extensions.registry import disabled_at
from aceagent.runtime.recovery import can_retry
from aceagent.runtime.worker import start
from aceagent.store import REPLAYS, Store, active
from aceagent.ui import monitor, plan, results, settings, task
from aceagent.ui.request import Request, explain
from aceagent.ui.widgets import STYLE, button, card, label, panel, row


class Window(QMainWindow):
    def __init__(self, store):
        super().__init__()
        self.setWindowTitle(f"AceAgent {__version__} · 自主计算实验智能体")
        self.resize(1320, 850)
        self.setMinimumSize(1110, 740)
        self.store = store
        self.model = settings.load(store)
        self.job = self.key = self.state = self.draft = None
        self.processes = {}
        self.plan_refs = None
        self.run_sources = {}
        self.planning = 0
        self.recognized_axes = None
        self.snapshot = None
        self.request_timeout = 100
        self.request_timer = QTimer(self)
        self.request_timer.setInterval(100)
        self.request_timer.timeout.connect(self.check_request)
        self.timer = QTimer(self)
        self.timer.setInterval(450)
        self.timer.timeout.connect(self.poll)
        base = QWidget()
        base.setObjectName("base")
        self.setCentralWidget(base)
        layout = QHBoxLayout(base)
        layout.setContentsMargins(14, 14, 20, 14)
        layout.setSpacing(21)
        side, left = panel(kind="side")
        layout.addWidget(side)
        side.setFixedWidth(225)
        left.addWidget(label("AceAgent", "logo"))
        left.addWidget(label(f"自主计算实验智能体   /   {__version__}"))
        left.addSpacing(12)
        self.pages = QStackedWidget()
        self.nav = []
        for i, title in enumerate(["研究任务", "实验方案", "实验监督", "研究报告"]):
            btn = button(f"0{i + 1}    {title}", lambda checked=False, j=i: self.goto(j))
            btn.setCheckable(True)
            self.nav.append(btn)
            left.addWidget(btn)
        left.addSpacing(13)
        left.addWidget(label("历史实验"))
        self.archive = QListWidget()
        self.archive.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.archive.itemClicked.connect(self.open_history)
        left.addWidget(self.archive, 1)
        self.config = button("LLM API 设置", lambda: settings.settings(self))
        left.addWidget(self.config)
        center = QVBoxLayout()
        center.setSpacing(16)
        layout.addLayout(center, 1)
        self.title = label("", "title")
        self.mode = label("请配置模型", "pill")
        center.addLayout(row(self.title, None, self.mode))
        self.wait_box = QWidget()
        wait_layout = QHBoxLayout(self.wait_box)
        wait_layout.setContentsMargins(0, 0, 0, 0)
        self.wait_label = label("", "pill", True)
        self.cancel_button = button("取消等待", self.cancel_request)
        wait_layout.addWidget(self.wait_label, 1)
        wait_layout.addWidget(self.cancel_button)
        center.addWidget(self.wait_box)
        self.wait_box.hide()
        for view in [task.task_view, plan.plan_view, monitor.monitor_view, results.results_view]:
            self.pages.addWidget(view(self))
        center.addWidget(self.pages, 1)
        self.notice = label("", wrap=True)
        center.addWidget(self.notice)
        self.approve.setEnabled(False)
        self.rethink.setEnabled(False)
        self.update_actions(False)
        self.goto(0)
        self.refresh()
        self.notify("输入模型、条件和研究目标后，程序会自动识别任务并生成方案。")
        if (
            self.archive.count()
            and self.store.read(self.archive.item(0).data(Qt.UserRole))["status"] == "待执行"
        ):
            self.notify(
                "有已批准的待执行任务。请配置原模型，选择左侧历史实验并点击“继续”，无需再次生成方案。"
            )

    def goto(self, i):
        self.pages.setCurrentIndex(i)
        self.title.setText(["提出研究问题", "确认实验设计", "追踪实验与决策", "复核研究结论"][i])
        for j, b in enumerate(self.nav):
            b.setChecked(i == j)

    def notify(self, text):
        self.notice.setText(str(text)[:340])

    def invalidate(self, *args):
        if self.job:
            self.cancel_request()
        self.draft = None
        self.plan_refs = None
        self.approve.setEnabled(False)
        self.rethink.setEnabled(False)
        self.cost.setText("请先在研究任务页生成有效方案。")
        self.scheme.setPlainText("等待规划。编辑研究任务或预算后请重新生成方案。")
        for ed in self.fields.values():
            ed.clear()
        for k, ed in self.checks.items():
            if not k.startswith("min_"):
                ed.clear()
        self.batch.clear()

    def changed_task(self):
        self.history_source.setCurrentIndex(0)
        self.planning = 0
        self.recognized_axes = None
        self.discuss.clear()
        self.invalidate()

    def task(self):
        return ResearchTask(
            model_kind=self.recognized_axes[0] if self.recognized_axes else "auto",
            study=self.recognized_axes[1] if self.recognized_axes else "auto",
            equations=self.eq.toPlainText().strip(),
            conditions=self.cond.toPlainText().strip(),
            objective=self.goal.toPlainText().strip(),
        )

    def budget(self):
        return Budget(**{k: v.value() for k, v in self.limits.items()})

    def request(self, fn, success, purpose):
        if self.job:
            return
        self.job = Request(self.model, fn, success, purpose)
        self.request_controls = (
            self.analyze,
            self.rethink,
            self.approve,
            self.config,
            self.ask,
            self.archive,
            self.history_source,
            self.tool_button,
        )
        self.enabled_before = [w.isEnabled() for w in self.request_controls]
        for widget in self.request_controls:
            widget.setEnabled(False)
        self.wait_box.show()
        self.notify("取消只结束本次等待，已经发出的请求仍可能计费。")
        self.request_timer.start()
        self.check_request()

    def end_request(self):
        self.request_timer.stop()
        self.wait_box.hide()
        self.job = None
        for widget, enabled in zip(self.request_controls, self.enabled_before):
            widget.setEnabled(enabled)
        self.ask.setEnabled(bool(self.state and not self.stop.isEnabled()))

    def cancel_request(self, checked=False, *, timeout=False):
        if not self.job:
            return
        job = self.job
        job.cancel.set()
        self.end_request()
        text = "已超过等待时限" if timeout else "已取消等待"
        self.notify(f"{job.purpose} · {text}。输入已保留，迟到的回复不会生效，可手动重试。")

    def check_request(self):
        job = self.job
        if not job:
            return
        elapsed = monotonic() - job.started
        if not job.result.done():
            if elapsed >= self.request_timeout:
                self.cancel_request(timeout=True)
                return
            self.wait_label.setText(
                f"{job.purpose}　·　等待模型 {int(elapsed)} 秒 / {self.request_timeout:g} 秒上限"
            )
            return
        self.end_request()
        try:
            job.success(job.result.result())
        except Exception as exc:
            self.notify(f"{job.purpose}未完成 · {explain(exc)}")

    def propose(self):
        if self.job:
            return
        try:
            self.model.check()
            t, b = self.task(), self.budget()
            reserve = 2 if getattr(self.model, "supports_task_recognition", False) and (
                t.model_kind == "auto" or t.study == "auto"
            ) else 1
            if self.planning + reserve >= b.calls:
                raise ValueError("请提高模型调用预算，至少为复审留出一次额度")
            extra = self.discuss.toPlainText()[:1200]
            if self.draft and getattr(self.draft, "domain", "") == "exploration":
                from aceagent.ui.explore import values

                extra += "\n探索授权修改 " + str(values(self))[:1500]
            elif self.draft and getattr(self.draft, "domain", "") == "bvp_1d":
                extra += (
                    "\n网格授权编辑内容 "
                    + str({k: e.text() for k, e in self.mesh_fields.items()})[:1500]
                )
            elif self.draft:
                extra += (
                    "\n原方案及当前编辑内容："
                    + str({k: e.text() for k, e in self.fields.items()})[:1800]
                    + str({k: e.text() for k, e in self.checks.items()})[:1200]
                    + self.batch.toPlainText()[:2000]
                )
            self.planning += reserve
            selected = self.history_source.currentData()
            refs = References(self.store, (selected,) if selected else ())

            def success(p):
                axes = (t.model_kind, t.study)
                if axes[0] == "auto" or axes[1] == "auto":
                    from aceagent.core.capabilities import axes as plan_axes

                    axes = plan_axes(p)
                self.recognized_axes = axes
                self.plan_refs = refs
                self.update_tools()
                self.rethink.setEnabled(True)
                plan.show_plan(self, p)
                if selected:
                    self.scheme.append("\n".join(refs.trace))

            disabled = disabled_at(self.store.root)
            self.request(
                lambda model: propose(model, t, b, extra, disabled, references=refs),
                success, "生成实验方案",
            )
        except Exception as exc:
            self.notify(exc)

    def dirty(self):
        if self.job:
            self.cancel_request()
        self.approve.setEnabled(False)
        self.cost.setText("已修改，请核对当前方案。")

    def validate(self):
        if self.job:
            return
        try:
            p, queue = plan.edited(self)
            if self.planning >= self.budget().calls:
                raise ValueError("模型额度不足")
            plan.describe(self, p, queue)
            self.approve.setEnabled(True)
            if getattr(p, "domain", "") == "exploration":
                return self.notify("请核对模型、参数范围、响应指标和最低有效点数。")
            if getattr(p, "domain", "") == "bvp_1d":
                return self.notify("请核对边界、网格、允许切换的解法及估计门槛。")
            self.notify(
                "请核对初值、参数及验收条件，尤其是必测方法和必测点。授权后仅在边界内进行调整。"
            )
        except Exception as exc:
            self.approve.setEnabled(False)
            self.cost.setText("方案无效 · " + str(exc)[:175])
            self.notify(exc)

    def submit(self):
        if self.job:
            return
        try:
            p, _ = plan.edited(self)
            self.key = service.create(
                self.store,
                self.model,
                self.task(),
                p,
                self.budget(),
                self.planning,
                proposed=self.draft,
                references=self.plan_refs,
            )
            if self.plan_refs and self.plan_refs.ids:
                self.run_sources[self.key] = self.plan_refs.ids
            self.history_source.setCurrentIndex(0)
            self.plan_refs = None
            self.draft = None
            self.planning = 0
            self.approve.setEnabled(False)
            self.rethink.setEnabled(False)
            self.snapshot = None
            self.state = self.store.read(self.key)
            self.goto(2)
            self.poll()
            self.resume()
        except Exception as exc:
            self.notify(exc)

    def resume(self):
        try:
            key = self.key
            folder = self.store.folder(key)
            s = self.store.read(key)
            if active(folder) or self.busy(key):
                if s["status"] == "积分暂停":
                    (folder / "pause").unlink(missing_ok=True)
                    self.notify("已请求从内存继续")
                    return
                raise ValueError("任务已经在运行")
            self.model.check()
            if s["status"] not in service.RESUMABLE:
                raise ValueError("任务已经结束")
            if s["provider"] != [self.model.endpoint, self.model.name]:
                raise ValueError("请在设置中恢复原模型及服务地址")
            answer = ""
            recovery = ""
            if s["pending"]:
                t = s["pending"]
                dialog = QMessageBox(self)
                dialog.setWindowTitle("核对中断试验")
                dialog.setText(
                    f"{t['id']} · {t['method']} · {t['point']} 尚未提交。\n实际调用未知，原尝试计入 1 次。当前求解没有磁盘检查点。\n重算将重新执行该项，另计一次。跳过将阻止该配置自动重算。"
                )
                retry = dialog.addButton(
                    "重新求解" if s.get("domain") in ("bvp_1d", "exploration") else "从初值重算",
                    QMessageBox.ActionRole,
                )
                retry.setEnabled(can_retry(s))
                skip = dialog.addButton("跳过该配置", QMessageBox.DestructiveRole)
                cancel = dialog.addButton("暂不恢复", QMessageBox.RejectRole)
                dialog.setDefaultButton(cancel)
                dialog.exec()
                if dialog.clickedButton() not in (retry, skip):
                    return
                recovery = ("retry:" if dialog.clickedButton() == retry else "skip:") + t["id"]
            elif s.get("model_pending"):
                if (
                    QMessageBox.question(
                        self,
                        "核对模型请求",
                        "上次请求结果未知，仍占用一次额度。是否在剩余额度内继续？",
                        QMessageBox.Yes | QMessageBox.No,
                        QMessageBox.No,
                    )
                    != QMessageBox.Yes
                ):
                    return
            if s["status"] in ("待用户补充", "待复核"):
                answer, ok = QInputDialog.getMultiLineText(
                    self, "提供补充信息", s["note"] + "\n补充意见不能变更已批准范围。"
                )
                if not ok or not answer.strip():
                    return
            for flag in ("pause", "stop", "error.txt"):
                (folder / flag).unlink(missing_ok=True)
            try:
                args = (self.store, key, self.model, answer)
                options = {"recovery": recovery} if recovery else {}
                if key in self.run_sources:
                    options["reference_ids"] = self.run_sources[key]
                self.processes[key] = start(*args, **options)
            except OSError as exc:
                self.poll()
                self.notify(f"进程启动失败，任务已保存。可点击“继续”重试。{exc}")
                return
            self.timer.start()
            self.snapshot = None
            self.notify("已启动计算进程。关闭窗口后实验仍可运行。")
            self.poll()
        except Exception as exc:
            self.notify(exc)

    def busy(self, key):
        proc = self.processes.get(key)
        return proc is not None and proc.poll() is None

    def refresh(self):
        self.archive.clear()
        selected = self.history_source.currentData()
        self.history_source.blockSignals(True)
        self.history_source.clear()
        self.history_source.addItem("不发送历史摘要", None)
        for k, status, text in self.store.history():
            if status not in service.RESUMABLE:
                self.history_source.addItem(f"{k} · {status} · {text[:28]}", k)
            item = QListWidgetItem(text[:10] + "…\n" + k[4:8] + " " + k[9:13] + " · " + status)
            item.setToolTip(text)
            item.setData(Qt.UserRole, k)
            self.archive.addItem(item)
        index = self.history_source.findData(selected) if selected else 0
        self.history_source.setCurrentIndex(max(0, index))
        self.history_source.blockSignals(False)
        if index < 0:
            self.invalidate()

    def replay(self, key="demo"):
        if self.job:
            return
        self.timer.stop()
        self.snapshot = None
        self.key = key
        self.goto(2)
        self.poll()
        if key == "explore04":
            return self.notify(
                "DeepSeek 实测 · 第 2 批追加 k=3、7。查看 T005 的预测与实测，再对照研究报告。"
            )
        if key == "mesh03":
            return self.notify(
                "DeepSeek 实测 · 三层估阶后模型选择加密至 128、256。研究报告中可查看网格收敛图。"
            )
        if key == "study02":
            self.notify(
                "DeepSeek 实测 · 2 批 5 次求解。查看 T003 的超标记录，再对比 T004 和 T005 的实际调用。"
            )
            return
        self.notify("真实模型记录 · 4 批 12 次计算。早期计时精度不足的项标为 —，请以轨迹和调用数复核。")

    def open_history(self, item):
        self.key = item.data(Qt.UserRole)
        self.snapshot = None
        self.table.clearSelection()
        self.timer.start()
        self.goto(2)
        self.poll()
        self.notify("正在查看已保存的实验，研究任务页用于新建实验。")

    def signal(self, flag):
        (self.store.folder(self.key) / flag).touch()
        self.notify("指令已提交，下一个安全点生效。")

    def hold_group(self):
        key = self.key
        s = self.store.read(key)
        pending = s.get("pending")
        groups = {}
        for t in s["queue"]:
            if t != pending:
                groups.setdefault(str(t["point"]), t)
        if not groups:
            return self.notify("本批没有尚未启动的试验。")
        name, ok = QInputDialog.getItem(
            self,
            "暂缓参数组",
            "本组未启动的试验将等待手动继续，其他组照常运行。",
            list(groups),
            0,
            False,
        )
        if ok and self.key == key:
            t = groups[name]
            current = self.store.read(key)
            if t not in current["queue"] or t == current.get("pending"):
                return self.notify("该试验已开始或结束，请重新选择。")
            self.signal("hold-" + t["id"])

    def update_actions(self, running):
        paused = bool(running and self.state["status"] == "积分暂停")
        self.pause.setEnabled(running and not paused)
        self.hold.setEnabled(
            bool(running and self.state["queue"] and self.state.get("domain", "ivp") == "ivp")
        )
        self.stop.setEnabled(running)
        self.resume_button.setEnabled(
            paused or bool(self.state and not running and self.state["status"] in service.RESUMABLE)
        )
        self.ask.setEnabled(bool(self.state and not running and not self.job))
        self.export.setEnabled(bool(self.key))
        self.save_report.setEnabled(bool(self.state and not running))

    def poll(self):
        if not self.key:
            return
        folder = self.store.folder(self.key)
        running = self.key not in REPLAYS and (self.busy(self.key) or active(folder))
        s = self.store.read(self.key)
        token = (self.key, s["status"], s["elapsed"], running, len(s["events"]))
        if token == self.snapshot:
            if running and s.get("model_pending") and s.get("review_started"):
                self.telemetry.setText(
                    f"等待模型复审 · 第 {s['batch']} 批 · 已等 {max(0, int(time() - s['review_started']))} 秒"
                )
            return
        self.state = s
        self.snapshot = token
        self.update_actions(running)
        monitor.render(self, s)
        if not running:
            self.timer.stop()
            if s["status"] == "待执行":
                self.live.setText("待执行 · 方案已保存，点击“继续”启动")
            elif s["status"] in ("运行中", "积分暂停"):
                self.live.setText("进程中断，核对后可继续")
            elif s["status"] == "分组已暂停":
                self.live.setText("分组已暂停 · 点击继续运行暂缓组")
            if (folder / "error.txt").is_file():
                self.notify((folder / "error.txt").read_text(encoding="utf8")[:300])
            results.show(self, s)
        else:
            self.report.setPlainText("实验运行中，完成或暂停后生成报告。")
            self.evidence.clear()
            self.trace.clear()
            self.figure.clear()
            self.canvas.draw_idle()
            self.comparison.clear()
            self.comparison_canvas.draw_idle()
        self.refresh()

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.folder(self.key))))

    def followup(self):
        try:
            self.model.check()
        except Exception as exc:
            return self.notify(exc)
        q, ok = QInputDialog.getMultiLineText(self, "追问结果", "额外请求一次模型，不改变实验与额度。")
        if not ok or not q.strip():
            return
        from aceagent.report import summary

        s = self.state
        payload = dict(
            question=q[:1500], task=s["task"], data=summary(s)[:8000], last_review=s["reviews"][-1:]
        )

        def display(obj):
            self.report.append(card("追问 · " + q, obj.get("answer", "无回答")))
            self.notify("模型解读仅在当前页面显示。")

        self.request(
            lambda model: model.ask('依据现有证据回答并引用编号，返回 {"answer":"..."}', payload),
            display,
            "追问研究结果",
        )

    def closeEvent(self, event):
        self.cancel_request()
        event.accept()


def prepare_display(app):
    import os
    from pathlib import Path

    from PySide6.QtGui import QFontDatabase

    if "Microsoft YaHei UI" not in QFontDatabase.families():
        for filename in ("msyh.ttc", "msyhbd.ttc"):
            path = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / filename
            if path.exists():
                QFontDatabase.addApplicationFont(str(path))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)


def launch(smoke=False):
    app = QApplication.instance() or QApplication(sys.argv[:1])
    prepare_display(app)
    w = Window(Store())
    w.show()
    if smoke:
        app.processEvents()
        assert w.pages.count() == 4 and not w.approve.isEnabled()
        assert callable(w.resume) and not w.resume_button.isEnabled()
        w.replay()
        w.goto(3)
        w.result_tabs.setCurrentIndex(2)
        app.processEvents()
        assert w.trace.count() == 12 and len(w.state["reviews"]) == 4
        w.replay("study02")
        assert (
            w.trace.count() == 5
            and w.table.item(4, 4).text() == "2356"
            and not w.resume_button.isEnabled()
        )
        assert "研究问题" in w.report.toPlainText() and "T005" in w.evidence.toPlainText()
        w.replay("mesh03")
        assert w.trace.count() == 5 and "N = 256" in w.report.toPlainText()
        from aceagent.extensions import mesh, registry

        mesh.selfcheck(registry(), mesh.Plan.model_validate(w.state["plan"]))
        w.replay("explore04")
        assert w.trace.count() == 5 and "实测" in w.report.toPlainText()
        from aceagent.research import exploration

        exploration.selfcheck(registry(), exploration.Plan.model_validate(w.state["plan"]))
        # 打包后必须能加载 HTTP 后端。这里使用进程内同步模拟传输，避免
        # smoke test 依赖 Windows 环境的 socketpair 和事件循环实现。
        import httpx

        importlib.import_module("anyio._backends._asyncio")
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json={"ok": True}))
        with httpx.Client(transport=transport) as client:
            response = client.get("https://example.invalid")
            assert response.json()["ok"]
        w.close()
        return 0
    return app.exec()
