"""随机改变三类算例，使用本机模型夹具和正式发布程序逐批执行。"""

import argparse
import json
import math
import os
import random
import secrets
import subprocess
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from aceagent.agent.planner import propose
from aceagent.contracts import Budget
from aceagent.llm import Model
from aceagent.service import create
from aceagent.store import Store
from tests.test_exploration import CASES, Stub


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ctx = json.loads(payload["messages"][1]["content"])
        data = self.server.model.ask("", ctx)
        answer = json.dumps({"choices": [{"message": {"content": json.dumps(data)}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(answer)))
        self.end_headers()
        self.wfile.write(answer)


def verify(exe, seed):
    print("seed", seed, flush=True)
    rng = random.Random(seed)
    initial, source, decay = rng.randint(11, 38) / 10, rng.randint(2, 8), rng.randint(1, 4)
    demand = [rng.randint(1, 12) for _ in range(14)]
    tasks = dict(
        ivp=dict(equations=f"y'=-k*y+{decay}", conditions=f"y(0)={initial}, t=[0,1], k=[1,9]"),
        bvp_1d=dict(equations=f"-u'' + k*u = {source}*sin(pi*x)"),
        inventory=dict(conditions=f"demand={demand}, k=[1,9]"),
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as srv, tempfile.TemporaryDirectory() as tmp:
        st = Store(tmp)
        model = Model(f"http://127.0.0.1:{srv.server_port}", "test", "mock-session")
        Thread(target=srv.serve_forever, daemon=True).start()
        try:
            for kind, updates in tasks.items():
                srv.model = Stub()
                task = CASES[kind].model_copy(update=updates)
                p = propose(model, task, Budget())
                key = create(st, model, task, p, Budget())
                env = {**os.environ, "ACE_SESSION": model.key, "ACE_WORKSPACE": tmp}
                subprocess.run(
                    [str(exe.resolve()), "--worker", key],
                    env=env,
                    timeout=80,
                    check=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
                s = st.read(key)
                assert s["status"] == "模型评估完成", s["events"][-3:]
                rows = s["reviews"][-1]["verification"]["rows"]
                assert len(rows) == 5 and len(s["reviews"]) == 2
                for row in rows:
                    k = row["parameter"]
                    truth = {
                        "ivp": decay / k + (initial - decay / k) * math.exp(-k),
                        "bvp_1d": source / (math.pi**2 + k),
                        "inventory": max(sum(demand[:i]) - i * k for i in range(len(demand) + 1)),
                    }[kind]
                    assert abs(row["value"] - truth) < (1e-4 if kind == "bvp_1d" else 1e-6)
                print(kind, len(rows), len(s["observations"]), flush=True)
        finally:
            srv.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, default=Path("dist/AceAgent/AceAgent.exe"))
    parser.add_argument("--seed", type=int, default=secrets.randbits(32))
    args = parser.parse_args()
    verify(args.exe, args.seed)
