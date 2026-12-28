"""开发模板。只对已确认正定的对称三对角矩阵使用。"""

import numpy as np
from scipy.linalg import solveh_banded

from aceagent.extensions.registry import Tool


def positive(system):
    diagonal, off_diagonal, rhs, left, right = system
    ab = np.zeros((2, len(diagonal)))
    ab[1] = diagonal
    ab[0, 1:] = off_diagonal
    return np.r_[left, solveh_banded(ab, rhs), right]


def register(registry):
    registry.add(
        Tool(
            "positive_banded",
            "bvp_1d",
            {"system": "matrix"},
            "nodes",
            positive,
            "正定对称带状解法",
            version="1.0",
            tags=("正定", "对称"),
        )
    )
