"""Refresh the source distribution's notices after npm run build and uv sync."""

import re
import tomllib
from importlib.metadata import distribution
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NOTICES = "THIRD_PARTY_NOTICES.txt"


def main():
    frontend = (ROOT / "dist" / NOTICES).read_text(encoding="utf-8")
    sections = [
        "Agent Pocket — Third-party notices",
        (
            "The robot in src/AgentIcon.ts adapts Lucide's Bot icon. The Lucide "
            "and Feather notices are included below. Code highlighting uses the "
            "GitHub theme supplied by highlight.js."
        ),
        frontend.strip(),
        "# Server dependencies (installed separately)",
    ]
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    for requirement in project["project"]["dependencies"]:
        name = re.match(r"[\w.-]+", requirement)[0]
        package = distribution(name)
        licenses = [
            file.read_text(encoding="utf-8").strip()
            for file in package.files
            if ".dist-info/licenses/" in str(file) and file.name.startswith("LICENSE")
        ]
        if not licenses:
            raise ValueError(f"Missing license for {name}")
        sections.append(f"## {package.name} - {package.version}")
        sections.extend(licenses)
    (ROOT / NOTICES).write_text("\n\n".join(sections) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
