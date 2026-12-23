"""`pr.py shard`, `pr.py merge` and the sharded-report guard in `sync` (#173), against fake
trackers: what each adapter asks git or `gh` for, and what the verbs print.
"""
from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # aiOS/tools, home of aios
from aios.inspector import pr as cli  # noqa: E402
from aios.inspector import shards  # noqa: E402
from aios.inspector.client import core  # noqa: E402
from aios.inspector.client.ado import Ado  # noqa: E402
from aios.inspector.client.github import GitHub  # noqa: E402

ADO_CONFIG = {'ado': {'org': 'acme', 'project': 'Cargo', 'repoName': 'mobile'},
              'agents': {'inspector': {'tracker': 'ado'}}}
NUMSTAT = '3\t1\tmodules/a/lib/x.dart\n-\t-\tassets/logo.png\n10\t0\tREADME.md\n'
TREE = 'modules/a/pubspec.yaml\nmodules/a/lib/x.dart\nREADME.md\n'
PR = {'number': 7, 'base': 'development', 'head': 'feat/7', 'head_sha': 'head1'}


class FakeGit:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, auth=None):
        self.calls.append(args)
        return {'merge-base': 'base1\n', 'diff': NUMSTAT, 'ls-tree': TREE}.get(args[0], '')


class GivenTheAdoAdapter(unittest.TestCase):
    def test_WHEN_shard_inputs_are_read_THEN_numstat_without_renames_and_the_head_tree(self):
        git = FakeGit()
        client = Ado(ADO_CONFIG, request=lambda *a, **k: {}, run_git=git, auth=lambda: 'x')
        client.pull_request = lambda pr: PR
        out = client.shard_inputs(7)
        self.assertEqual(out['changes'], [('modules/a/lib/x.dart', 4), ('assets/logo.png', 0),
                                          ('README.md', 10)])
        self.assertIn('modules/a/pubspec.yaml', out['tree'])
        diff = next(c for c in git.calls if c[0] == 'diff')
        self.assertIn('--numstat', diff)
        self.assertIn('--no-renames', diff)


class GivenTheGitHubAdapter(unittest.TestCase):
    def test_WHEN_shard_inputs_are_read_THEN_the_files_api_is_paginated(self):
        calls = []

        def gh(args, stdin=None):
            calls.append(args)
            return NUMSTAT if 'pulls/7/files' in ' '.join(args) else TREE

        client = GitHub({}, run=gh)
        client.pull_request = lambda pr: PR
        out = client.shard_inputs(7)
        self.assertEqual(out['changes'][0], ('modules/a/lib/x.dart', 4))
        self.assertIn('--paginate', calls[0])
        self.assertIn('git/trees/head1?recursive=1', ' '.join(calls[1]))


class FakeClient:
    def __init__(self, changes):
        self.changes = changes

    def shard_inputs(self, pr):
        return {'changes': self.changes, 'tree': TREE.splitlines(), 'base': 'b', 'head': 'h'}


def run(argv, client, config=None):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv, client=client, config=config or {})
    return code, out.getvalue(), err.getvalue()


class GivenTheShardVerb(unittest.TestCase):
    def test_WHEN_run_THEN_it_prints_the_plan_with_the_package_from_the_manifest(self):
        changes = [('modules/a/lib/x.dart', 4), ('assets/logo.png', 0), ('README.md', 10)]
        code, out, _ = run(['shard', '--pr', '7'], FakeClient(changes))
        self.assertEqual(code, 0)
        p = json.loads(out)
        self.assertFalse(p['sharded'])
        self.assertEqual(p['exempt'], ['assets/logo.png'])

    def test_WHEN_the_config_lowers_the_cap_THEN_it_shards(self):
        changes = [('modules/a/lib/x.dart', 4), ('README.md', 10)]
        config = {'agents': {'inspector': {'shard': {'capFiles': 1}}}}
        code, out, _ = run(['shard', '--pr', '7'], FakeClient(changes), config)
        p = json.loads(out)
        self.assertTrue(p['sharded'])
        self.assertEqual([s['packages'] for s in p['shards']], [['.'], ['modules/a']])

    def test_WHEN_a_cap_is_set_to_a_boolean_THEN_it_is_refused(self):
        config = {'agents': {'inspector': {'shard': {'capFiles': True}}}}
        code, _, err = run(['shard', '--pr', '7'], FakeClient([]), config)
        self.assertEqual(code, 1)
        self.assertIn('capFiles', err)

    def test_WHEN_the_config_names_an_unknown_setting_THEN_it_is_refused(self):
        config = {'agents': {'inspector': {'shard': {'capfiles': 1}}}}
        code, _, err = run(['shard', '--pr', '7'], FakeClient([]), config)
        self.assertEqual(code, 1)
        self.assertIn('capfiles', err)


class GivenTheMergeVerb(unittest.TestCase):
    def test_WHEN_given_a_plan_and_reports_THEN_it_prints_one_report_grading_accepts(self):
        changes = [('a/x.dart', 5), ('b/y.dart', 5)]
        cfg = dict(shards.DEFAULTS, capFiles=1)
        the_plan = shards.plan(7, changes, set(), cfg)
        with tempfile.TemporaryDirectory() as d:
            paths = []
            for name, body in [('plan', the_plan),
                               ('s1', {'pr': 7, 'shard': 's1', 'read': ['a/x.dart'],
                                       'basis': 'b', 'tests': 't', 'findings': []}),
                               ('s2', {'pr': 7, 'shard': 's2', 'read': ['b/y.dart'],
                                       'basis': 'b', 'tests': 't', 'findings': []}),
                               ('seam', {'pr': 7, 'shard': 'seam', 'read': [],
                                         'basis': 'b', 'tests': 't', 'findings': []})]:
                path = pathlib.Path(d) / f'{name}.json'
                path.write_text(json.dumps(body))
                paths.append(str(path))
            code, out, err = run(['merge', '--pr', '7', '--plan', paths[0], *paths[1:]],
                                 FakeClient(changes))
        self.assertEqual(code, 0, err)
        merged = json.loads(out)
        self.assertEqual(merged['recommendation'], 'Approve')
        from aios.inspector import grading
        grading.check_sharded(merged)  # the grader recomputes and agrees

    def test_WHEN_the_plan_is_for_another_pr_THEN_it_is_refused(self):
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / 'plan.json'
            path.write_text(json.dumps({'pr': 8}))
            code, _, err = run(['merge', '--pr', '7', '--plan', str(path), str(path)],
                               FakeClient([]))
        self.assertEqual(code, 1)
        self.assertIn('PR 8', err)


class GivenASyncOfAShardedReport(unittest.TestCase):
    EXEMPT = shards.DEFAULTS['exempt']

    def test_WHEN_its_changed_list_is_the_PRs_THEN_it_passes(self):
        cli.check_changed(FakeClient([('a.x', 1)]), 7,
                          {'sharded': {'changed': ['a.x'], 'exempt_patterns': self.EXEMPT}})

    def test_WHEN_its_changed_list_leaves_a_file_out_THEN_sync_is_refused(self):
        with self.assertRaises(core.InspectorError) as caught:
            cli.check_changed(FakeClient([('a.x', 1), ('b.x', 1)]), 7,
                              {'sharded': {'changed': ['a.x'], 'exempt_patterns': self.EXEMPT}})
        self.assertIn("missing ['b.x']", str(caught.exception))

    def test_WHEN_it_names_its_own_exempt_patterns_THEN_sync_is_refused(self):
        with self.assertRaises(core.InspectorError) as caught:
            cli.check_changed(FakeClient([('a.x', 1)]), 7,
                              {'sharded': {'changed': ['a.x'], 'exempt_patterns': ['**']}})
        self.assertIn("exempts ['**']", str(caught.exception))

    def test_WHEN_the_config_sets_the_patterns_THEN_those_are_the_ones_required(self):
        config = {'agents': {'inspector': {'shard': {'exempt': ['gen/**']}}}}
        cli.check_changed(FakeClient([('a.x', 1)]), 7,
                          {'sharded': {'changed': ['a.x'], 'exempt_patterns': ['gen/**']}},
                          config)

    def test_WHEN_the_report_is_not_sharded_THEN_nothing_is_asked(self):
        cli.check_changed(None, 7, {})


if __name__ == '__main__':
    unittest.main()
