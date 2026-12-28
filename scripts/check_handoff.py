"""检查开发交接中的本地文件、链接与源码版本。只读，不加载桌面应用。"""

import re
import tomllib
from pathlib import Path
from urllib.parse import unquote, urlsplit

from aceagent import __version__

ROOT = Path(__file__).resolve().parents[1]
PAGES = (
    "AGENTS.md",
    "docs/STATUS.md",
    "docs/PRODUCT.md",
    "docs/ARCHITECTURE.md",
    "docs/DECISIONS.md",
    "docs/ROADMAP.md",
    "docs/BACKLOG.md",
)


def check(root: Path) -> list[str]:
    errors = []
    version = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf8"))["project"]["version"]
    if version != __version__:
        errors.append(f"pyproject.toml {version} 与 aceagent {__version__} 不一致")
    for name in PAGES:
        page = root / name
        if not page.is_file():
            errors.append(f"缺少 {name}")
            continue
        text = page.read_text(encoding="utf8")
        if not text.strip():
            errors.append(f"{name} 为空")
        if name == "docs/STATUS.md" and f"源码版本 `{version}`" not in text:
            errors.append(f"{name} 的源码版本应为 {version}")
        for link in re.findall(r"\]\(([^)\n]+)\)", text):
            url = urlsplit(link)
            if url.scheme or url.netloc or not url.path:
                continue
            target = (page.parent / unquote(url.path)).resolve()
            if not target.is_relative_to(root) or not target.exists():
                errors.append(f"{name} 的本地链接无效 {link}")
    return errors


if __name__ == "__main__":
    problems = check(ROOT)
    if problems:
        raise SystemExit("\n".join(problems))
    print(f"AceAgent {__version__} · {len(PAGES)} 份交接文件、本地链接和源码版本检查通过")
