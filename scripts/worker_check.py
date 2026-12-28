"""用本机模拟服务检查独立进程、暂停、跨批记忆与二次启动。"""

import argparse
import json
import os
import random
import subprocess
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from aceagent.agent.planner import propose
from aceagent.contracts import Budget
from aceagent.llm import Model
from aceagent.service import create
from aceagent.store import ROOT, Store
from scripts.random_cases import choose_seed, generate
from tests.test_cycle import Mock

CRASH_WORKER = """
import os,sys
from aceagent.store import Store
from aceagent.service import run
from aceagent.llm import Model
from tools.solvers import ode

store=Store(os.environ['ACE_WORKSPACE'])
key=sys.argv[1]
endpoint,name=store.read(key)['provider']
original=ode.solve_ivp
def interrupt(fun,*args,**kwargs):
    if store.read(key)["pending"]["id"]=="T002":
        def crash(t,y):
            fun(t,y)
            os._exit(29)
        return original(crash,*args,**kwargs)
    return original(fun,*args,**kwargs)
ode.solve_ivp=interrupt
run(store,key,Model(endpoint,name,os.environ['ACE_SESSION']))
"""


def abrupt_restart(store, model, task, plan, budget, env, command):
    key = create(store, model, task, plan, budget)
    proc = subprocess.run(
        [sys.executable, "-c", CRASH_WORKER, key],
        cwd=ROOT,
        env=env,
        timeout=90,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert proc.returncode == 29
    before = store.read(key)
    assert before["pending"]["id"] == "T002" and len(before["observations"]) == 1
    file = store.folder(key) / "T001.npz"
    saved = file.stat().st_mtime_ns, file.read_bytes()
    subprocess.run(
        [*command[:-1], key],
        env={**env, "ACE_RECOVERY": "retry:T002"},
        timeout=90,
        check=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    s = store.read(key)
    assert s["status"] == "模型评估完成", s["events"][-3:]
    assert saved == (file.stat().st_mtime_ns, file.read_bytes())
    obs = s["observations"]
    assert len(obs) == len({o["trial"]["id"] for o in obs}) == 5
    assert obs[1]["status"] == "interrupted" and obs[2]["trial"]["parent"] == "T002"
    assert all(o["trial"]["refs"] == ["T001", "T004"] for o in obs[3:])
    print("crash → retry", s["status"], "T001 unchanged, T002 interrupted, T004 replaced it")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ctx = json.loads(payload["messages"][1]["content"])
        if "task" in ctx and "memory" not in ctx:
            ans = self.server.case.plan.model_dump(exclude={"rhs", "bounds"})
            ans["first"]["points"] = [{}]
        else:
            ans = self.server.stub.ask("", ctx)
            if "batch" in ans:
                p = self.server.case.plan
                ans["batch"].update(methods=p.methods[1:], points=[{}])
        reply = json.dumps({"choices": [{"message": {"content": json.dumps(ans)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def check(exe=None):
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.stub = Mock()
    seed = choose_seed(os.environ.get("ACE_TEST_SEED"))
    httpd.case = random.Random(seed).choice(list(generate(seed)))
    print("seed", seed, httpd.case.family, httpd.case.task.equations)
    Thread(target=httpd.serve_forever, daemon=True).start()
    model = Model(f"http://127.0.0.1:{httpd.server_port}", "local-simulation", "mock-session-value")
    path = ROOT / ".pytest_cache"
    path.mkdir(exist_ok=True)
    try:
        with tempfile.TemporaryDirectory(dir=path) as tmp:
            store = Store(tmp)
            task = httpd.case.task
            budget = Budget()
            p = propose(model, task, budget)
            k = create(store, model, task, p, budget)
            env = {**os.environ, "ACE_WORKSPACE": tmp, "ACE_SESSION": model.key}
            cmd = ([exe] if exe else [sys.executable, str(ROOT / "main.py")]) + ["--worker", k]
            flag = store.folder(k) / "pause"
            flag.touch()
            for result in ["已暂停", "模型评估完成"]:
                subprocess.run(
                    cmd,
                    env=env,
                    timeout=90,
                    check=True,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                s = store.read(k)
                print("worker", s["status"], len(s["observations"]), flush=True)
                assert s["status"] == result, s["events"][-2:]
                flag.unlink(missing_ok=True)
            assert len(s["observations"]) == 4
            assert httpd.stub.ctx[1]["memory"]["last_assessment"]["summary"] == "基线"
            assert model.key not in json.dumps(s)
            assert (store.folder(k) / "T004.npz").exists()
            httpd.stub = Mock()
            abrupt_restart(store, model, task, p, budget, env, cmd)
            # 同一随机任务再走一遍完整的 Qt 入口与真实的 Python 子进程。
            from scripts.live import check as check_gui

            httpd.stub = Mock()
            check_gui(model, seed, Store(store.root / "gui"))
    finally:
        httpd.shutdown()
        httpd.server_close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe")
    check(parser.parse_args().exe)
