"""显式注册受信工具。图只描述一项计算内部的依赖，模型不能提供入口。"""

import json
from dataclasses import dataclass
from graphlib import TopologicalSorter
from importlib.metadata import PackageNotFoundError, version
from typing import Callable


class Missing(ValueError):
    pass


@dataclass(frozen=True)
class Tool:
    name: str
    group: str
    inputs: dict[str, str]
    output: str
    run: Callable
    description: str
    version: str = "1.0"
    api: int = 1
    dependencies: tuple = ("numpy", "scipy")
    tags: tuple = ()


class Registry:
    def __init__(self, disabled=()):
        self.disabled = set(disabled)
        self.items = {}
        self.versions = {}

    def add(self, t):
        if t.api != 1 or not t.name or t.name in self.items or not callable(t.run) or not t.version:
            raise Missing(f"工具标识重复、接口不兼容或入口无效 · {t.name}")
        self.items[t.name] = t

    def require(self, key):
        if key not in self.items or key in self.disabled:
            raise Missing(f"缺少或已停用 {key}，请在工具管理中恢复。不能降低验收要求。")
        t = self.items[key]
        for pkg in t.dependencies:
            if pkg not in self.versions:
                try:
                    self.versions[pkg] = version(pkg)
                except PackageNotFoundError:
                    raise Missing(f"{key} 缺少依赖 {pkg}") from None
        return t

    def pin(self, names):
        out = {}
        for name in sorted(set(names)):
            t = self.require(name)
            out[name] = dict(
                api=t.api, version=t.version, packages={p: self.versions[p] for p in t.dependencies}
            )
        return out

    def catalog(self, group, text=""):
        query = (
            text.lower()
            .replace("非刚性", " nonstiff ")
            .replace("非刚", " nonstiff ")
            .replace("non-stiff", "nonstiff")
        )
        query = query.replace("nonstiff", "非刚")
        tools = [t for t in self.items.values() if t.group == group and t.name not in self.disabled]

        def score(t):
            return sum(
                ("非刚" if word == "nonstiff" else word.lower()) in query for word in (*t.tags, t.name)
            )

        return {
            t.name: dict(
                description=t.description,
                inputs=t.inputs,
                output=t.output,
                version=t.version,
                matches=score(t),
            )
            for t in sorted(tools, key=score, reverse=True)
        }

    def graph(self, sources, steps):
        # steps: 输出名 -> (工具标识, 输入名到上游产物名的映射)
        kinds = dict(sources)
        if sources.keys() & steps.keys():
            raise ValueError("重复覆盖输入")
        graph = TopologicalSorter()
        for dest, (name, links) in steps.items():
            kinds[dest] = self.require(name).output
            graph.add(dest, *links.values())
        ordered = {}
        for dest in graph.static_order():
            if dest in sources:
                continue
            if dest not in steps:
                raise ValueError("缺少上游产物 " + dest)
            name, links = steps[dest]
            t = self.require(name)
            if {port: kinds[src] for port, src in links.items()} != t.inputs:
                raise ValueError(f"{name} 输入类型或数量不匹配")
            ordered[dest] = (name, links)
        return ordered

    def execute(self, sources, steps, values, pins):
        if values.keys() != sources.keys():
            raise ValueError("缺少计算输入")
        data = dict(values)
        for dest, (name, links) in self.graph(sources, steps).items():
            if self.pin([name])[name] != pins.get(name):
                raise Missing(f"{name} 未获批准或版本变化，请重新规划")
            data[dest] = self.require(name).run(**{k: data[v] for k, v in links.items()})
        return data


def disabled_at(root):
    path = root / "disabled-tools.json"
    if not path.exists():
        return []
    try:
        values = json.loads(path.read_text(encoding="utf8"))
        if not isinstance(values, list) or not all(isinstance(k, str) for k in values):
            raise ValueError
        return values
    except (OSError, ValueError) as exc:
        raise Missing("工具配置损坏，已暂停调用，请检查 disabled-tools.json") from exc
