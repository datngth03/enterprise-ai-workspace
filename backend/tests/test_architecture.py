"""Module boundaries from ARCHITECTURE.md, section 3. Python itself does not enforce them."""

import ast
from collections.abc import Iterator
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"

MAY_USE = {
    "auditing": set(),
    "organization": set(),
    "ai_gateway": set(),
    "identity": {"organization", "auditing"},
    "documents": {"organization", "auditing", "ai_gateway"},
    "rag": {"documents", "ai_gateway", "auditing"},
}
PUBLIC = {"service", "contracts"}  # what one module may import from another
AI_LIBRARIES = {"httpx", "httpx2", "anthropic", "voyageai"}


def imports(folder: Path) -> Iterator[tuple[str, str]]:
    """(file, full name of what it imports)"""
    for path in folder.rglob("*.py"):
        file = path.relative_to(APP).as_posix()
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                yield from ((file, alias.name) for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, f"{file}: use absolute imports, this test reads them"
                yield from ((file, f"{node.module}.{alias.name}") for alias in node.names)


def test_core_knows_no_module() -> None:
    assert [item for item in imports(APP / "core") if item[1].startswith("app.modules")] == []


def test_modules_use_each_other_only_as_planned() -> None:
    folders = {path.name for path in (APP / "modules").iterdir() if (path / "__init__.py").exists()}
    assert folders == MAY_USE.keys()

    wrong = []
    for owner, allowed in MAY_USE.items():
        for file, name in imports(APP / "modules" / owner):
            if not name.startswith("app.modules."):
                continue
            _, _, target, *rest = name.split(".")
            if target != owner and (target not in allowed or not rest or rest[0] not in PUBLIC):
                wrong.append((file, name))
    assert wrong == []


def test_only_the_gateway_talks_to_ai_providers() -> None:
    users = {file for file, name in imports(APP) if name.split(".")[0] in AI_LIBRARIES}

    assert users
    assert all(file.startswith("modules/ai_gateway/providers/") for file in users)
