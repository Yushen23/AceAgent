import numpy as np


def compare(candidate, reference):
    t, y = candidate
    grid, z = reference
    if not np.array_equal(t, grid) or y.shape != z.shape:
        raise ValueError("比较对象的时间网格或状态维数不同")
    with np.errstate(over="ignore", invalid="ignore"):
        error = np.abs(y - z) / (1 + np.abs(z))
    if not np.all(np.isfinite(error)):
        raise ValueError("误差指标无效")
    return error.max(axis=0)


def assess(plan, obs, arrays, refs):
    if obs.status != "complete":
        return
    if obs.trial.role == "reference":
        obs.verdict = "reference"
        if refs:
            gap = float(compare(arrays, refs[0]).max())
            obs.metrics["reference_gap"] = gap
            if gap > plan.target / 10:
                obs.verdict = "invalid"
                obs.message = "两条参考轨迹分歧超过目标的十分之一，停止该点的比较"
        return
    if len(refs) != 2:
        raise ValueError("缺少有效参考对")
    errors = compare(arrays, refs[0])
    peak = int(errors.argmax())
    obs.metrics.update(
        error=float(errors[peak]),
        endpoint=float(errors[-1]),
        peak_t=float(arrays[0][peak]),
        outside=int((errors > plan.target).sum()),
    )
    obs.verdict = "pass" if errors[peak] <= plan.target else "miss"
