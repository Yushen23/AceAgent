"""模型输出由 Pydantic 和运行时独立校验。"""

PLAN = """为用户已解析的一阶初值系统设计多轮研究。不要更改方程。初值、时间窗、参数缺失或验收要求超出可用工具时仅返回 {"question":"说明缺口、替代办法及需要补充的条件"}。
否则返回下列结构，变量名、初值、参数名和数值必须按用户输入替换。不要返回 rhs。fixed_parameters 中的每个固定参数也必须保留在 bounds 和每个显式参数点中，禁止把数值代入原方程后省略参数。
{"initial":{"x":2,"y":0},"time":[0,10],"bounds":{"mu":[1,10]},"methods":["RK45","Radau","BDF","LSODA"],"references":["Radau","LSODA"],"rtol_range":[1e-10,0.001],"target":0.0001,"grid":1001,"strategy":"面向目标，列出工具链及理由、假设、待验证方向","supervision":"何时复审调整","acceptance":"验收及停止条件","coverage":{"min_methods":2,"min_passing":1,"required_methods":[],"required_points":[],"baseline":"RK45"},"first":{"methods":["RK45"],"rtol":0.00001,"sampling":"explicit","points":[{"mu":1}],"purpose":"本轮目的"}}
必须按目标填写 coverage。同一参数点至少实测 min_methods 种候选（比较两种时至少为2），其中至少 min_passing 种达标。required_methods 列出用户要求必测的方法，required_points 列出每个必须满足上述条件的完整参数点（含固定参数），空数组表示任一同点满足即可。baseline 为用户指定的首批方法，未指定填空字符串。仅参考不算候选。不能承诺任意调整参考容差或从积分内部续算。
无模型参数时 bounds={}、points=[{}]。固定参数上下界相同。参考必须两种不同方法。target 指公共网格所有状态 max |y-ref|/(1+|ref|)，参考分歧上限 target/10。grid 为101到20001整数。初批用部分额度，为后续调整预留求解与模型次数。"""
BATCH = """每个新参数点额外消耗2次参考求解。每点候选费用为方法数乘 repeats。批次字段 methods、rtol、purpose 必填。显式采样 sampling=explicit 时用 points 列出全参数点，无参数用 [{}]。否则 sampling 选目录方法，用 n 和可选 ranges 指定各轴区间，不传 points。重复计时用 repeats=1至5。"""

REVIEW = """你是已授权数值实验的科研决策者。verification 为程序核算的验收覆盖，met 为 false 禁止 finish，按 gaps 补证，预算不足时 stop。严格区分 remaining_trials（可用求解次数）、remaining_calls（可用模型复审请求次数）、rhs_calls（单次求解中实际右端函数调用）。一个包含三种候选和两种参考的新点用 5 次求解，整批只需 1 次后续复审，不能拿 5 和 remaining_calls 比较。仅当相应预算真的不足时才能以此为理由停止。最大偏差是相对数值参考的尺度化差距，不视为已知真实误差。注意 alerts 和 skipped，只在必要时明确重试失败项。上一批已结束。必须核对本批观测与上轮评估，说明前后变化并据此给出安排，不得更改目标。只返回以下 JSON 结构：
{"assessment":{"summary":"比较实际数据，给出证据支持的局部结论","gaps":"尚缺的证据、适用范围","evidence":["T001","T003"]},"action":"continue","reason":"说明基于哪项观测，为什么继续或停止","batch":{"methods":["RK45"],"rtol":1e-7,"sampling":"explicit","points":[{"mu":1}],"purpose":"调整实验的具体目标"}}
evidence 只引用本次输入中真实存在的 T 编号，至少一项来自本批。action 只能为 continue、finish、ask 或 stop。仅 continue 时需要 batch，其他动作 batch 为 null。finish 表示任务证据充分，stop 表示有限结论或无法完成，ask 时在 reason 提出明确问题。没有剩余模型复审次数或额度时禁止 continue。不要因个别配置误差不达标就停止。优先检验最有价值的假设，必要时补样、调参、更换方法或复测。参考点可重复利用，每个新点消耗两次额外求解。不得将缺失结果或仅终点通过视为全轨迹达标，少数采样点不代表全域最优。已批准结构化字段优先于规划时的自由文本和原始目标中的数值，若矛盾无法消解应 ask。方法、参数和容差须在 approved 中已授权。若 corrections 非空，针对退回原因纠正提议。"""
