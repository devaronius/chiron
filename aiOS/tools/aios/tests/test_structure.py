"""The structural rules of the aios package, as tests.

Ported from MobileCarrier's `aios/tests/test_structure.py`, keeping the rules that apply
to chiron — each would rot silently as prose:

* only entry scripts touch `sys.path`, and with one identical bootstrap line;
* no module reaches into another module's `_private` names;
* every aios subpackage imports only itself and `core` — never a sibling, never an
  entry script — and never relatively;
* every aios module is imported by a test, and every entry script at least loads.

MobileCarrier's agent-queue denylist guards and its runner-listing guard are not ported:
chiron ships no agent queue, and `run-tests.sh` discovers every `tests/` folder itself.

A consumer's own scripts under `<group>/local/` are theirs, not the package's, and are
left out of every scan.

A project's own structure tests sit in a file beside this one and import it. `TOOLS`,
`REPO`, `OURS`, `rel` and `private_reaches` are public for that, and a test below pins
them. A `_name` here is this file's own: no scan covers a test file, so nothing flags a
project that reaches for one.
"""
from __future__ import annotations

import ast
import pathlib
import subprocess
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
TOOLS = HERE.parents[1]                      # aiOS/tools
REPO = TOOLS.parents[1]
PACKAGE = TOOLS / 'aios'

BOOTSTRAP = ("sys.path.insert(0, next(str(p) for p in pathlib.Path(__file__).resolve().parents"
             " if (p / 'aios' / '__init__.py').is_file()))")


def _python_files(root: pathlib.Path) -> list[pathlib.Path]:
    return sorted(p for p in root.rglob('*.py')
                  if '__pycache__' not in p.parts and 'local' not in p.relative_to(root).parts)


def _is_test(path: pathlib.Path) -> bool:
    return 'tests' in path.relative_to(TOOLS).parts


def rel(path: pathlib.Path) -> str:
    return path.relative_to(REPO).as_posix()


PACKAGE_MODULES = [p for p in _python_files(PACKAGE) if not _is_test(p)]
ENTRY_SCRIPTS = [p for p in _python_files(TOOLS)
                 if not _is_test(p) and PACKAGE not in p.parents]
TEST_FILES = [p for p in _python_files(TOOLS) if _is_test(p)]

# Names a top-level import could resolve to that are ours rather than the stdlib's:
# the package, and every script or helper reachable by a sys.path insert.
OURS = {'aios'} | {p.stem.replace('-', '_') for p in ENTRY_SCRIPTS}


def _tree(path: pathlib.Path) -> ast.Module:
    return ast.parse(path.read_text(encoding='utf-8'), filename=str(path))


def _dotted(path: pathlib.Path) -> str:
    parts = list(path.relative_to(TOOLS).with_suffix('').parts)
    if parts[-1] == '__init__':
        parts.pop()
    return '.'.join(parts)


# ── sys.path ────────────────────────────────────────────────────

def _sys_path_lines(path: pathlib.Path) -> list[str]:
    """The source of every statement that mentions `sys.path`."""
    source = path.read_text(encoding='utf-8')
    found = []
    for node in ast.walk(_tree(path)):
        if isinstance(node, ast.stmt) and not isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.If,
                       ast.For, ast.While, ast.With, ast.Try, ast.Module)):
            if any(isinstance(n, ast.Attribute) and n.attr == 'path'
                   and isinstance(n.value, ast.Name) and n.value.id == 'sys'
                   for n in ast.walk(node)):
                found.append(ast.get_source_segment(source, node))
    return found


class GivenThePackageModules(unittest.TestCase):
    def test_when_scanned_then_none_touches_sys_path(self):
        offenders = [rel(p) for p in PACKAGE_MODULES if _sys_path_lines(p)]
        self.assertEqual(offenders, [], 'a package module is imported, never run — it must not '
                                        'edit sys.path; the entry script that runs it does')


class GivenTheEntryScripts(unittest.TestCase):
    def test_when_scanned_then_each_carries_only_the_one_bootstrap_line(self):
        self.assertTrue(ENTRY_SCRIPTS)
        offenders = [rel(p) for p in ENTRY_SCRIPTS
                     if _sys_path_lines(p) not in ([], [BOOTSTRAP])]
        self.assertEqual(offenders, [],
                         f'an entry script may touch sys.path only with:\n  {BOOTSTRAP}')


# ── private names ───────────────────────────────────────────────

def private_reaches(path: pathlib.Path) -> set[str]:
    """Each way `path` reaches a `_name` of another module of ours."""
    tree = _tree(path)
    modules: set[str] = set()       # local names bound to one of our modules
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split('.')[0] in OURS:
                    modules.add(alias.asname or alias.name.split('.')[0])
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split('.')[0] not in OURS:
                continue
            for alias in node.names:
                # A star import hands over whatever the module lists in __all__,
                # private names included, and hides every later use from this scan.
                if alias.name == '*':
                    found.add(f'from {node.module} import *')
                if alias.name.startswith('_') and not alias.name.startswith('__'):
                    found.add(f'from {node.module} import {alias.name}')
                if (TOOLS / node.module.replace('.', '/') / f'{alias.name}.py').is_file():
                    modules.add(alias.asname or alias.name)
    for node in ast.walk(tree):
        if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                and node.value.id in modules and node.attr.startswith('_')
                and not node.attr.startswith('__')):
            found.add(f'{node.value.id}.{node.attr}')
    return {f'{rel(path)}: {reach}' for reach in found}


class GivenEveryModuleOfOurs(unittest.TestCase):
    def test_when_scanned_then_none_reaches_into_another_modules_private_names(self):
        found = set().union(*(private_reaches(p) for p in PACKAGE_MODULES + ENTRY_SCRIPTS))
        self.assertEqual(sorted(found), [],
                         'a `_name` is private to its module: make it public or keep the '
                         'caller out')

    def test_when_a_project_imports_this_file_then_the_names_it_reuses_are_there(self):
        for name in ('TOOLS', 'REPO', 'OURS', 'rel', 'private_reaches'):
            self.assertIn(name, globals(),
                          f'{name} is imported by projects\' own structure tests: '
                          'renaming it breaks them where this suite cannot see')


# ── layering ────────────────────────────────────────────────────

class GivenTheSubpackages(unittest.TestCase):
    def test_when_scanned_then_none_imports_relatively(self):
        # Every scan in this file reads absolute `aios.*` names. A relative import would
        # pass all of them unseen.
        offenders = [f'{rel(p)}:{node.lineno}' for p in PACKAGE_MODULES
                     for node in ast.walk(_tree(p))
                     if isinstance(node, ast.ImportFrom) and node.level]
        self.assertEqual(offenders, [], 'import aios modules by their absolute name')

    def test_when_scanned_then_each_imports_only_itself_core_and_the_stdlib(self):
        offenders = []
        for path in PACKAGE_MODULES:
            parts = path.relative_to(PACKAGE).parts
            own = parts[0] if len(parts) > 1 else None
            allowed = {'core', own}
            for node in ast.walk(_tree(path)):
                names = ([a.name for a in node.names] if isinstance(node, ast.Import)
                         else [node.module] if isinstance(node, ast.ImportFrom)
                         and node.module and node.level == 0 else [])
                for name in names:
                    top = name.split('.')
                    if top[0] == 'aios' and len(top) > 1 and top[1] not in allowed:
                        offenders.append(f'{rel(path)}: {name}')
                    elif top[0] in OURS - {'aios'}:
                        offenders.append(f'{rel(path)}: {name} (an entry script)')
        self.assertEqual(offenders, [], 'aios subpackages depend on core only — share through '
                                        'core, never sideways')


# ── the tests ───────────────────────────────────────────────────

class GivenTheTests(unittest.TestCase):
    def test_when_scanned_then_every_package_module_is_imported_by_one(self):
        imported = set()
        for path in TEST_FILES:
            for node in ast.walk(_tree(path)):
                if isinstance(node, ast.Import):
                    imported.update(a.name for a in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    imported.add(node.module)
                    imported.update(f'{node.module}.{a.name}' for a in node.names)
        modules = {_dotted(p) for p in PACKAGE_MODULES if p.name != '__init__.py'}
        self.assertEqual(sorted(modules - imported), [],
                         'no test imports these — pin their behaviour before relying on them')

    def test_when_each_entry_script_is_loaded_then_it_imports_cleanly(self):
        for path in ENTRY_SCRIPTS:
            with self.subTest(script=rel(path)):
                proc = subprocess.run(
                    [sys.executable, '-c',
                     # as `python3 <script>` would: the script's folder first on sys.path
                     'import os, runpy, sys; sys.path.insert(0, os.path.dirname(sys.argv[1]));'
                     ' runpy.run_path(sys.argv[1], run_name="aios_smoke")',
                     str(path)], capture_output=True, text=True, cwd=REPO)
                self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == '__main__':
    unittest.main()
