"""桌面版为每个研究任务启动独立进程，凭据只在进程环境中短暂传递。"""

import os
import subprocess
import sys

from aceagent.store import ROOT


def start(store, key, model, answer="", recovery="", *, reference_ids=()):
    env = os.environ.copy()
    env["ACE_SESSION"] = model.key
    env["ACE_RECOVERY"] = recovery
    env["ACE_ANSWER"] = answer
    env["ACE_WORKSPACE"] = str(store.root)
    env["ACE_REFERENCE_IDS"] = ",".join(reference_ids)
    cmd = [sys.executable]
    if not getattr(sys, "frozen", False):
        cmd.append(str(ROOT / "main.py"))
    with (store.folder(key) / "worker.log").open("ab") as f:
        return subprocess.Popen(
            [*cmd, "--worker", key],
            cwd=ROOT,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=f,
            stderr=f,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
