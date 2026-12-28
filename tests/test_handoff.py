from aceagent import __version__
from scripts.check_handoff import PAGES, ROOT, check


def test_project_handoff():
    assert check(ROOT) == []


def test_invalid_handoff(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "pyproject.toml").write_text(f'[project]\nversion="{__version__}"', encoding="utf8")
    for name in PAGES:
        if name != "docs/DECISIONS.md":
            (tmp_path / name).write_text("# 示例", encoding="utf8")
    (tmp_path / "docs/STATUS.md").write_text("源码版本 `outdated` [失效](missing.md)", encoding="utf8")
    (tmp_path / "docs/BACKLOG.md").write_text("", encoding="utf8")
    errors = check(tmp_path)
    assert len(errors) == 4
    for expected in ("源码版本", "missing.md", "缺少 docs/DECISIONS.md", "BACKLOG.md 为空"):
        assert any(expected in error for error in errors)
