"""The licence boundary of docs/DuelEngine-Licensing.md: the MIT app never imports the AGPL duel engine package.

The app talks to ``duel_service`` only through its worker process (JSON over a pipe). This reads every module of
``src/`` and ``tools/`` and fails on any import of it, also inside functions.
"""

import ast
import os

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _modules():
    for top in ("src", "tools"):
        for folder, _dirs, files in os.walk(os.path.join(REPO, top)):
            for name in files:
                if name.endswith(".py"):
                    yield os.path.join(folder, name)


def test_no_mit_module_imports_the_duel_engine_package():
    found = []
    for path in _modules():
        tree = ast.parse(open(path, encoding="utf-8").read(), filename=path)
        for node in ast.walk(tree):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ""] if isinstance(node, ast.ImportFrom) and not node.level else []
            if any(n == "duel_service" or n.startswith("duel_service.") for n in names):
                found.append(f"{os.path.relpath(path, REPO)}:{node.lineno}")
    assert not found, f"MIT modules import the AGPL duel_service package: {found}"
