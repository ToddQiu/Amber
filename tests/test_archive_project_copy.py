import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts import archive_project_copy as archive


class ArchiveCopyTests(unittest.TestCase):
    def test_round_trip_is_lossless_and_source_is_never_deleted(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(archive, 'ROOT', Path(temporary)):
            root = Path(temporary)
            source = root / 'dist' / 'old'
            source.mkdir(parents=True)
            content = bytes(range(256)) * 500
            (source / 'data.bin').write_bytes(content)
            (source / 'empty').mkdir()
            target = root / 'dist' / 'old.zip'
            result = archive.pack(source, target)
            self.assertTrue(result['verified'])
            self.assertEqual((source / 'data.bin').read_bytes(), content)
            with zipfile.ZipFile(target) as bundle:
                self.assertEqual(bundle.read('old/data.bin'), content)
                self.assertIn('old/empty/', bundle.namelist())
            self.assertEqual(archive.pack(source, target), result)
            (source / 'data.bin').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'content differs'):
                archive.pack(source, target)
            (source / 'extra').write_bytes(b'new')
            with self.assertRaisesRegex(ValueError, 'file list differs'):
                archive.pack(source, target)

    def test_live_data_and_nested_destination_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary, patch.object(archive, 'ROOT', Path(temporary)):
            root = Path(temporary)
            for name in ('data', 'src', 'dist/old'):
                folder = root / name
                folder.mkdir(parents=True)
                with self.assertRaises(ValueError):
                    archive.pack(folder, folder / 'copy.zip')
