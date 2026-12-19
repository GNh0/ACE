import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import check_public


class PublicTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.repo = self.home / 'repo'
        self.repo.mkdir()
        profile = self.home / 'profile'
        profile.mkdir()
        (profile / 'profile.json').write_text(json.dumps({'private_words': ['PRIVATE_FIXTURE_XYZ']}), encoding='utf-8')
        env = patch.multiple(check_public, ROOT=str(self.repo), HOME=str(self.home), PROFILE=str(profile))
        env.start()
        self.addCleanup(env.stop)
        self.git('init', '-q')

    def git(self, *args):
        subprocess.run(['git', '-C', str(self.repo), *args], check=True, capture_output=True)

    def check(self, *args):
        out = io.StringIO()
        err = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_public.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_staged_checks_index_not_worktree(self):
        path = self.repo / 'fixture file.txt'
        path.write_text('PRIVATE_FIXTURE_XYZ', encoding='utf-8')
        self.git('add', '--', path.name)
        path.write_text('safe', encoding='utf-8')
        code, out, _ = self.check('--staged')
        self.assertEqual(code, 1)
        self.assertIn('fixture file.txt:1: PRIVATE_FIXTURE_XYZ', out)
        self.assertEqual(self.check()[0], 0)
        path.unlink()
        self.assertEqual(self.check('--staged')[0], 1)
        path.write_text('safe', encoding='utf-8')
        self.git('add', '--', path.name)
        path.write_text('PRIVATE_FIXTURE_XYZ', encoding='utf-8')
        self.assertEqual(self.check('--staged')[0], 0)
        self.assertEqual(self.check()[0], 1)

    def test_git_failures_are_not_success(self):
        with patch.object(check_public, 'ROOT', str(self.repo / 'missing')):
            code, out, err = self.check('--staged')
        self.assertEqual(code, 1)
        self.assertIn('git failed', err)
        self.assertNotIn('OK', out)
        self.assertIn('diff --cached', err)
        self.assertEqual(len(err.splitlines()), 1)
        with patch.object(check_public, 'ROOT', str(self.home)):
            code, out, err = self.check('--staged')
        self.assertEqual(code, 1)
        self.assertIn('diff --cached', err)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertNotIn('OK', out)
        with patch.object(check_public, 'tracked', return_value=['missing.txt']):
            code, out, err = self.check('--staged')
        self.assertEqual(code, 1)
        self.assertIn('git failed', err)
        self.assertNotIn('OK', out)
        self.assertIn('show :0:missing.txt', err)
        self.assertEqual(len(err.splitlines()), 1)
        with patch.object(check_public.subprocess, 'run', side_effect=OSError('cannot start git\nmore details')):
            code, out, err = self.check('--staged')
        self.assertEqual(code, 1)
        self.assertIn('diff --cached', err)
        self.assertIn('cannot start git', err)
        self.assertEqual(len(err.splitlines()), 1)
        self.assertNotIn('OK', out)

    def test_staged_gitlink_does_not_hide_private_file(self):
        # Stage a submodule pointer without making a commit or fetching a submodule.
        self.git('update-index', '--add', '--cacheinfo', '160000,' + '1' * 40 + ',aaa-submodule')
        self.assertEqual(self.check('--staged')[0], 0)
        path = self.repo / 'zz-fixture.txt'
        path.write_bytes(b'safe\r\nPRIVATE_FIXTURE_XYZ\r\n')
        self.git('add', '--', path.name)
        code, out, err = self.check('--staged')
        self.assertEqual(code, 1)
        self.assertIn('zz-fixture.txt:2: PRIVATE_FIXTURE_XYZ', out)
        self.assertEqual(err, '')


if __name__ == '__main__':
    unittest.main()
