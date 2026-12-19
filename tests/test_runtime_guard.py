"""The fill path must never reach the model.

Approved mappings are applied by ``formpilot.fill`` with zero API calls. These
tests walk the static import graph from that package and fail if it can reach
the Anthropic SDK, the compiler, or the runtime (call-Claude-per-fill) mode.
Milestone 5 adds a second test that runs a real fill with the client patched
to raise.
"""

from __future__ import annotations

import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FORBIDDEN = ("anthropic", "formpilot.compile", "formpilot.runtime")


def reachable_imports(package: str, root: Path = ROOT) -> dict[str, str]:
    """Map every module reachable from ``package`` to the module that imported it.

    Follows ``formpilot.*`` imports transitively; records third-party imports
    without following them.
    """
    seen: dict[str, str] = {}
    queue = [(m, package) for m in _package_modules(package, root)]
    while queue:
        module, parent = queue.pop()
        if module in seen:
            continue
        seen[module] = parent
        path = _module_path(module, root)
        if path is None:
            continue  # third-party or missing: recorded, not followed
        for imported in _imports_of(path, module):
            queue.append((imported, module))
    return seen


def _package_modules(package: str, root: Path) -> list[str]:
    base = root.joinpath(*package.split("."))
    if base.with_suffix(".py").exists():
        return [package]
    return [
        ".".join(p.relative_to(root).with_suffix("").parts).removesuffix(".__init__")
        for p in sorted(base.rglob("*.py"))
    ]


def _module_path(module: str, root: Path) -> Path | None:
    if not module.startswith("formpilot"):
        return None
    base = root.joinpath(*module.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.exists():
            return candidate
    return None


def _imports_of(path: Path, module: str) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    pkg = module if path.name == "__init__.py" else module.rsplit(".", 1)[0]
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:  # relative import
                base = pkg.rsplit(".", node.level - 1)[0] if node.level > 1 else pkg
                name = f"{base}.{node.module}" if node.module else base
            else:
                name = node.module or ""
            found.append(name)
            found += [f"{name}.{a.name}" for a in node.names]  # "from x import submodule"
    return found


def _violations(graph: dict[str, str]) -> list[str]:
    return [
        f"{m} (imported by {graph[m]})"
        for m in graph
        if any(m == bad or m.startswith(bad + ".") for bad in FORBIDDEN)
    ]


def test_fill_package_cannot_reach_the_model():
    graph = reachable_imports("formpilot.fill")
    assert "formpilot.fill" in graph
    assert _violations(graph) == []


def test_importing_fill_does_not_load_anthropic():
    code = "import sys, formpilot.fill; sys.exit('anthropic' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT).returncode == 0


def test_guard_catches_an_indirect_import(tmp_path):
    """Prove the walker works: fill -> helper -> anthropic must be caught."""
    pkg = tmp_path / "formpilot"
    (pkg / "fill").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "fill" / "__init__.py").write_text("from formpilot import helper\n")
    (pkg / "helper.py").write_text("import anthropic\n")
    graph = reachable_imports("formpilot.fill", root=tmp_path)
    assert _violations(graph) == ["anthropic (imported by formpilot.helper)"]
