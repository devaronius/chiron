"""shards — the deterministic half of a sharded review: the plan `shard` prints and the one
report `merge` builds from the shard reports (#173).

Everything here is a pure function over fixtures: no tracker, no git. What is under test is
that the split and the combine are computed, so the one agent a human cannot check — the
orchestrator — has nothing left to judge.
"""
from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # aiOS/tools, home of aios
from aios.inspector import shards  # noqa: E402
from aios.inspector.client import core  # noqa: E402

SETTINGS = dict(shards.DEFAULTS, capFiles=4, capLines=100)


def files(prefix: str, n: int, lines: int = 10) -> list[tuple[str, int]]:
    return [(f'{prefix}/f{i:02}.dart', lines) for i in range(n)]


def plan(changes, manifests=(), **over):
    return shards.plan(7, changes, set(manifests), dict(SETTINGS, **over))


def shard_files(p: dict) -> list[list[str]]:
    return [s['files'] for s in p['shards']]


class GivenAGlob(unittest.TestCase):
    def test_WHEN_a_star_is_used_THEN_it_stays_inside_one_directory(self):
        self.assertTrue(shards.matches('lib/a.dart', ['lib/*.dart']))
        self.assertFalse(shards.matches('lib/src/a.dart', ['lib/*.dart']))

    def test_WHEN_a_double_star_is_used_THEN_it_crosses_directories_or_none(self):
        self.assertTrue(shards.matches('a/b/c/x.g.dart', ['**/*.g.dart']))
        self.assertTrue(shards.matches('x.g.dart', ['**/*.g.dart']))
        self.assertTrue(shards.matches('db/migrations/2026/01.sql', ['**/migrations/**']))

    def test_WHEN_a_dot_is_in_the_pattern_THEN_it_is_literal(self):
        self.assertFalse(shards.matches('lib/axg.dart', ['lib/a.g.dart']))


class GivenAPackage(unittest.TestCase):
    def test_WHEN_a_manifest_sits_above_the_file_THEN_the_deepest_one_is_its_package(self):
        dirs = {'modules', 'modules/cca_trips'}
        self.assertEqual(shards.package_of('modules/cca_trips/lib/a.dart', dirs),
                         'modules/cca_trips')

    def test_WHEN_no_manifest_is_above_it_THEN_its_top_level_directory_is(self):
        self.assertEqual(shards.package_of('aiOS/tools/x.py', set()), 'aiOS')

    def test_WHEN_it_sits_at_the_root_THEN_the_root_is(self):
        self.assertEqual(shards.package_of('README.md', set()), '.')
        self.assertEqual(shards.package_of('README.md', {''}), '.')


class GivenAPrUnderTheCap(unittest.TestCase):
    def test_WHEN_it_fits_THEN_one_shard_and_not_sharded(self):
        p = plan(files('lib', 3))
        self.assertFalse(p['sharded'])
        self.assertEqual(len(p['shards']), 1)


class GivenAPrOverTheCap(unittest.TestCase):
    def test_WHEN_each_package_fits_THEN_a_package_is_never_split(self):
        changes = files('modules/a', 3) + files('modules/b', 3)
        p = plan(changes, {'modules/a', 'modules/b'})
        self.assertTrue(p['sharded'])
        for s in p['shards']:
            self.assertEqual(len(s['packages']), 1, s)
        self.assertEqual(sorted(sum(shard_files(p), [])), sorted(f for f, _ in changes))

    def test_WHEN_small_packages_fit_together_THEN_they_share_a_shard(self):
        changes = files('modules/a', 2) + files('modules/b', 2) + files('modules/c', 3)
        p = plan(changes, {'modules/a', 'modules/b', 'modules/c'})
        self.assertEqual(len(p['shards']), 2)

    def test_WHEN_every_shard_is_built_THEN_each_is_within_the_cap(self):
        changes = files('modules/a', 9) + files('modules/b', 5, lines=30)
        p = plan(changes, {'modules/a', 'modules/b'})
        for s in p['shards']:
            self.assertLessEqual(len(s['files']), 4)
            self.assertLessEqual(s['lines'], 100)

    def test_WHEN_a_package_is_over_the_cap_THEN_it_is_split_by_directory(self):
        changes = files('modules/a/lib/data', 3) + files('modules/a/lib/ui', 3)
        p = plan(changes, {'modules/a'})
        self.assertEqual(sorted(shard_files(p)),
                         [[f for f, _ in files('modules/a/lib/data', 3)],
                          [f for f, _ in files('modules/a/lib/ui', 3)]])

    def test_WHEN_one_directory_is_still_over_the_cap_THEN_it_is_cut_in_path_order(self):
        p = plan(files('lib', 9))
        self.assertEqual([len(f) for f in shard_files(p)], [4, 4, 1])
        self.assertEqual(shard_files(p)[0], [f for f, _ in files('lib', 4)])

    def test_WHEN_one_file_is_over_the_line_cap_THEN_it_is_a_shard_of_its_own(self):
        p = plan([('lib/big.dart', 500), *files('lib', 2)])
        self.assertIn(['lib/big.dart'], shard_files(p))

    def test_WHEN_planned_twice_THEN_the_plan_is_the_same(self):
        changes = files('modules/a', 7) + files('modules/b', 3)
        self.assertEqual(plan(changes, {'modules/a'}), plan(list(reversed(changes)), {'modules/a'}))


class GivenExemptAndSeamFiles(unittest.TestCase):
    def test_WHEN_a_file_is_generated_THEN_it_is_exempt_and_in_no_shard(self):
        p = plan([('lib/a.g.dart', 900), *files('lib', 2)])
        self.assertEqual(p['exempt'], ['lib/a.g.dart'])
        self.assertNotIn('lib/a.g.dart', sum(shard_files(p), []))
        self.assertIn('lib/a.g.dart', p['changed'])

    def test_WHEN_only_exempt_files_push_it_over_the_cap_THEN_it_is_not_sharded(self):
        p = plan([(f'lib/f{i}.g.dart', 50) for i in range(9)] + files('lib', 2))
        self.assertFalse(p['sharded'])

    def test_WHEN_a_seam_file_changes_THEN_it_is_listed_and_still_read_by_its_shard(self):
        p = plan([('modules/a/lib/a.dart', 5), *files('modules/a/lib/src', 6)],
                 {'modules/a'}, seams=['modules/*/lib/*.dart'])
        self.assertEqual(p['seams'], ['modules/a/lib/a.dart'])
        self.assertIn('modules/a/lib/a.dart', sum(shard_files(p), []))


class GivenAPathAShardReported(unittest.TestCase):
    CHANGED = {'lib/a.dart', 'pkg/lib/a.dart'}

    def test_WHEN_it_is_relative_THEN_it_is_kept(self):
        self.assertEqual(shards.normalise('./lib/a.dart', self.CHANGED, '/repo'), 'lib/a.dart')

    def test_WHEN_it_is_absolute_under_the_repo_THEN_it_is_made_relative(self):
        self.assertEqual(shards.normalise('/repo/lib/x.dart', self.CHANGED, '/repo'),
                         'lib/x.dart')

    def test_WHEN_it_is_absolute_in_a_worktree_THEN_the_longest_changed_suffix_wins(self):
        self.assertEqual(
            shards.normalise('/scratch/wt/pkg/lib/a.dart', self.CHANGED, '/repo'),
            'pkg/lib/a.dart')


def shard_report(shard: str, read, findings=(), **over) -> dict:
    base = {'pr': 7, 'shard': shard, 'commit': 'abc1234', 'basis': '#1 AC1',
            'tests': f'{shard} green', 'read': list(read), 'findings': list(findings)}
    base.update(over)
    return base


NAMING = {'severity': 'medium', 'rule': 'naming', 'slug': 'bad name', 'summary': 's',
          'fix': 'f', 'path': 'lib/f00.dart'}


class GivenShardReports(unittest.TestCase):
    def setUp(self):
        self.plan = plan(files('lib', 6))  # two shards: 4 + 2
        s1, s2 = (s['files'] for s in self.plan['shards'])
        self.s1, self.s2 = s1, s2

    def merged(self, *reports) -> dict:
        return shards.merge(self.plan, list(reports), root='/repo')

    def full(self, *extra):
        return [shard_report('s1', self.s1), shard_report('s2', self.s2),
                shard_report('seam', []), *extra]

    def test_WHEN_every_shard_and_the_seam_reported_THEN_it_may_approve(self):
        out = self.merged(*self.full())
        self.assertFalse(out['capped'])
        self.assertEqual(out['recommendation'], 'Approve')
        self.assertEqual(out['sharded']['unread'], [])

    def test_WHEN_shards_carry_a_handoff_or_test_plan_THEN_the_merge_keeps_each(self):
        out = self.merged(shard_report('s1', self.s1, handoff='Do a.', test_plan='- AC1'),
                          shard_report('s2', self.s2, handoff='Do b.'), shard_report('seam', []))
        self.assertEqual(out['handoff'], '**s1**\n\nDo a.\n\n**s2**\n\nDo b.')
        self.assertEqual(out['test_plan'], '**s1**\n\n- AC1')
        self.assertNotIn('handoff', self.merged(*self.full()))

    def test_WHEN_two_shards_spell_one_slug_differently_THEN_it_is_one_finding(self):
        out = self.merged(shard_report('s1', self.s1, [NAMING]),
                          shard_report('s2', self.s2, [{**NAMING, 'slug': 'Bad-name'}]),
                          shard_report('seam', []))
        self.assertEqual([f['shards'] for f in out['findings']], [['s1', 's2']])

    def test_WHEN_shards_share_a_follow_up_THEN_one_per_path_and_slug_is_kept(self):
        def fu(path, slug='rate limit'):
            return {'slug': slug, 'target': '#9', 'summary': 's', 'path': path}
        out = self.merged(shard_report('s1', self.s1, follow_ups=[fu(self.s1[0])]),
                          shard_report('s2', self.s2, follow_ups=[fu('/repo/' + self.s1[0], 'Rate-limit'),
                                                                  fu(self.s2[0])]),
                          shard_report('seam', []))
        self.assertEqual([f['path'] for f in out['follow_ups']], [self.s1[0], self.s2[0]])

    def test_WHEN_a_shard_is_missing_THEN_capped_and_its_package_named(self):
        out = self.merged(shard_report('s1', self.s1), shard_report('seam', []))
        self.assertTrue(out['capped'])
        self.assertIn('s2', out['coverage'])
        self.assertIn('lib', out['coverage'])
        self.assertEqual(out['recommendation'],
                         'Reviewed in part — nothing at medium or above in what I read')

    def test_WHEN_the_seam_report_is_missing_THEN_capped(self):
        out = self.merged(shard_report('s1', self.s1), shard_report('s2', self.s2))
        self.assertTrue(out['capped'])
        self.assertIn('seam', out['coverage'])

    def test_WHEN_a_shard_read_absolute_paths_THEN_they_still_count(self):
        out = self.merged(shard_report('s1', [f'/scratch/wt/{f}' for f in self.s1]),
                          shard_report('s2', self.s2), shard_report('seam', []))
        self.assertFalse(out['capped'])

    def test_WHEN_two_shards_report_the_same_finding_THEN_one_at_the_higher_severity(self):
        low = dict(NAMING, severity='low')
        out = self.merged(shard_report('s1', self.s1, [low]),
                          shard_report('s2', self.s2, [dict(NAMING, path='/repo/lib/f00.dart')]),
                          shard_report('seam', []))
        self.assertEqual(len(out['findings']), 1)
        self.assertEqual(out['findings'][0]['severity'], 'medium')
        self.assertEqual(out['findings'][0]['shards'], ['s1', 's2'])
        self.assertEqual(out['recommendation'], 'Waiting for author')

    def test_WHEN_shards_reviewed_different_commits_THEN_it_is_refused(self):
        with self.assertRaises(core.InspectorError):
            self.merged(shard_report('s1', self.s1),
                        shard_report('s2', self.s2, commit='def5678'),
                        shard_report('seam', []))

    def test_WHEN_a_report_names_an_unknown_shard_THEN_it_is_refused(self):
        with self.assertRaises(core.InspectorError):
            self.merged(*self.full(shard_report('s9', [])))

    def test_WHEN_a_report_is_for_another_pr_THEN_it_is_refused(self):
        with self.assertRaises(core.InspectorError):
            self.merged(shard_report('s1', self.s1, pr=8), shard_report('s2', self.s2))

    def test_WHEN_a_shard_was_itself_capped_THEN_the_merge_is_capped_and_says_so(self):
        out = self.merged(shard_report('s1', self.s1, capped=True,
                                       coverage='read lines 1-2000 of lib/f00.dart'),
                          shard_report('s2', self.s2), shard_report('seam', []))
        self.assertTrue(out['capped'])
        self.assertIn('s1 read in part: read lines 1-2000', out['coverage'])
        self.assertEqual(shards.coverage_gaps(out['sharded'])[2], ['s1'])

    def test_WHEN_the_shards_reviewed_another_head_than_the_plan_THEN_refused(self):
        self.plan['head'] = 'abc9999ffff'
        with self.assertRaises(core.InspectorError):
            self.merged(*self.full())

    def test_WHEN_the_plan_has_a_head_and_one_shard_names_no_commit_THEN_refused(self):
        self.plan['head'] = 'abc1234ffff'
        quiet = shard_report('s2', self.s2)
        del quiet['commit']
        with self.assertRaises(core.InspectorError) as caught:
            self.merged(shard_report('s1', self.s1), quiet, shard_report('seam', []))
        self.assertIn("'s2' names no `commit`", str(caught.exception))

    def test_WHEN_findings_is_not_a_list_THEN_refused_by_name(self):
        bad = shard_report('s1', self.s1)
        bad['findings'] = None
        with self.assertRaises(core.InspectorError):
            self.merged(bad, shard_report('s2', self.s2), shard_report('seam', []))

    def test_WHEN_the_commit_is_the_plans_head_abbreviated_THEN_it_merges(self):
        self.plan['head'] = 'abc1234ffff'
        self.assertEqual(self.merged(*self.full())['commit'], 'abc1234ffff')

    def test_WHEN_shards_write_the_head_short_and_in_full_THEN_it_merges(self):
        self.plan['head'] = 'abc1234ffff'
        out = self.merged(shard_report('s1', self.s1), shard_report('s2', self.s2,
                          commit='abc1234ffff'), shard_report('seam', [], commit='abc1234f'))
        self.assertFalse(out['capped'])

    def test_WHEN_a_commit_is_shorter_than_seven_characters_THEN_refused(self):
        self.plan['head'] = 'abc1234ffff'
        with self.assertRaises(core.InspectorError):
            self.merged(shard_report('s1', self.s1, commit='abc'),
                        shard_report('s2', self.s2), shard_report('seam', []))

    def test_WHEN_a_commit_is_the_head_in_upper_case_THEN_it_merges(self):
        self.plan['head'] = 'abc1234ffff'
        out = self.merged(shard_report('s1', self.s1, commit='ABC1234FFFF'),
                          shard_report('s2', self.s2), shard_report('seam', []))
        self.assertFalse(out['capped'])

    def test_WHEN_the_basis_lines_differ_THEN_each_is_kept_once(self):
        out = self.merged(shard_report('s1', self.s1, basis='#1 AC1'),
                          shard_report('s2', self.s2, basis='Verified against: #1 AC1'),
                          shard_report('seam', [], basis='#1 AC1'))
        self.assertEqual(out['basis'], '#1 AC1 | Verified against: #1 AC1')

    def test_WHEN_one_report_writes_the_ticket_as_a_number_THEN_it_merges(self):
        out = self.merged(shard_report('s1', self.s1, ticket=44), shard_report('s2', self.s2,
                          ticket='44'), shard_report('seam', []))
        self.assertEqual(out['ticket'], '44')

    def test_WHEN_reports_name_different_tickets_THEN_refused(self):
        with self.assertRaises(core.InspectorError):
            self.merged(shard_report('s1', self.s1, ticket=44),
                        shard_report('s2', self.s2, ticket=45), shard_report('seam', []))

    def test_WHEN_a_finding_has_an_unknown_severity_THEN_refused_by_name(self):
        with self.assertRaises(core.InspectorError) as caught:
            self.merged(shard_report('s1', self.s1, [dict(NAMING, severity='urgent')]),
                        shard_report('s2', self.s2), shard_report('seam', []))
        self.assertIn('severity', str(caught.exception))

    def test_WHEN_a_finding_has_no_slug_THEN_refused_by_name(self):
        bad = dict(NAMING)
        del bad['slug']
        with self.assertRaises(core.InspectorError):
            self.merged(shard_report('s1', self.s1, [bad]),
                        shard_report('s2', self.s2), shard_report('seam', []))

    def test_WHEN_a_shard_report_has_no_read_list_THEN_it_is_refused(self):
        bad = shard_report('s1', self.s1)
        del bad['read']
        with self.assertRaises(core.InspectorError):
            self.merged(bad, shard_report('s2', self.s2))


class GivenAShardedReportToGrade(unittest.TestCase):
    def setUp(self):
        self.plan = plan([('lib/a.g.dart', 9), *files('lib', 6)])
        self.s1, self.s2 = (s['files'] for s in self.plan['shards'])

    def test_WHEN_the_reads_cover_every_non_exempt_file_THEN_no_gap(self):
        out = shards.merge(self.plan, [shard_report('s1', self.s1),
                                       shard_report('s2', [*self.s2, 'lib/gen_input.dart']),
                                       shard_report('seam', [])], root='/repo')
        self.assertEqual(shards.coverage_gaps(out['sharded']), ([], False, []))

    def test_WHEN_one_file_is_unread_THEN_it_is_named(self):
        out = shards.merge(self.plan, [shard_report('s1', self.s1[1:]),
                                       shard_report('s2', self.s2),
                                       shard_report('seam', [])], root='/repo')
        self.assertEqual(shards.coverage_gaps(out['sharded']), ([self.s1[0]], False, []))

    def test_WHEN_the_exempt_list_claims_a_file_its_patterns_do_not_match_THEN_refused(self):
        out = shards.merge(self.plan, [shard_report('s1', self.s1),
                                       shard_report('s2', self.s2),
                                       shard_report('seam', [])], root='/repo')
        out['sharded']['exempt'].append(self.s1[0])
        with self.assertRaises(core.InspectorError):
            shards.coverage_gaps(out['sharded'])



class GivenTheSeededConfig(unittest.TestCase):
    def test_WHEN_installed_THEN_its_shard_section_says_what_the_code_defaults_to(self):
        import re
        import tomllib
        seed = (pathlib.Path(__file__).resolve().parents[4] / 'seeds' / 'aios.config.toml')
        if not seed.is_file():
            self.skipTest('the seed ships with chiron, not with an installed vault')
        text = seed.read_text(encoding='utf-8')
        section = re.search(r'^\[agents\.inspector\.shard\]\n(.*?)(?=^\[)', text, re.M | re.S)
        self.assertIsNotNone(section)
        self.assertEqual(tomllib.loads(section.group(1)), shards.DEFAULTS)


if __name__ == '__main__':
    unittest.main()
