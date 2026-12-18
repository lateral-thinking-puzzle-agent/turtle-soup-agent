import hashlib
from pathlib import Path
import tempfile
import unittest

from src.frozen_results import verify_hashes


class FrozenResultTests(unittest.TestCase):
    def test_only_completed_trials_may_use_hash_matching_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            archive=root/'archive'
            archive.mkdir()
            (root/'source.py').write_text('new')
            (archive/'source.py').write_text('old')
            expected={'source.py':hashlib.sha256(b'old').hexdigest()}
            self.assertEqual(verify_hashes(root,expected,archive,complete=True),['source.py'])
            with self.assertRaises(ValueError):verify_hashes(root,expected,archive,complete=False)
            (archive/'source.py').write_text('tampered')
            with self.assertRaises(ValueError):verify_hashes(root,expected,archive,complete=True)
