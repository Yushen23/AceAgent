"""新增实验类型或同类工具在这里显式登记，桌面端和独立 worker 使用相同目录。"""

from aceagent.research import exploration

from . import ivp, mesh
from .registry import Missing, Registry, disabled_at

DOMAINS = {mod.NAME: mod for mod in (ivp, mesh, exploration)}


def domain(key):
    if key not in DOMAINS:
        raise Missing("缺少实验扩展 " + str(key))
    return DOMAINS[key]


def for_plan(plan):
    return domain(getattr(plan, "domain", "ivp"))


def registry(disabled=()):
    r = Registry(disabled)
    for mod in DOMAINS.values():
        mod.register(r)
    return r


def installed(root):
    return registry(disabled_at(root))
