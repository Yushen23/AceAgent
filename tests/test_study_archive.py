"""保留真实模型的回归证据，和每次运行的新题一起检查。"""

import json

from aceagent.store import ROOT
from scripts.study_check import verify


def test_study_archive():
    folder = ROOT / "tests" / "fixtures" / "study-0.1.1"
    rows = verify(folder)
    archived = json.loads((folder / "audit.json").read_text(encoding="utf8"))
    assert rows.keys() == archived.keys()
    for key, row in rows.items():
        assert row["verdict"] == archived[key]["verdict"]
        assert row["rhs"] == archived[key]["rhs"]
        assert row["nfev"] == archived[key]["nfev"]
    assert rows["T003"]["verdict"] == "miss"
    assert rows["T006"]["rhs"] == 517 and rows["T006"]["nfev"] == 498
