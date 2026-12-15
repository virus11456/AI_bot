"""Offline installer tests with two tiny release archives."""
import hashlib
import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import models


class ModelTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'models'
        assets, self.archives = [], []
        for name in ('one', 'two'):
            folder = Path(tmp.name) / name
            folder.mkdir()
            (folder / 'weights').write_bytes(name.encode())
            data = io.BytesIO()
            with tarfile.open(fileobj=data, mode='w:bz2') as tf:
                tf.add(folder, arcname=name)
            self.archives.append(data.getvalue())
            assets.append(('test', name, hashlib.sha256(data.getvalue()).hexdigest(),
                           models.tree_digest(folder)))
        self.enterContext(patch.object(models, 'ASSETS', assets))
        self.fetch = self.enterContext(patch('models.urllib.request.urlopen'))

    def test_resume_and_verify_offline(self):
        self.fetch.side_effect = [io.BytesIO(self.archives[0]), TimeoutError(),
                                  io.BytesIO(self.archives[1])]
        with self.assertRaises(TimeoutError):
            models.install(self.root)
        self.assertEqual(list(self.root.iterdir()), [self.root / 'one'])
        models.install(self.root)
        models.install(self.root, check=True)
        self.assertEqual(self.fetch.call_count, 3)

    def test_missing_offline(self):
        with self.assertRaises(FileNotFoundError):
            models.install(self.root, check=True)
        self.assertFalse(self.root.exists())
        self.fetch.assert_not_called()

    def test_corrupt_archive(self):
        self.fetch.return_value = io.BytesIO(b'broken')
        with self.assertRaisesRegex(ValueError, 'archive checksum'):
            models.install(self.root)
        self.assertEqual(list(self.root.iterdir()), [])

    def test_existing_damage_never_overwritten(self):
        first = self.root / 'one'
        first.mkdir(parents=True)
        weights = first / 'weights'
        weights.write_bytes(b'bad')
        for check in (False, True):
            with self.assertRaisesRegex(ValueError, 'differ'):
                models.install(self.root, check)
        self.assertEqual(weights.read_bytes(), b'bad')
        self.fetch.assert_not_called()

    def test_renamed_or_extra_file(self):
        folder = self.root / 'one'
        folder.mkdir(parents=True)
        data = folder / 'weights'
        data.write_bytes(b'one')
        expected = models.tree_digest(folder)
        (folder / 'extra').write_bytes(b'')
        self.assertNotEqual(models.tree_digest(folder), expected)
        (folder / 'extra').unlink()
        data.rename(folder / 'other')
        self.assertNotEqual(models.tree_digest(folder), expected)

    def test_symlink_rejected(self):
        self.root.mkdir()
        (self.root / 'one').symlink_to(self.root.parent / 'one')
        with self.assertRaisesRegex(ValueError, 'directory'):
            models.install(self.root)
        self.fetch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
