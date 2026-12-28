from time import perf_counter

import numpy as np
from scipy.integrate import solve_ivp

from aceagent.contracts import Observation
from tools.models.ode import system


class Exhausted(Exception):
    pass


def solve(plan, trial, cap, check, progress=None):
    start = perf_counter()
    count = 0

    def result(status, message="", **kw):
        return Observation(
            trial=trial,
            status=status,
            message=message,
            calls=count,
            elapsed=perf_counter() - start,
            **kw,
        )

    try:
        fun, initial = system(plan, trial.point)

        def rhs(t, y):
            nonlocal count
            if count >= cap:
                raise Exhausted
            if count % 64 == 0:
                if progress is not None:
                    progress(count, t)
                check()
            count += 1
            return fun(t, y)

        times = np.linspace(*plan.time, plan.grid)
        s = solve_ivp(
            rhs,
            plan.time,
            initial,
            method=trial.method,
            t_eval=times,
            rtol=trial.rtol,
            atol=trial.rtol * 1e-3,
        )
        if not s.success:
            raise ValueError(s.message)
        if (
            not np.array_equal(s.t, times)
            or s.y.shape != (len(initial), plan.grid)
            or not np.isfinite(s.y).all()
            or not np.allclose(s.y[:, 0], initial, rtol=1e-12, atol=1e-14)
        ):
            raise ValueError("网格、初值或轨迹无效")
        return result("complete", metrics=dict(nlu=s.nlu, nfev=s.nfev)), (s.t, s.y)
    except Exhausted:
        return result("cap", "达到单次右端调用上限"), None
    except (ValueError, ArithmeticError, RuntimeError) as e:
        return result("failed", str(e)[:220]), None
