"""Run with python3 -B -m unittest personal_pack.hub.test_records."""

import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest

from personal_pack.hub.records import delete_record, list_records, put_record


CLI = Path(__file__).resolve().parents[1] / 'scripts' / 'records.py'
DATA = dict(kind='study', title='统计学', body='复习 OLS', fields={'章节': [2, 3], 'done': False})


class RecordsTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.study = self.root / 'profiles' / 'study'
        self.fitness = self.root / 'profiles' / 'fitness'
        self.study.mkdir(parents=True)
        self.fitness.mkdir()

    def test_private_never_falls_back_or_upserts_foreign_ids(self):
        item = put_record(self.study, False, **DATA)
        for home, shared in [(self.root, False), (self.fitness, False), (self.study, True)]:
            with self.subTest(home=home, shared=shared):
                self.assertEqual(list_records(home, shared), [])
                self.assertFalse(delete_record(home, shared, item['id']))
                with self.assertRaises(ValueError):
                    put_record(home, shared, record_id=item['id'], **DATA)
        self.assertEqual(list_records(self.study, False), [item])

    def test_shared_is_local_to_one_root_and_separate_from_root_private(self):
        private = put_record(self.root, False, **DATA)
        shared = put_record(self.study, True, **DATA)
        self.assertEqual(private['author'], 'default')
        self.assertEqual(shared['author'], 'study')
        self.assertEqual(list_records(self.root, False), [private])
        self.assertEqual(list_records(self.root, True), [shared])
        self.assertEqual(list_records(self.fitness, True), [shared])
        with TemporaryDirectory() as other:
            self.assertEqual(list_records(Path(other), True), [])
        self.assertTrue(delete_record(self.fitness, True, shared['id']))
        self.assertFalse(delete_record(self.study, True, shared['id']))
        self.assertEqual(list_records(self.root, True), [])
        self.assertEqual(list_records(self.root, False), [private])

    def test_round_trip_query_and_replace(self):
        start = int(time.time())
        item = put_record(self.study, False, **DATA)
        self.assertEqual(item.keys(), DATA.keys() | {'id', 'updated_at', 'author'})
        self.assertTrue(start <= item['updated_at'] <= time.time())
        self.assertIsInstance(item['id'], str)
        for term in ('STUDY', '统计', 'ols', '章节'):
            self.assertEqual(list_records(self.study, False, term), [item])
        self.assertEqual(list_records(self.study, False, '%'), [])
        updated = put_record(self.study, False, record_id=item['id'], **{**DATA, 'fields': {'done': True}})
        self.assertEqual(updated['id'], item['id'])
        self.assertEqual(updated['fields'], {'done': True})
        self.assertEqual(list_records(self.study, False), [updated])

    def test_invalid_data_does_not_create_storage(self):
        for invalid in ({'kind': ' '}, {'title': ''}, {'title': 'a' * 257}, {'body': None},
                        {'fields': []}, {'fields': {1: 'bad key'}}, {'fields': {'n': float('nan')}},
                        {'fields': {'file': self.root}}, {'record_id': ''}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                put_record(self.study, False, **{**DATA, **invalid})
        with self.assertRaises(ValueError):
            list_records(self.study, 'false')
        with self.assertRaises(ValueError):
            list_records(Path('relative'), False)
        with self.assertRaises(ValueError):
            delete_record(self.study, False, '../bad')
        self.assertFalse((self.study / 'personal-data').exists())

    def test_storage_link_cannot_redirect_to_another_profile(self):
        put_record(self.study, False, **DATA)
        (self.fitness / 'personal-data').symlink_to(self.study / 'personal-data', target_is_directory=True)
        with self.assertRaises(ValueError):
            list_records(self.fitness, False)

    def test_cli_scope_and_consent(self):
        def run(*args, home=self.study, success=True):
            env = dict(os.environ, HERMES_HOME=str(home), HERMES_ROOT_HOME=str(self.fitness))
            proc = subprocess.run(
                [sys.executable, '-B', str(CLI), *args], env=env, cwd=self.root,
                input=json.dumps(DATA), text=True, capture_output=True, check=False,
            )
            self.assertEqual(proc.returncode, 0 if success else 2, proc.stderr)
            return json.loads(proc.stdout) if success else None

        private = run('put')
        self.assertEqual(run('list'), [private])
        self.assertEqual(run('list', home=self.fitness), [])
        run('list', '--profile', 'study', success=False)
        run('list', home='', success=False)
        run('put', '--shared', success=False)
        run('put', '--confirm-shared', success=False)
        run('put', '--shared', '--confirm', success=False)
        self.assertEqual(run('list', '--shared'), [])
        shared = run('put', '--shared', '--confirm-shared')
        run('delete', '--shared', shared['id'], success=False)
        self.assertEqual(run('list', '--shared', home=self.root), [shared])
        self.assertEqual(run('delete', '--shared', '--confirm-shared', shared['id']), {'deleted': True})
        self.assertEqual(run('list'), [private])
