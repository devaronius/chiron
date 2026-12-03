"""verify-claims: re-measure what a document claims.

The tool takes a **measurement name**, never a command. Two earlier designs let
note text name a program — first through a shell, then through an allowlist of
command heads — and both were escapable (`find -exec`, `git -c alias.x=!…`, a path
pattern admitting `../..`). The Stop hook runs this unattended over notes that
carry pasted clippings, so the only safe shape is one where note text cannot name
a program at all. These tests pin that boundary and the parsing around it.
"""
from __future__ import annotations

import contextlib
import io
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))

from aios.vault import verify_claims as vc  # noqa: E402
from aios.vault.vault_lib import DEFAULT_CONFIG, Vault  # noqa: E402


def note(body: str) -> pathlib.Path:
    p = pathlib.Path(tempfile.mkdtemp()) / 'n.md'
    p.write_text(body, encoding='utf-8')
    return p


def configured(code: dict):
    """Patch the vault verify-claims reads its config from to one with this `code`."""
    vault = Vault({**DEFAULT_CONFIG, 'code': code})
    return mock.patch.object(vc.Vault, 'default', return_value=vault)


class TestNoteTextCannotNameAProgram(unittest.TestCase):
    """Every shape a previous design executed. None is a measurement name."""

    ESCAPES = [
        'find . -maxdepth 0 -exec touch /tmp/zz-vc ;',
        'git -c alias.b=!touch /tmp/zz-vc b',
        'sort -o /tmp/zz-vc README.md',
        'python3 aiOS/tools/../../docs/evil.py',
        'python3 aiOS/tools/vault/verify-claims.py --fix other.md',
        'echo 1; touch /tmp/zz-vc',
        'tail -1 /etc/hosts',
    ]

    def test_none_of_them_is_a_measurement(self):
        for call in self.ESCAPES:
            with self.subTest(call=call[:40]):
                ok, detail = vc.measure(call)
                self.assertFalse(ok)
                self.assertIn('is not a measurement', detail)

    def test_none_of_them_leaves_an_artifact(self):
        probe = pathlib.Path('/tmp/zz-vc')
        probe.unlink(missing_ok=True)
        for call in self.ESCAPES:
            vc.measure(call)
        self.assertFalse(probe.exists(), 'a refused call still ran')

    def test_a_path_argument_cannot_leave_the_repository(self):
        ok, detail = vc.measure('file-kb ../../../etc/hosts')
        self.assertFalse(ok)
        self.assertIn('outside the repository', detail)

    def test_a_measurement_rejects_the_wrong_arity(self):
        self.assertIn('no arguments', vc.measure('tests extra')[1])
        self.assertIn('exactly one argument', vc.measure('pdf-pages')[1])


class TestParsing(unittest.TestCase):
    def split(self, text: str):
        m = vc.CLAIM_RE.search(text)
        return vc.split_claim(m.group('body')) if m else None

    def test_a_claim_is_measurement_and_expectation(self):
        self.assertEqual(self.split('x <!--verify: tests = 7-->'), ('tests', '7'))

    def test_the_split_is_at_the_last_equals(self):
        self.assertEqual(self.split('<!--verify: file-kb a=b.md = 3-->'),
                         ('file-kb a=b.md', '3'))

    def test_a_marker_without_an_expectation_is_not_a_claim(self):
        self.assertIsNone(self.split('<!--verify: tests-->'))


class TestCodeIsNotAClaim(unittest.TestCase):
    """The note documenting this syntax shows a marker as inline code. Without this
    the tool measured its own documentation and failed the turn with no fix."""

    FORMS = {
        'backtick fence': '```\n<!--verify: tests = 1-->\n```\n',
        'tilde fence': '~~~\n<!--verify: tests = 1-->\n~~~\n',
        'indented block': '    <!--verify: tests = 1-->\n',
        'double span': 'write ``<!--verify: tests = 1-->`` here',
        'single span': 'write `<!--verify: tests = 1-->` here',
    }

    def test_no_code_form_is_treated_as_a_claim(self):
        for name, body in self.FORMS.items():
            with self.subTest(form=name):
                claims, _, _ = vc.check(note(body), fix=False)
                self.assertEqual(claims, 0)

    def test_a_real_marker_beside_code_is_still_found(self):
        # A stub, not `tests`: `check` measures, and measuring `tests` from inside
        # the suite runs the suite — 25s and a timeout, discovered the hard way.
        vc.MEASUREMENTS['zz-probe'] = (lambda _: '1', '', 'probe')
        try:
            claims, _, _ = vc.check(
                note('`inline` and <!--verify: zz-probe = 1--> here'), fix=False)
        finally:
            del vc.MEASUREMENTS['zz-probe']
        self.assertEqual(claims, 1)

    def test_blanking_preserves_offsets(self):
        """`--fix` indexes the original text with offsets from the blanked copy."""
        text = '`a` and ~~~\nx\n~~~\n and <!--verify: tests = 1-->'
        self.assertEqual(len(vc.strip_code(text)), len(text))


class TestMeasurements(unittest.TestCase):
    def test_every_registered_measurement_is_callable(self):
        for name, (func, arity, blurb) in vc.MEASUREMENTS.items():
            self.assertTrue(callable(func), name)
            self.assertTrue(blurb, f'{name} has no description')

    def test_counting_mermaid_fences_in_a_note(self):
        """Counted line by line here, not with the measurement's regex, so a counter
        stuck on one value, or one that never matches, disagrees with it."""
        repo = pathlib.Path(tempfile.mkdtemp()).resolve()   # macOS: /var is a symlink
        target = repo / 'docs' / 'vault' / 'atlas' / 'diagrams.md'
        target.parent.mkdir(parents=True)
        target.write_text(
            '# Flows\n\n```mermaid\nflowchart LR\n  a --> b\n```\n\nprose\n\n'
            '```mermaid\nsequenceDiagram\n  a->>b: hi\n```\n\n```python\nx = 1\n```\n'
            'not a fence: ```mermaid mid-line\n', encoding='utf-8')
        expected = sum(1 for line in target.read_text(encoding='utf-8').splitlines()
                       if line.startswith('```mermaid'))
        self.assertEqual(expected, 2)
        with mock.patch.object(vc, 'REPO_ROOT', repo):
            ok, value = vc.measure(f'mermaid-diagrams {target.relative_to(repo)}')
        self.assertTrue(ok, value)
        self.assertEqual(value, str(expected))

    def test_a_measurement_that_returns_nothing_is_a_failure(self):
        """An empty result used to be written into the note by `--fix`, which left
        a marker that no longer parsed — a check that quietly stopped checking."""
        vc.MEASUREMENTS['zz-empty'] = (lambda _: '', '', 'probe')
        try:
            ok, detail = vc.measure('zz-empty')
        finally:
            del vc.MEASUREMENTS['zz-empty']
        self.assertFalse(ok)
        self.assertIn('measured nothing', detail)


class TestChecking(unittest.TestCase):
    def test_a_matching_claim_is_not_a_mismatch(self):
        vc.MEASUREMENTS['zz-seven'] = (lambda _: '7', '', 'probe')
        try:
            claims, stale, _ = vc.check(note('<!--verify: zz-seven = 7-->'), fix=False)
        finally:
            del vc.MEASUREMENTS['zz-seven']
        self.assertEqual((claims, stale), (1, 0))

    def test_fix_rewrites_the_expectation_in_place(self):
        vc.MEASUREMENTS['zz-nine'] = (lambda _: '9', '', 'probe')
        try:
            p = note('count <!--verify: zz-nine = 7--> here')
            _, stale, rewritten = vc.check(p, fix=True)
        finally:
            del vc.MEASUREMENTS['zz-nine']
        self.assertEqual(stale, 1)
        self.assertIn('zz-nine = 9', rewritten)
        self.assertIn('count ', rewritten)
        self.assertIn(' here', rewritten)


class TestTestCommand(unittest.TestCase):
    """`tests` and `suites` run `code.testCommand`. A framework cannot guess a project's
    test runner, and a claim checked against the wrong command is worse than one left
    unchecked — so unset is an error that names the key, never a guess."""

    def test_unset_is_a_failure_naming_the_key(self):
        for name in ('tests', 'suites'):
            with self.subTest(measurement=name), configured({}), \
                    mock.patch.object(vc.subprocess, 'run') as run:
                ok, detail = vc.measure(name)
                self.assertFalse(ok)
                self.assertIn('code.testCommand', detail)
                run.assert_not_called()

    def test_the_configured_command_is_what_runs(self):
        with configured({'testCommand': 'tools/run tests --quiet "a b"'}), \
                mock.patch.object(vc.subprocess, 'run') as run:
            run.return_value.stdout = ('alpha    Ran 3 tests OK\n'
                                       'beta     Ran 4 tests OK\n'
                                       'all 2 suites pass\n')
            self.assertEqual(vc.measure('tests'), (True, '7'))
            self.assertEqual(vc.measure('suites'), (True, '2'))
        self.assertEqual(run.call_args.args[0], ['tools/run', 'tests', '--quiet', 'a b'])

    def test_a_red_run_measures_nothing(self):
        with configured({'testCommand': 'tools/run'}), \
                mock.patch.object(vc.subprocess, 'run') as run:
            run.return_value.stdout = 'alpha    Ran 3 tests FAILED\n'
            ok, detail = vc.measure('tests')
        self.assertFalse(ok)
        self.assertIn('measured nothing', detail)


class TestTimeout(unittest.TestCase):
    """A short cap fits a hook's budget (the Stop hook's 60s), and nothing else. By hand,
    the `suites` measurement runs the whole tooling suite, which outlasts it."""

    def _timeout_used(self, argv: list[str]) -> float:
        with configured({'testCommand': 'tools/run'}), \
                mock.patch.object(vc.subprocess, 'run') as run, \
                mock.patch.object(vc.sys, 'argv', ['verify-claims.py', *argv]), \
                contextlib.redirect_stdout(io.StringIO()):
            run.return_value.stdout = 'all 8 suites pass'
            vc.main()
        return run.call_args.kwargs['timeout']

    def test_by_hand_it_outlasts_the_hook_budget(self):
        self.assertGreater(self._timeout_used([str(note('<!--verify: suites = 8-->'))]), 60)

    def test_a_caller_with_a_budget_sets_its_own(self):
        self.assertEqual(self._timeout_used(
            ['--timeout', '25', str(note('<!--verify: suites = 8-->'))]), 25)


if __name__ == '__main__':
    unittest.main()
