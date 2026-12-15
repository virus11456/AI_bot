"""Exercise the package checker with a local wheel metadata fixture."""
import base64
import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from check_runtime import check_package


class RuntimeTest(unittest.TestCase):
    def test_existing_missing_damaged_and_wrong_version(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(sys, 'path', [tmp, *sys.path]):
            info = Path(tmp) / 'samplechecker-1.0.dist-info'
            info.mkdir()
            (info / 'METADATA').write_text('Metadata-Version: 2.1\nName: samplechecker\nVersion: 1.0\n')
            digest = base64.urlsafe_b64encode(hashlib.sha256(b'test').digest()).decode().strip('=')
            (info / 'RECORD').write_text(f'sample.bin,sha256={digest},4\n')
            data = Path(tmp) / 'sample.bin'
            self.assertIn('missing', check_package('samplechecker', '1.0'))
            data.write_bytes(b'test')
            self.assertIsNone(check_package('samplechecker', '1.0'))
            self.assertIn('expected', check_package('samplechecker', '2.0'))
            data.write_bytes(b'bad!')
            self.assertIn('mismatch', check_package('samplechecker', '1.0'))


if __name__ == '__main__':
    unittest.main()
