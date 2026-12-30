"""The inspector's Azure DevOps adapter, against a fake transport and a fake git.

Nothing here touches the network or a repository: every request goes to `FakeAdo`, which
answers from fixtures and records what was sent, so the guards are asserted on what would
actually have reached Azure DevOps.
"""
from __future__ import annotations

import io
import json
import pathlib
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from http.client import IncompleteRead
from unittest import mock
from urllib.error import HTTPError

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2]))  # aiOS/tools, home of aios

from aios.inspector import pr as cli  # noqa: E402
from aios.inspector.client import core  # noqa: E402
from aios.inspector.client.ado import Ado, authorization, criteria_items, html_text, http  # noqa: E402

ME = 'dev@example.com'
CONFIG = {'ado': {'org': 'acme', 'project': 'Cargo App', 'repoName': 'mobile'},
          'agents': {'inspector': {'tracker': 'ado', 'releaseTargets': ['staging'],
                                   'releaseSources': ['development']}}}
RULES_TOML = '[naming]\nlevel = "medium"\n[string-punctuation]\nlevel = "low"\nceiling = "low"\n'
RULES = {'naming': {'level': 'medium'}, 'string-punctuation': {'level': 'low', 'ceiling': 'low'}}
REPO = '/Cargo%20App/_apis/git/repositories/mobile'
SIGNED = core.signature(ME)
HEAD = 'abc1234' + 'f' * 33     # what a report's `abc1234` names

PR7 = {'pullRequestId': 7, 'title': 'feat(5): x', 'description': 'Does x.', 'status': 'active',
       'createdBy': {'uniqueName': ME}, 'sourceRefName': 'refs/heads/feat/5-x',
       'targetRefName': 'refs/heads/development',
       'lastMergeSourceCommit': {'commitId': HEAD}, 'lastMergeTargetCommit': {'commitId': 'tgt1'},
       'lastMergeCommit': {'commitId': 'mrg1'}, 'repository': {'project': {'id': 'proj-id'}}}


class FakeAdo:
    """The REST API, answered from fixtures keyed by (method, path suffix)."""

    def __init__(self, answers=None):
        self.answers = {('GET', '/_apis/connectionData'): {'authenticatedUser': {
                            'properties': {'Account': {'$value': ME}}}},
                        ('GET', f'{REPO}/pullRequests/7'): PR7,
                        ('GET', f'{REPO}/pullRequests/7/workitems'): {'value': [{'id': '5'}]},
                        ('GET', f'{REPO}/pullRequests/7/threads'): {'value': []},
                        **(answers or {})}
        self.calls: list[tuple[str, str, object]] = []

    def __call__(self, method, url, body=None):
        self.calls.append((method, url, body))
        path = url.split('?', 1)[0]
        if method == 'PATCH' and path.split('/')[-2] == 'threads':
            return {'id': int(path.rsplit('/', 1)[1])}  # a real thread answers with itself
        for (m, suffix), answer in self.answers.items():
            if m == method and path.endswith(suffix):
                return answer
        return {}

    def writes(self):
        return [(m, u.split('?', 1)[0], b) for m, u, b in self.calls if m != 'GET']


class FakeGit:
    def __init__(self, diff='', names='lib/a.dart\n', root='/repo'):
        self.out = {'diff': diff, 'names': names, 'root': root}
        self.calls = []

    def __call__(self, *args, auth=None):
        self.calls.append((args, auth))
        if args[0] == 'merge-base':
            return 'base1\n'
        if args[0] == 'rev-parse':
            return self.out['root'] + '\n'
        if args[0] == 'diff':
            return self.out['names'] if '--name-only' in args else self.out['diff']
        return ''


def ado(fake=None, git=None):
    return Ado(CONFIG, request=fake or FakeAdo(), run_git=git or FakeGit(), auth=lambda: 'Basic x')


def finding(slug='bad name', severity='medium', rule='naming', path='lib/a.dart', line=3):
    return {'slug': slug, 'severity': severity, 'rule': rule, 'summary': f'{slug} summary',
            'fix': 'Rename it.', 'path': path, 'line': line}


def report(*findings):
    sends_back = any(core.SEVERITIES.index(f['severity']) <= 2 for f in findings)
    return {'pr': 7, 'ticket': '5', 'basis': '#5 AC1', 'tests': 'ran a, green',
            'recommendation': 'Waiting for author' if sends_back else 'Approve',
            'findings': list(findings), 'commit': 'abc1234'}


def thread(id, content, author=ME, status='active', path='/lib/a.dart', replies=()):
    return {'id': id, 'status': status,
            'threadContext': {'filePath': path} if path else None,
            'comments': [{'id': 1, 'content': content, 'author': {'uniqueName': author}},
                         *({'id': i + 2, 'content': r, 'author': {'uniqueName': 'x'}}
                           for i, r in enumerate(replies))]}


FOLLOW_UP = {'slug': 'rate limit', 'target': '#9', 'summary': 'a 429 next'}


def follow_up_thread(id=9, key='qa:followup:5:-:rate-limit', status='active'):
    return thread(id, core.render_follow_up(FOLLOW_UP, key, ME), status=status, path=None)


def content(write):
    """The text of a write: a new thread's first comment, or a comment sent or edited."""
    body = write[2]
    return body['comments'][0]['content'] if 'comments' in body else body.get('content', '')


def rendered(f):
    key = core.finding_key('5', f['path'], f['slug'])
    return core.render_finding(f, key, ME)


# ---------------------------------------------------------------- config and reads


class GivenTheConfig(unittest.TestCase):
    def test_WHEN_the_ado_section_is_incomplete_THEN_it_names_each_missing_key(self):
        with self.assertRaisesRegex(core.InspectorError, '`ado.project`, `ado.repoName`'):
            Ado({'ado': {'org': 'acme'}})

    def test_WHEN_the_tracker_is_ado_THEN_the_ado_adapter_is_built(self):
        self.assertIsInstance(cli.adapter_from_config(CONFIG), Ado)

    def test_WHEN_a_repoId_is_set_THEN_the_API_uses_it_and_the_web_link_the_name(self):
        client = Ado({'ado': {**CONFIG['ado'], 'repoId': 'r-1'}}, request=FakeAdo())
        self.assertTrue(client.repo_api.endswith('/git/repositories/r-1'))


class GivenAPullRequest(unittest.TestCase):
    def test_THEN_it_is_normalised_with_only_its_linked_work_items(self):
        pr = ado().pull_request(7)
        self.assertEqual((pr['base'], pr['head'], pr['head_sha'], pr['tickets']),
                         ('development', 'feat/5-x', HEAD, [5]))
        self.assertEqual(pr['url'], 'https://dev.azure.com/acme/Cargo%20App/_git/mobile/pullrequest/7')

    def test_WHEN_the_diff_is_asked_for_THEN_it_is_three_dot_from_namespaced_refs(self):
        git = FakeGit(diff='the diff')
        self.assertEqual(ado(git=git).diff(7), 'the diff')
        fetch = git.calls[0]
        self.assertEqual(fetch[1], 'Basic x')  # through the environment, never argv
        self.assertIn('+refs/heads/feat/5-x:refs/inspector/feat/5-x', fetch[0])
        self.assertEqual(git.calls[-1][0], ('diff', 'base1', 'refs/inspector/feat/5-x'))

    def test_THEN_any_line_of_a_changed_file_anchors_and_other_files_do_not(self):
        can = ado().anchors(7)
        self.assertTrue(can('lib/a.dart', 999))
        self.assertFalse(can('lib/b.dart', 1))


class GivenATokenInTheEnvironment(unittest.TestCase):
    def header(self, **env):
        with mock.patch.dict('os.environ', {'SYSTEM_ACCESSTOKEN': '',
                                            'AZURE_DEVOPS_EXT_PAT': '', **env}):
            return authorization()

    def test_WHEN_whitespace_surrounds_it_THEN_the_header_is_the_bare_one(self):
        self.assertEqual(self.header(SYSTEM_ACCESSTOKEN=' sekret\r\n'), 'Bearer sekret')
        self.assertEqual(self.header(AZURE_DEVOPS_EXT_PAT='sekret\n'),
                         self.header(AZURE_DEVOPS_EXT_PAT='sekret'))

    def test_WHEN_it_is_only_whitespace_THEN_it_counts_as_unset(self):
        self.assertEqual(self.header(SYSTEM_ACCESSTOKEN=' \n', AZURE_DEVOPS_EXT_PAT='sekret'),
                         self.header(AZURE_DEVOPS_EXT_PAT='sekret'))
        with mock.patch('aios.inspector.client.ado._keychain_pat', return_value='stored'):
            self.assertEqual(self.header(AZURE_DEVOPS_EXT_PAT=' \n'),
                             self.header(AZURE_DEVOPS_EXT_PAT='stored'))

    def test_WHEN_both_are_set_THEN_the_pipeline_token_wins(self):
        self.assertEqual(self.header(SYSTEM_ACCESSTOKEN='job', AZURE_DEVOPS_EXT_PAT='sekret'),
                         'Bearer job')

    def test_WHEN_a_header_cannot_carry_it_THEN_the_error_names_the_variable_only(self):
        for token in ('sek\nret', 'sek\u20acret'):
            with self.subTest(token=token), self.assertRaises(core.InspectorError) as refused:
                self.header(SYSTEM_ACCESSTOKEN=token)
            self.assertIn('SYSTEM_ACCESSTOKEN', str(refused.exception))
            self.assertNotIn('sek', str(refused.exception))


class GivenABrokenAnswer(unittest.TestCase):
    def answered(self, **read):
        resp = mock.MagicMock(status=200)
        resp.__enter__.return_value = resp
        resp.read.configure_mock(**read)
        with mock.patch.dict('os.environ', {'SYSTEM_ACCESSTOKEN': 'fake'}), \
                mock.patch('urllib.request.urlopen', return_value=resp):
            return http('GET', 'https://ado.test/x')

    def test_WHEN_it_is_cut_off_or_no_object_THEN_it_is_an_inspector_error(self):
        for read, why in (({'side_effect': IncompleteRead(b'{')}, 'broken answer'),
                          ({'return_value': b'null'}, 'no JSON object'),
                          ({'return_value': b'[]'}, 'no JSON object')):
            with self.subTest(read=read), self.assertRaisesRegex(core.InspectorError, why):
                self.answered(**read)

    def test_WHEN_an_error_answer_is_cut_off_THEN_it_still_names_the_status(self):
        body = mock.MagicMock()
        body.read.side_effect = IncompleteRead(b'{')
        gone = HTTPError('https://ado.test/x', 404, 'Not Found', None, body)
        with mock.patch.dict('os.environ', {'SYSTEM_ACCESSTOKEN': 'fake'}), \
                mock.patch('urllib.request.urlopen', side_effect=gone), \
                self.assertRaisesRegex(core.InspectorError, 'HTTP 404 .*broken answer'):
            http('GET', 'https://ado.test/x')

    def test_WHEN_it_is_an_object_or_empty_THEN_it_is_returned(self):
        self.assertEqual(self.answered(return_value=b'{"id": 1}'), {'id': 1})
        self.assertEqual(self.answered(return_value=b''), {})


class GivenAWorkItem(unittest.TestCase):
    def test_WHEN_it_comes_back_without_fields_THEN_it_is_an_inspector_error(self):
        for answer in ({}, {'fields': None}):
            fake = FakeAdo({('GET', '/_apis/wit/workitems/5'): answer})
            with self.subTest(answer=answer), \
                    self.assertRaisesRegex(core.InspectorError, 'without its fields'):
                ado(fake).ticket(5)

    def item(self, **fields):
        fake = FakeAdo({('GET', '/_apis/wit/workitems/5'): {'fields': {
            'System.Title': 'T', 'System.State': 'Active', 'System.Tags': 'a; b', **fields}}})
        return ado(fake).ticket(5)

    def test_WHEN_the_criteria_are_a_list_THEN_each_top_level_item_is_one_AC(self):
        item = self.item(**{'Microsoft.VSTS.Common.AcceptanceCriteria':
                            '<ol><li>one<ul><li>detail</li></ul></li><li>two &amp; more</li></ol>'})
        self.assertEqual(item['criteria'], ['one detail', 'two & more'])
        self.assertEqual(item['labels'], ['a', 'b'])

    def test_WHEN_they_are_gherkin_scenarios_THEN_each_scenario_is_one_AC(self):
        raw = ('<b>Scenario: first</b><ul><li>Given a, </li><li>When b, </li><li>Then c.</li></ul>\n'
               '<b>Scenario: second</b><ul><li>Given d</li></ul>')
        self.assertEqual(criteria_items(raw), ['Scenario: first Given a, When b, Then c.',
                                               'Scenario: second Given d'])

    def test_WHEN_the_criteria_are_prose_THEN_each_line_is_one_AC(self):
        self.assertEqual(criteria_items('<div>first</div><div>second</div>'), ['first', 'second'])

    def test_WHEN_there_are_no_criteria_THEN_None(self):
        self.assertIsNone(self.item()['criteria'])

    def test_WHEN_it_is_a_bug_THEN_its_repro_steps_are_in_the_body(self):
        item = self.item(**{'Microsoft.VSTS.TCM.ReproSteps': '<p>tap save</p>'})
        self.assertIn('## Repro steps\n\ntap save', item['body'])

    def test_WHEN_the_board_names_its_own_fields_THEN_each_is_in_the_body_under_its_heading(self):
        config = {**CONFIG, 'ado': {**CONFIG['ado'],
                                    'bodyFields': {'Custom.ActualResult': 'Actual result'}}}
        fake = FakeAdo({('GET', '/_apis/wit/workitems/5'): {'fields': {
            'Microsoft.VSTS.TCM.ReproSteps': '<p>tap save</p>',
            'Custom.ActualResult': '<p>a crash log</p>'}}})
        body = Ado(config, request=fake).ticket(5)['body']
        self.assertEqual(body, '## Repro steps\n\ntap save\n\n## Actual result\n\na crash log')

    def test_WHEN_bodyFields_is_not_a_table_of_headings_THEN_it_is_refused_by_name(self):
        for wrong in (['Custom.ActualResult'], {'Custom.ActualResult': ''}):
            with self.subTest(wrong), self.assertRaisesRegex(core.InspectorError, 'ado.bodyFields'):
                Ado({'ado': {**CONFIG['ado'], 'bodyFields': wrong}})

    def test_THEN_links_and_images_keep_their_targets(self):
        self.assertEqual(html_text('<p><a href="https://f.ig/x">design</a> <img src="s.png"></p>'),
                         'design (https://f.ig/x) [image] (s.png)')

    def test_WHEN_story_runs_THEN_the_criteria_are_numbered_from_the_field(self):
        fake = FakeAdo({('GET', '/_apis/wit/workitems/5'): {'fields': {
            'System.Title': 'T', 'Microsoft.VSTS.Common.AcceptanceCriteria': '<ul><li>a</li></ul>'}}})
        self.assertEqual(cli.story(ado(fake), 5)['acceptance_criteria'], {'#5 AC1': 'a'})

    def test_WHEN_a_task_has_no_criteria_THEN_story_returns_its_parents(self):
        fake = FakeAdo({
            ('GET', '/_apis/wit/workitems/9'): {'fields': {'System.Title': 'Task',
                                                           'System.Parent': 5}},
            ('GET', '/_apis/wit/workitems/5'): {'fields': {
                'System.Title': 'Story',
                'Microsoft.VSTS.Common.AcceptanceCriteria': '<ul><li>a</li><li>b</li></ul>'}}})
        told = cli.story(ado(fake), 9)
        self.assertEqual(told['acceptance_criteria'], {'#5 AC1': 'a', '#5 AC2': 'b'})
        self.assertEqual((told['number'], told['parent']['number'], told['parent']['title']),
                         (9, 5, 'Story'))
        self.assertIn("its parent #5's", told['reason'])
        self.assertEqual(told['basis_fingerprint'], cli.story(ado(fake), 5)['basis_fingerprint'])
        self.assertIn('fields=System.Parent', ' '.join(url for _, url, _ in fake.calls))

    def test_WHEN_it_has_criteria_of_its_own_THEN_the_parent_is_never_asked(self):
        fake = FakeAdo({('GET', '/_apis/wit/workitems/9'): {'fields': {
            'System.Title': 'Task', 'System.Parent': 5,
            'Microsoft.VSTS.Common.AcceptanceCriteria': '<ul><li>own</li></ul>'}}})
        told = cli.story(ado(fake), 9)
        self.assertEqual(told['acceptance_criteria'], {'#9 AC1': 'own'})
        self.assertNotIn('parent', told)
        self.assertEqual(len(fake.calls), 1)


class GivenTheRequiredBuild(unittest.TestCase):
    def build(self, context, status='approved', blocking=True):
        fake = FakeAdo({('GET', '/_apis/policy/evaluations'): {'value': [
            {'status': status, 'configuration': {'isBlocking': blocking},
             'context': {'buildId': 42, **context}}]}})
        client = ado(fake)
        return client.build(client.pull_request(7)), fake

    CURRENT = {'lastMergeSourceCommitId': HEAD, 'lastMergeTargetCommitId': 'tgt1',
               'lastMergeCommitId': 'mrg1'}

    def test_WHEN_it_validated_this_merge_THEN_approved_and_current(self):
        out, fake = self.build(self.CURRENT)
        self.assertEqual((out['state'], out['current'], out['build_id']), ('approved', True, 42))
        self.assertIn('artifactId=vstfs%3A%2F%2F%2FCodeReview%2FCodeReviewId%2Fproj-id%2F7',
                      fake.calls[-1][1])

    def test_WHEN_it_validated_an_older_head_THEN_not_current(self):
        out, _ = self.build({**self.CURRENT, 'lastMergeSourceCommitId': 'old'})
        self.assertEqual((out['state'], out['current']), ('approved', False))

    def test_WHEN_it_was_rejected_THEN_failed(self):
        self.assertEqual(self.build(self.CURRENT, status='rejected')[0]['state'], 'failed')

    def test_WHEN_no_blocking_policy_carries_a_build_THEN_none(self):
        self.assertEqual(self.build(self.CURRENT, blocking=False)[0]['state'], 'none')


class GivenTheTemplate(unittest.TestCase):
    def test_THEN_it_is_found_where_azure_devops_looks(self):
        with tempfile.TemporaryDirectory() as root:
            (pathlib.Path(root) / '.azuredevops').mkdir()
            (pathlib.Path(root) / '.azuredevops' / 'Pull_Request_Template.md').write_text('## A\n')
            self.assertEqual(ado(git=FakeGit(root=root)).template(), '## A\n')

    def test_WHEN_there_is_none_THEN_None(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertIsNone(ado(git=FakeGit(root=root)).template())


# ---------------------------------------------------------------- posts


class GivenThreadsOnThePr(unittest.TestCase):
    def test_WHEN_another_account_planted_our_key_THEN_it_is_not_ours(self):
        key = 'qa:5:lib/a.dart:bad-name'
        fake = FakeAdo({('GET', f'{REPO}/pullRequests/7/threads'): {'value': [
            thread(1, f'x <!-- {key} -->'),
            thread(2, f'y <!-- {key} -->', author='colleague@example.com'),
            thread(3, 'a human question'),
            {'id': 4, 'status': 'active', 'comments': [{'id': 1, 'commentType': 'system'}]},
            thread(5, '<!-- qa:summary:7 -->', status='closed', path=None),
        ]}})
        mine = ado(fake).mine(7)
        self.assertEqual([(p.thread, p.anchored, p.resolved) for p in mine],
                         [('1', True, False), ('5', False, True)])


class GivenThreadsToRead(unittest.TestCase):
    def test_THEN_people_are_listed_and_ours_flagged_but_not_system_or_deleted_threads(self):
        human = thread(2, 'Why not reuse it?\nSecond line.', author='ann@example.com', replies=['Done.'])
        human['comments'].append({'id': 9, 'content': 'withdrawn', 'isDeleted': True})
        human['threadContext']['rightFileStart'] = {'line': 12}
        fake = FakeAdo({('GET', f'{REPO}/pullRequests/7/threads'): {'value': [
            thread(1, 'x <!-- qa:5:lib/a.dart:bad-name -->', status='fixed'), human,
            {'id': 3, 'status': 'active', 'comments': [
                {'id': 1, 'commentType': 'system', 'content': 'Ann voted 10'}]},
            {**thread(4, 'gone', author='ann@example.com'), 'isDeleted': True}]}})
        found = ado(fake).threads(7)
        self.assertEqual([(t['id'], t['mine'], t['status']) for t in found],
                         [('1', True, 'fixed'), ('2', False, 'active')])
        self.assertEqual((found[1]['path'], found[1]['line']), ('lib/a.dart', 12))
        self.assertEqual(found[1]['comments'], [
            {'author': 'ann@example.com', 'content': 'Why not reuse it?\nSecond line.'},
            {'author': 'x', 'content': 'Done.'}])
        self.assertEqual(fake.writes(), [])


class GivenAPlanToApply(unittest.TestCase):
    def apply(self, rep, threads=()):
        fake = FakeAdo({('GET', f'{REPO}/pullRequests/7/threads'): {'value': list(threads)}})
        client = ado(fake)
        pr = client.pull_request(7)
        plan = core.plan_sync(rep, 7, ME, client.mine(7), client.anchors(7), RULES,
                              client.PR_THREADS)
        return client.apply(pr, plan), fake.writes()

    def test_WHEN_a_finding_is_new_THEN_a_thread_anchors_with_a_leading_slash(self):
        done, writes = self.apply(report(finding()))
        method, url, body = writes[0]
        self.assertEqual((method, url.endswith('/pullRequests/7/threads')), ('POST', True))
        self.assertEqual(body['threadContext']['filePath'], '/lib/a.dart')
        self.assertEqual(body['status'], 'active')
        self.assertIn('summary posted', done)

    def test_WHEN_the_rule_has_a_ceiling_THEN_the_thread_lands_closed(self):
        _, writes = self.apply(report(finding(severity='low', rule='string-punctuation')))
        self.assertEqual(writes[0][2]['status'], 'closed')

    def test_WHEN_a_finding_is_gone_THEN_one_reply_and_the_thread_is_fixed(self):
        _, writes = self.apply(report(), [thread(9, rendered(finding()))])
        self.assertEqual(writes[0][1].rsplit('/', 2)[-2:], ['9', 'comments'])
        self.assertIn('No longer reproduces as of `abc1234`', writes[0][2]['content'])
        self.assertEqual((writes[1][0], writes[1][2]), ('PATCH', {'status': 'fixed'}))

    def test_WHEN_a_finding_we_fixed_comes_back_THEN_it_is_reactivated_with_a_reply(self):
        gone = f'No longer reproduces as of `old`.\n\n{SIGNED}'
        _, writes = self.apply(report(finding()),
                               [thread(9, rendered(finding()), status='fixed', replies=[gone])])
        self.assertEqual(writes[0][2], {'status': 'active'})
        self.assertIn('Reproduces again', writes[1][2]['content'])

    def test_WHEN_the_author_marked_it_fixed_and_it_still_reproduces_THEN_reactivated(self):
        done, writes = self.apply(report(finding()),
                                  [thread(9, rendered(finding()), status='fixed')])
        self.assertEqual(writes[0][2], {'status': 'active'})
        self.assertIn('Still reproduces as of `abc1234`', writes[1][2]['content'])
        self.assertIn('reopened qa:5:lib/a.dart:bad-name', done)

    def test_WHEN_the_author_declined_it_THEN_the_thread_is_left_alone(self):
        for status in ('wontFix', 'byDesign', 'closed'):
            with self.subTest(status=status):
                _, writes = self.apply(report(finding()),
                                       [thread(9, rendered(finding()), status=status)])
                self.assertEqual([w for w in writes if '/threads/9' in w[1]], [])

    def test_WHEN_marked_fixed_again_after_still_reproduces_THEN_left_alone(self):
        still = f'Still reproduces as of `old`.\n\n{SIGNED}'
        _, writes = self.apply(report(finding()), [thread(
            9, rendered(finding()), status='fixed', replies=[still, 'it is fine, really'])])
        self.assertEqual([w for w in writes if '/threads/9' in w[1]], [])

    def test_WHEN_the_finding_changed_THEN_the_lead_comment_is_edited_in_place(self):
        _, writes = self.apply(report({**finding(), 'summary': 'sharper'}),
                               [thread(9, rendered(finding()))])
        self.assertEqual((writes[0][0], writes[0][1].rsplit('/', 3)[-3:]),
                         ('PATCH', ['9', 'comments', '1']))

    def test_WHEN_the_summary_is_unchanged_THEN_nothing_is_written(self):
        body = core.render_summary(report(), core.summary_key(7), ME, [])
        _, writes = self.apply(report(), [thread(5, body, path=None)])
        self.assertEqual(writes, [])

    def test_WHEN_a_status_patch_changes_nothing_THEN_it_is_an_error_not_a_claim(self):
        class Silent(FakeAdo):  # Azure DevOps on a thread id that does not exist
            def __call__(self, method, url, body=None):
                return {}

        fake = Silent()
        post = core.Posted('qa:5:x:y', '1', 'b', True, False, '9', ['b'])
        with self.assertRaisesRegex(core.InspectorError, 'thread does not exist'):
            ado(fake)._status(7, post, 'fixed')

    # ---- threads on the PR as a whole

    def test_WHEN_a_finding_has_no_line_THEN_it_gets_an_open_thread_on_the_PR(self):
        for place in ({'path': None, 'line': None}, {'path': 'docs/b.md', 'line': 4}):
            with self.subTest(place=place):
                _, writes = self.apply(report({**finding(), **place}))
                self.assertNotIn('threadContext', writes[0][2])
                self.assertEqual(writes[0][2]['status'], 'active')
                self.assertNotIn('outside the diff', content(writes[1]))
                self.assertEqual('At `docs/b.md:4`.' in content(writes[0]), bool(place['path']))

    def test_WHEN_that_finding_is_report_only_THEN_its_thread_lands_closed(self):
        _, writes = self.apply(report(finding(severity='low', rule='string-punctuation',
                                              path=None, line=None)))
        self.assertEqual(writes[0][2]['status'], 'closed')

    def test_WHEN_a_thread_on_the_PR_is_still_true_THEN_a_rerun_writes_nothing_to_it(self):
        f = {**finding(), 'path': 'docs/b.md', 'line': 4}
        key = core.finding_key('5', f['path'], f['slug'])
        old = thread(9, core.render_finding(f, key, ME, anchored=False), path=None)
        _, writes = self.apply(report(f), [old])
        self.assertEqual([content(w)[:5] for w in writes], ['## QA'])

    def test_WHEN_its_finding_is_gone_THEN_the_thread_on_the_PR_is_answered_and_fixed(self):
        old = thread(9, rendered(finding(path='', line=None)), path=None)
        _, writes = self.apply(report(), [old])
        self.assertIn('No longer reproduces', writes[0][2]['content'])
        self.assertEqual(writes[1][2], {'status': 'fixed'})

    def test_WHEN_its_finding_became_a_note_THEN_the_thread_on_the_PR_closes(self):
        f = finding(path='', line=None)
        _, writes = self.apply(report({**f, 'severity': 'note'}),
                               [thread(9, rendered(f), path=None)])
        self.assertIn('Now a note as of', writes[1][2]['content'])
        self.assertEqual(writes[2][2], {'status': 'closed'})

    def test_WHEN_a_follow_up_is_new_THEN_its_own_thread_names_the_target(self):
        for place, anchored in (({}, False), ({'path': 'lib/a.dart', 'line': 3}, True),
                                ({'path': 'lib/z.dart', 'line': 3}, False)):
            with self.subTest(place=place):
                _, writes = self.apply({**report(), 'follow_ups': [{**FOLLOW_UP, **place}]})
                self.assertIn('**Follow-up → #9** — a 429 next', content(writes[0]))
                self.assertIn(f'<!-- qa:followup:5:{place.get("path", "-")}:rate-limit -->',
                              content(writes[0]))
                self.assertEqual('threadContext' in writes[0][2], anchored)
                self.assertEqual('At `lib/z.dart:3`.' in content(writes[0]),
                                 place.get('path') == 'lib/z.dart')
                self.assertEqual(writes[0][2]['status'], 'active')
                self.assertIn('**1 follow-up(s) not yet acknowledged**', content(writes[1]))
                self.assertNotIn('### Follow-ups', content(writes[1]))

    def test_WHEN_a_later_report_leaves_a_follow_up_out_THEN_it_stays_open_and_counted(self):
        _, writes = self.apply(report(), [follow_up_thread(), follow_up_thread(
            id=10, key='qa:followup:5:-:done', status='closed')])
        self.assertEqual(len(writes), 1)
        self.assertIn('**1 follow-up(s) not yet acknowledged**', content(writes[0]))

    def test_WHEN_a_follow_up_is_reported_again_THEN_its_thread_is_kept_open_or_closed(self):
        for status, ticket in (('active', '5'), ('closed', '5'), ('active', 'none')):
            with self.subTest(status=status, ticket=ticket):
                old = follow_up_thread(status=status, key=f'qa:followup:{ticket}:-:rate-limit')
                _, writes = self.apply({**report(), 'follow_ups': [FOLLOW_UP]}, [old])
                self.assertFalse([w for w in writes if 'status' in w[2] and w[0] == 'PATCH'])
                self.assertEqual([w for w in writes if w[0] == 'POST'], writes[-1:])
                self.assertEqual('not yet acknowledged' in content(writes[-1]), status == 'active')

    def test_WHEN_a_follow_up_changed_THEN_its_thread_is_rewritten(self):
        _, writes = self.apply({**report(), 'follow_ups': [{**FOLLOW_UP, 'target': '#12'}]},
                               [follow_up_thread()])
        self.assertEqual(writes[0][0], 'PATCH')
        self.assertIn('Follow-up → #12', writes[0][2]['content'])

    def test_WHEN_the_file_later_enters_the_diff_THEN_threads_on_the_PR_are_left_as_they_are(self):
        f, fu = finding(), {**FOLLOW_UP, 'path': 'lib/a.dart', 'line': 3}
        key, fu_key = 'qa:5:lib/a.dart:bad-name', 'qa:followup:5:lib/a.dart:rate-limit'
        _, writes = self.apply({**report(f), 'follow_ups': [fu]}, [
            thread(9, core.render_finding(f, key, ME, anchored=False), path=None),
            thread(10, core.render_follow_up(fu, fu_key, ME, anchored=False), path=None)])
        self.assertEqual([content(w)[:5] for w in writes], ['## QA'])

    def test_WHEN_a_path_has_a_space_THEN_a_rerun_finds_its_thread(self):
        for path in ('docs/my note.md', 'lib/a > b.md', 'PR body'):
            with self.subTest(path=path):
                f, fu = finding(path=path), {**FOLLOW_UP, 'path': path}
                rep = {**report(f), 'follow_ups': [fu]}
                _, first = self.apply(rep)
                old = [thread(i, content(w), path=None) for i, w in enumerate(first)]
                self.assertEqual(self.apply(rep, old)[1], [])

    def test_WHEN_a_post_quotes_a_marker_THEN_a_rerun_still_finds_it(self):
        for quoted in ('`<!-- qa:<ticket>:<path>:<slug> -->`', '`<!-- qa:5:a:b -->`',
                       'the regex `<!-- qa:` stops before `-->`'):
            with self.subTest(quoted=quoted):
                rep = {**report({**finding(), 'why': quoted}), 'checked': [quoted],
                       'follow_ups': [{**FOLLOW_UP, 'summary': quoted}]}
                _, first = self.apply(rep)
                old = [thread(i, content(w), path=(w[2].get('threadContext') or {}).get('filePath'))
                       for i, w in enumerate(first)]
                self.assertEqual(len(old), 3)
                self.assertEqual(self.apply(rep, old)[1], [])

    def test_WHEN_a_human_mentions_the_marker_THEN_their_thread_is_not_ours(self):
        for text in ('Document `<!-- qa:<ticket>:<path>:<slug> -->` here',
                     'the regex `<!-- qa:` stops before `-->`'):
            with self.subTest(text=text):
                _, writes = self.apply(report(), [thread(9, text)])
                self.assertEqual([content(w)[:5] for w in writes], ['## QA'])

    def test_WHEN_an_anchored_follow_up_is_reported_again_THEN_nothing_is_written_to_it(self):
        fu = {**FOLLOW_UP, 'path': 'lib/a.dart', 'line': 3}
        old = thread(9, core.render_follow_up(fu, 'qa:followup:5:lib/a.dart:rate-limit', ME))
        _, writes = self.apply({**report(), 'follow_ups': [fu]}, [old])
        self.assertEqual([content(w)[:5] for w in writes], ['## QA'])

    def test_WHEN_a_changed_file_has_a_space_in_its_name_THEN_it_anchors(self):
        can = ado(git=FakeGit(names='docs/my note.md\nlib/a.dart\n')).anchors(7)
        self.assertTrue(can('docs/my note.md', 1))
        self.assertFalse(can('note.md', 1))

    def test_WHEN_a_finding_and_a_follow_up_share_path_and_slug_THEN_they_stay_apart(self):
        f = finding(slug='rate limit', path=None, line=None)
        _, writes = self.apply(report(f), [follow_up_thread()])
        self.assertIn('qa:5:-:rate-limit', content(writes[0]))
        self.assertFalse([w for w in writes if '/threads/9' in w[1]])

    def test_THEN_nothing_sent_could_be_a_vote_or_a_work_item_write(self):
        _, writes = self.apply(report(finding()), [thread(8, rendered(finding(slug='gone')))])
        for _, url, _ in writes:
            self.assertNotIn('/reviewers', url)
            self.assertNotIn('/wit/', url)


# ---------------------------------------------------------------- the CLI


def run_cli(argv, client):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv, client, CONFIG)
    return code, out.getvalue(), err.getvalue()


class GivenTheCli(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        (self.dir / 'rules.toml').write_text(RULES_TOML)
        patch = mock.patch.object(cli.grading, 'RULES_PATH', self.dir / 'rules.toml')
        patch.start()
        self.addCleanup(patch.stop)

    def write(self, rep):
        path = self.dir / 'findings-7.json'
        path.write_text(json.dumps(rep))
        return str(path)

    def test_WHEN_the_PR_merges_a_release_source_THEN_sync_refuses(self):
        fake = FakeAdo({('GET', f'{REPO}/pullRequests/7'):
                        {**PR7, 'sourceRefName': 'refs/heads/development',
                         'targetRefName': 'refs/heads/main'}})
        code, _, err = run_cli(['sync', '--pr', '7', '--report', self.write(report())], ado(fake))
        self.assertEqual(code, 1)
        self.assertIn('release integration (merges development)', err)
        self.assertEqual(fake.writes(), [])

    def test_WHEN_the_report_passes_THEN_findings_and_summary_are_posted(self):
        fake = FakeAdo()
        code, out, err = run_cli(['sync', '--pr', '7', '--report', self.write(report(finding()))],
                                 ado(fake))
        self.assertEqual(code, 0, err)
        self.assertIn('posted qa:5:lib/a.dart:bad-name', out)
        self.assertEqual(len(fake.writes()), 2)
        self.assertIn(f'**Reviewed commit:** `{HEAD}` — Waiting for author\n',
                      fake.writes()[1][2]['comments'][0]['content'])

    def test_WHEN_the_PR_moved_on_since_the_review_THEN_nothing_is_posted(self):
        fake = FakeAdo({('GET', f'{REPO}/pullRequests/7'):
                        {**PR7, 'lastMergeSourceCommit': {'commitId': 'b' * 40}}})
        code, _, err = run_cli(['sync', '--pr', '7', '--report', self.write(report())], ado(fake))
        self.assertEqual(code, 1)
        self.assertIn('but the PR is at bbbbbbbbbbbb', err)
        self.assertEqual(fake.writes(), [])

    def test_WHEN_a_review_is_posted_THEN_verdict_reads_it_back(self):
        summary = core.render_summary({**report(), 'commit': HEAD}, core.summary_key(7), ME, [])
        fake = FakeAdo({('GET', f'{REPO}/pullRequests/7/threads'):
                        {'value': [thread(5, summary, status='closed', path=None)]}})
        code, out, err = run_cli(['verdict', '--pr', '7'], ado(fake))
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out), {'pr': 7, 'recommendation': 'Approve', 'commit': HEAD,
                                           'head': HEAD, 'current': True})

    def test_WHEN_the_report_has_no_line_to_anchor_to_THEN_sync_posts_threads_on_the_PR(self):
        fake = FakeAdo()
        rep = {**report(finding(path=None, line=None)), 'follow_ups': [FOLLOW_UP]}
        code, out, err = run_cli(['sync', '--pr', '7', '--report', self.write(rep)], ado(fake))
        self.assertEqual(code, 0, err)
        self.assertIn('posted qa:5:-:bad-name', out)
        self.assertIn('posted qa:followup:5:-:rate-limit', out)
        self.assertEqual(len(fake.writes()), 3)

    def test_WHEN_no_work_item_is_linked_THEN_body_says_so_in_ado_terms(self):
        with tempfile.TemporaryDirectory() as root:
            (pathlib.Path(root) / 'pull_request_template.md').write_text('## What\n')
            fake = FakeAdo({('GET', f'{REPO}/pullRequests/7/workitems'): {'value': []},
                            ('GET', f'{REPO}/pullRequests/7'): {**PR7, 'description': '## What\nx'}})
            code, out, _ = run_cli(['body', '--pr', '7'], ado(fake, FakeGit(root=root)))
        self.assertEqual(code, 0)
        problems = json.loads(out)
        self.assertEqual([p['rule'] for p in problems], ['missing-work-item'])
        self.assertIn('Work items', problems[0]['fix'])


if __name__ == '__main__':
    unittest.main()
