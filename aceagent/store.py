"""每个任务用一个原子状态快照，数组单独持久化。"""

import json
import os
import re
import sqlite3
import sys
import uuid
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path

import numpy as np

ROOT = (
    Path(sys.executable).parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[1]
)
REPLAYS = {"demo": "real", "study02": "study02", "mesh03": "mesh03", "explore04": "explore04"}


class Store:
    def __init__(self, root=None):
        self.root = Path(root or ROOT / "workspace").resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.db = self.root / "aceagent.db"
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, data TEXT NOT NULL)")
            c.commit()

    def folder(self, key):
        if key in REPLAYS:
            return ROOT / "examples" / REPLAYS[key]
        if not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[a-f0-9]{6}", key):
            raise ValueError("未知任务编号")
        return self.root / "experiments" / key

    def create_id(self):
        key = datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:6]
        self.folder(key).mkdir(parents=True)
        return key

    def save(self, state):
        data = json.dumps(state, ensure_ascii=False, allow_nan=False)
        with closing(sqlite3.connect(self.db)) as c:
            c.execute("INSERT OR REPLACE INTO runs VALUES(?,?)", (state["id"], data))
            c.commit()

    def read(self, key):
        if key in REPLAYS:
            return json.loads((self.folder(key) / "record.json").read_text(encoding="utf8"))
        with closing(sqlite3.connect(self.db)) as c:
            row = c.execute("SELECT data FROM runs WHERE id=?", (key,)).fetchone()
        if not row:
            raise ValueError("找不到实验")
        return json.loads(row[0])

    def history(self):
        with closing(sqlite3.connect(self.db)) as c:
            return c.execute(
                "SELECT id, json_extract(data,'$.status'),json_extract(data,'$.task.objective') FROM runs ORDER BY id DESC LIMIT 200"
            ).fetchall()

    def save_arrays(self, key, ident, arrays):
        name = ident + ".npz"
        path = self.folder(key) / name
        tmp = path.with_suffix(".tmp")
        with tmp.open("wb") as f:
            np.savez_compressed(f, t=arrays[0], y=arrays[1])
        os.replace(tmp, path)
        return name

    def append_context_profile(self, key, profile):
        """保存不含上下文正文的复审上下文测量。"""

        path = self.folder(key) / "context-profile.json"
        rows = []
        if path.exists():
            rows = json.loads(path.read_text(encoding="utf8"))
            if not isinstance(rows, list):
                raise ValueError("上下文测量档案格式无效")
        rows.append(profile)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, allow_nan=False), encoding="utf8")
        os.replace(tmp, path)

    def save_memory_summary(self, key, summary):
        """保存单个实验的结构化摘要，不覆盖原始状态记录。"""

        path = self.folder(key) / "memory-summary.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(summary, ensure_ascii=False, allow_nan=False), encoding="utf8")
        os.replace(tmp, path)

    def fingerprint(self, key, ident):
        import hashlib

        if not re.fullmatch("T[0-9]{3,6}", ident):
            raise ValueError("无效数据编号")
        with (self.folder(key) / (ident + ".npz")).open("rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()

    def arrays(self, key, ident):
        if not re.fullmatch("T[0-9]{3,6}", ident):
            raise ValueError("无效数据编号")
        with np.load(self.folder(key) / (ident + ".npz"), allow_pickle=False) as data:
            return data["t"], data["y"]


@contextmanager
def lease(folder):
    with (folder / "run.lock").open("a+b") as f:
        f.seek(0)
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def active(folder):
    try:
        with lease(folder):
            return False
    except OSError:
        return True
