from aceagent.contracts import ResearchTask

EXAMPLES = {
    "探索 · 初值响应": ResearchTask(
        model_kind="ivp",
        study="exploration",
        equations="y'=-k*y",
        conditions="y(0)=1.6, t=[0,1], k=[1,9]",
        objective="探索 k 对终点 y(1) 的影响。首批取 1、5、9，再按实测追加两个点，至少五个有效点，逐点核对预期。",
    ),
    "探索 · 边值响应": ResearchTask(
        model_kind="bvp_1d",
        study="exploration",
        equations="-u'' + k*u = 4*sin(pi*x)",
        conditions="u(0)=0, u(1)=0, k=[1,9]",
        objective="探索 k 对中点 u(0.5) 的影响。首批 1、5、9，再追加两个点，至少五个有效点。最细 256 个区间，估计门槛 1e-4。",
    ),
    "探索 · Python 库存": ResearchTask(
        model_kind="inventory",
        study="exploration",
        equations="inventory",
        conditions="demand=[3,8,3,8,8,9,6,8], k=[1,9]",
        objective="研究每天补货量 k 对累计缺货量的影响，首批 1、5、9，再追加两个点核对预测，共至少五个有效点。",
    ),
    "边值 · 网格加密": ResearchTask(
        equations="-u'' + (1+2*x)*u = (3*pi)^2*sin(3*pi*x)+x*(1-x)",
        conditions="u(0)=0, u(1)=0",
        objective="从 16 个区间开始，找出倍增序列中首个满足节点偏差估计 ≤ 2e-4 的网格。首次达标停止。",
    ),
    "非线性振子": ResearchTask(
        equations="dx/dt = y\ndy/dt = mu*(1-x^2)*y-x",
        conditions="x(0)=2, y(0)=0, t∈[0,30], mu∈[1,100]",
        objective="比较 RK45、Radau、LSODA 在不同 mu 下的达标耗时。全轨迹尺度化偏差目标 1e-4。先做少量试算，再针对超标配置调参或追加复测。",
    ),
    "阻尼振子": ResearchTask(
        equations="du/dt = v\ndv/dt = -u-c*v",
        conditions="u(0)=1, v(0)=0, t∈[0,15], c∈[0.1,1]",
        objective="研究不同阻尼参数下 RK45 与 BDF 达到 1e-5 全轨迹偏差所需的计算成本，先在 c=0.1 试算，再根据结果追加实验。",
    ),
    "一阶衰减": ResearchTask(
        equations="dz/dt = -a*z",
        conditions="z(0)=1, t∈[0,5], a∈[0.2,12]",
        objective="寻找 RK45 与 LSODA 在指定参数区间内满足全轨迹尺度化偏差 1e-5 的配置。",
    ),
}
