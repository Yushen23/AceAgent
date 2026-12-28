# AceAgent · 自主计算实验智能体

输入方程和研究目标，核对模型提出的实验方案，观察它如何根据实测结果设计下一批计算。当前支持初值算法比较、一维线性边值网格收敛，以及初值、边值和内置库存模型的单参数探索。

[运行桌面版 0.4.0](dist/AceAgent/AceAgent.exe) · [运行源码版 0.4.1](start.cmd) · [快速上手](docs/快速上手.md)

## 第一次使用

输入方程、已知条件和研究目标后，程序会自动识别模型与研究任务。以库存探索为例，研究报告可查看预测差和下一批选点依据。[查看完整报告](examples/explore04/report.html)

新任务需在“LLM API 设置”中配置兼容 Chat Completions 的服务。密钥仅在当前会话使用。模型会收到任务、方案和计算摘要，请选用可信服务。内置示例保留在源码和测试数据中，不作为新建任务入口。

## 项目导航

| 目的 | 入口 |
|---|---|
| 了解支持范围 | [产品边界](docs/PRODUCT.md) |
| 接续开发 | [协作规范](AGENTS.md) · [当前交接](docs/STATUS.md) |
| 读代码、扩展工具 | [现有架构](docs/ARCHITECTURE.md) · [开发者参考](docs/开发者参考.md) |
| 查看决策和计划 | [决策依据](docs/DECISIONS.md) · [路线图](docs/ROADMAP.md) · [待办](docs/BACKLOG.md) |

源码版数据在 `workspace`，桌面版数据在 `dist/AceAgent/workspace`。移动桌面程序时保留整个 `dist/AceAgent` 目录。旧版备份保存在本地 `old` 目录。
