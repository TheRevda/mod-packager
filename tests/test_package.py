import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from unittest.mock import patch

from examples.create_sample import create
from modpack.package import PackageError, build, load, safe_name, verify

ROOT = Path(__file__).parents[1]


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.manifest = create(self.root / 'project')

    def tearDown(self):
        self.folder.cleanup()

    def edit(self, change):
        data = json.loads(self.manifest.read_text())
        change(data)
        self.manifest.write_text(json.dumps(data), encoding='utf-8')

    def test_sample_metadata_and_dependency_validation(self):
        pack, _ = load(self.manifest)
        audio = next(asset for asset in pack['assets'] if asset['kind'] == 'audio')
        self.assertEqual(audio['metadata']['sample_rate'], 22050)
        self.assertEqual(audio['metadata']['frames'], 2205)

    def test_build_is_byte_reproducible_and_verifiable(self):
        first, second = self.root / 'first.zip', self.root / 'second.zip'
        a, b = build(self.manifest, first), build(self.manifest, second)
        self.assertEqual(a['sha256'], b['sha256'])
        self.assertEqual(first.read_bytes(), second.read_bytes())
        self.assertTrue(verify(first)['verified'])

    def test_missing_dependency_and_cycles(self):
        original = self.manifest.read_text()
        self.edit(lambda data: data['assets'][0].update(depends_on=['missing']))
        with self.assertRaisesRegex(PackageError, 'missing dependency'):
            load(self.manifest)
        self.manifest.write_text(original)
        self.edit(lambda data: data['assets'][1].update(depends_on=['runner_data']))
        with self.assertRaisesRegex(PackageError, 'cycle'):
            load(self.manifest)

    def test_nonportable_and_traversal_paths(self):
        for name in ('../outside.json', '/root/data.json', 'C:/data.json', 'assets\\data.json', 'assets//data.json', 'assets/CON.json', 'assets/data.json.', 'package-index.json'):
            with self.subTest(name=name), self.assertRaises(PackageError):
                safe_name(name)

    def test_case_collisions_are_rejected(self):
        self.edit(lambda data: data['assets'].append({'id':'other_data','path':'ASSETS/CREATURE.JSON','kind':'data'}))
        with self.assertRaisesRegex(PackageError, 'Duplicate'):
            load(self.manifest)

    def test_missing_asset_is_reported(self):
        (self.manifest.parent / 'assets/creature.json').unlink()
        with self.assertRaisesRegex(PackageError, 'missing'):
            load(self.manifest)

    def test_invalid_json_and_truncated_audio(self):
        source = self.manifest.parent / 'assets/creature.json'
        source.write_text('{"damage": NaN}')
        with self.assertRaisesRegex(PackageError, 'Non-finite'):
            load(self.manifest)
        source.write_text('{}')
        audio = self.manifest.parent / 'assets/footstep.wav'
        audio.write_bytes(audio.read_bytes()[:50])
        with self.assertRaisesRegex(PackageError, 'truncated'):
            load(self.manifest)

    def test_source_cannot_be_overwritten(self):
        original = self.manifest.read_bytes()
        with self.assertRaisesRegex(PackageError, 'overwrite'):
            build(self.manifest, self.manifest)
        self.assertEqual(self.manifest.read_bytes(), original)

    def test_tampered_archive_is_rejected(self):
        path = self.root / 'package.zip'
        build(self.manifest, path)
        with zipfile.ZipFile(path) as source:
            entries = {name: source.read(name) for name in source.namelist()}
        entries['assets/creature.json'] = b'{"health":999}'
        with zipfile.ZipFile(path, 'w') as destination:
            for name, content in entries.items():
                destination.writestr(name, content)
        with self.assertRaisesRegex(PackageError, 'mismatch'):
            verify(path)

    def test_extra_archive_entry_is_rejected(self):
        path = self.root / 'package.zip'
        build(self.manifest, path)
        with zipfile.ZipFile(path, 'a') as archive:
            archive.writestr('unlisted.json', '{}')
        with self.assertRaisesRegex(PackageError, 'unlisted'):
            verify(path)

    def test_forged_dependency_index_is_rejected(self):
        path = self.root / 'package.zip'
        build(self.manifest, path)
        with zipfile.ZipFile(path) as source:
            entries = {name: source.read(name) for name in source.namelist()}
        index = json.loads(entries['package-index.json'])
        index['assets'][0]['depends_on'] = ['nonexistent']
        entries['package-index.json'] = json.dumps(index).encode()
        with zipfile.ZipFile(path, 'w') as destination:
            for name, content in entries.items():
                destination.writestr(name, content)
        with self.assertRaisesRegex(PackageError, 'dependency'):
            verify(path)

    def test_asset_size_limit_is_enforced(self):
        with patch('modpack.package.MAX_FILE', 10):
            with self.assertRaisesRegex(PackageError, 'exceeds'):
                load(self.manifest)

    def test_symlink_escape_is_rejected(self):
        outside = self.root / 'outside.json'
        outside.write_text('{}')
        source = self.manifest.parent / 'assets/creature.json'
        source.unlink()
        try:
            source.symlink_to(outside)
        except OSError:
            self.skipTest('Creating symlinks requires privileges on this Windows installation')
        with self.assertRaisesRegex(PackageError, 'escapes'):
            load(self.manifest)

    def test_cli_invalid_manifest_exits_cleanly(self):
        self.manifest.write_text('{broken')
        result = subprocess.run([sys.executable, '-m', 'modpack', 'check', str(self.manifest)], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 2)
        self.assertIn('Invalid manifest', result.stderr)
        self.assertNotIn('Traceback', result.stderr)


if __name__ == '__main__':
    unittest.main()
