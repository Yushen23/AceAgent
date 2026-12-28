# 现有架构与验证入口

## 按改动定位代码

| 要改变什么 | 先看哪里 | 负责什么 |
|---|---|---|
| 计算模型 | [模型目录](../aceagent/models/)、[输入解析](../aceagent/models/inputs.py) | 模型定义、把一个参数点展开成若干次计算、模型专属核验 |
| 研究任务 | [比较](../aceagent/research/comparison.py)、[收敛](../aceagent/research/convergence.py)、[探索](../aceagent/research/exploration.py) | 批次、复审输入、验收与停止 |
| 工具能力 | [能力声明](../aceagent/core/capabilities.py)、[注册表](../aceagent/core/registry.py)、[指标](../aceagent/core/metrics.py)、[数值实现](../tools/) | 兼容性、启停、输入输出、版本与计算 |
| 新增插件 | [注册入口](../aceagent/extensions/__init__.py)、[模板](../examples/positive_banded.py) | 可信 Python 代码显式登记，保留旧协议导入 |
| 交互与交付 | [界面](../aceagent/ui/)、[报告](../aceagent/report.py)、[存储](../aceagent/store.py) | 方案编辑、监督、报告、SQLite 记录和数组 |

## 一批实验如何变成下一批

1. [规划器](../aceagent/agent/planner.py)先检查输入与能力组合，再调用 [LLM](../aceagent/llm.py)。[服务层](../aceagent/service.py)验证批准内容和预算，锁定工具版本，保存首批队列。
2. [独立进程](../aceagent/runtime/worker.py)通过 [main.py](../main.py) 进入服务层。[调度器](../aceagent/runtime/scheduler.py)检查依赖、执行、记录观测和异常。[恢复逻辑](../aceagent/runtime/recovery.py)处理在途尝试。
3. [Agent.evaluate](../aceagent/agent/agent.py)合并任务上下文、上轮预期、本批事实和工具授权。模型提交评估与动作。程序校验证据、验收条件和新批次，继续或停止。
4. 初值比较使用 [memory.py](../aceagent/agent/memory.py) 重建摘要，边值和探索各自构造复审输入。当前存在观测在多个字段重复出现的可能，0.5 先测量这部分开销。

## 与长期设计的对齐

当前系统对应问题、任务、方法、策略、指标和证据六个概念。模型目录描述问题，研究目录描述任务，计划和工具描述方法与策略，指标和验收协议描述证据。这个映射优先通过现有接口扩展，不为概念名称重复建立平行系统。

运行过程分为两层。调度器和数值工具组成内层计算循环，负责执行、监控和确定性核验。Agent 复审组成外层决策循环，负责规划、异常分析、下一批设计和结果解释。模型请求采用事件驱动方式，发生规划、批次完成、异常或预算边界时才请求复审，不参与每次数值迭代。

当前的动态调整粒度是计算尝试和实验批次。求解器内部尚未提供通用的中途切换接口，因此不能把当前实现描述为任意时刻的实时方法切换。方法和参数锁定仍由批准方案与程序校验共同保护。

新记录用 model_kind、study、tools 表达三项选择。domain 仍决定协议分派。格式 1 至 3 走旧记录读取路径。更改持久化字段时测试旧档案，勿重写历史样本。扩展细节见[开发者参考](开发者参考.md)。

## 验证范围

在项目根目录用 PowerShell 运行。以下是按风险选择的入口。

| 改动 | 建议验证 |
|---|---|
| 文档、版本和交接 | `.\venv\Scripts\python.exe -m scripts.check_handoff` |
| 单一模块 | `.\venv\Scripts\python.exe -m pytest -q tests/test_exploration.py`，按改动换成对应测试 |
| 调度、协议或跨模块功能 | `.\venv\Scripts\python.exe -m pytest -q`，含随机界面题和历史回归 |
| 模型决策质量 | 使用获准的合成任务和测试额度运行 [真实模型脚本](../scripts/live_explore.py)，核对决策与数值证据。涉及外部请求和费用 |
| 发布桌面版 | 独立目录[打包](../scripts/build.ps1)，检查 smoke test、[进程恢复](../scripts/worker_check.py)及[随机探索](../scripts/worker_explore.py)，保留原工作区 |

单元测试中的模型替身用于复现分支。模拟服务与旧档案不能证明当前在线模型的判断质量。
