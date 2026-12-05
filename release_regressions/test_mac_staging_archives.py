"""Regression for first-step Mac package review; never runs the package."""
from hashlib import sha256
from io import BytesIO
import gzip
import plistlib
from pathlib import Path
import tempfile
import tarfile
import unittest
import zipfile

from mac_staging_archives import BINARIES, DIRECTORIES, FILES, MARKER, PAYLOAD_FILES, TAR
from mac_staging_archives import validate_staging_zip, prepare_admin_install_plan, stage_admin_handoff, apply_reviewed_layout
from launcher_policy_relay import expected_mac_policy_service_spec


SOURCE = '1' * 40


def fixture(*, marker=MARKER, source=SOURCE, cpu=None, excluded=None, daemon=None):
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as pack:
        for name in sorted(DIRECTORIES):
            member = tarfile.TarInfo(name)
            member.type = tarfile.DIRTYPE
            pack.addfile(member)
        for name in sorted(FILES - {excluded}):
            member = tarfile.TarInfo(name)
            member.mode = 0o755 if name in BINARIES else 0o644
            data = (cpu if cpu is not None else b'\xcf\xfa\xed\xfe\x0c\x00\x00\x01'
                    ) if name in BINARIES else b'local fixture'
            if name.endswith("/org.pokadot.paper-release.plist"):
                data = plistlib.dumps(expected_mac_policy_service_spec() if daemon is None else daemon)
            member.size = len(data)
            pack.addfile(member, BytesIO(data))
    payload = {TAR: gzip.compress(stream.getvalue()), 'source.sha': (source + '\n').encode(),
               'STAGING_ONLY': marker}
    payload['SHA256SUMS'] = ''.join(sha256(payload[name]).hexdigest() + '  ' + name + '\n'
                                    for name in PAYLOAD_FILES)
    out = BytesIO()
    with zipfile.ZipFile(out, 'w') as archive:
        for name, data in payload.items():
            archive.writestr(name, data)
    return out.getvalue()


def digest(raw):
    return 'sha256:' + sha256(raw).hexdigest()


class StagingArchiveTests(unittest.TestCase):
    def test_correct_package_is_never_approval(self):
        raw = fixture()
        self.assertEqual(validate_staging_zip(raw, digest(raw), SOURCE),
                         'C11_MAC_STAGING_BYTES_VERIFIED_NOT_AUTHORIZED')

    def test_admin_plan_is_fixed_on_demand_and_grants_nothing(self):
        raw = fixture()
        result = prepare_admin_install_plan(raw, digest(raw), SOURCE)
        spec = result['launchd']
        self.assertEqual(spec['Program'], '/Library/Application Support/Pokadot/PaperRelease.app/Contents/MacOS/paper-release-policy')
        self.assertNotIn('BundleProgram', spec)
        self.assertFalse(spec['RunAtLoad'])
        self.assertFalse(result['install_authorized'])
        self.assertFalse(result['start_authorized'])
        self.assertSetEqual(set(result['files']), FILES)
        self.assertEqual(result['archive_digest'], digest(raw))

    def test_admin_plan_rejects_malformed_launchd_even_with_exact_zip_digest(self):
        spec = expected_mac_policy_service_spec()
        for malformed in (
                dict(spec, RunAtLoad=True), dict(spec, Program='/bin/sh'),
                dict(spec, Sockets={}), dict(spec, UserName='ignored'),
                dict(spec, BundleProgram='Contents/MacOS/something-else')):
            raw = fixture(daemon=malformed)
            with self.subTest(fields=malformed.keys()), self.assertRaisesRegex(ValueError, 'DAEMON_SPEC'):
                prepare_admin_install_plan(raw, digest(raw), SOURCE)

    def test_admin_handoff_copies_exact_payload_to_disposable_layout_only(self):
        raw = fixture()
        with tempfile.TemporaryDirectory() as parent:
            before = set(Path(parent).iterdir())
            with self.assertRaisesRegex(ValueError, 'ZIP_DIGEST'):
                stage_admin_handoff(raw, 'sha256:'+'0'*64, SOURCE, Path(parent))
            self.assertEqual(set(Path(parent).iterdir()), before)
            path = stage_admin_handoff(raw, digest(raw), SOURCE, Path(parent))
            app = path/'root/Library/Application Support/Pokadot'
            state = path/'root/private/var/db/paper-release'
            plist = path/'root/Library/LaunchDaemons/org.pokadot.paper-release.plist'
            plan = prepare_admin_install_plan(raw, digest(raw), SOURCE)
            self.assertEqual(plistlib.loads(plist.read_bytes()), plan['launchd'])
            for name, hash_value in plan['files'].items():
                self.assertEqual(sha256((app/name).read_bytes()).hexdigest(), hash_value)
            for name in ('sign-current-policy', 'verify-pinned-signature'):
                self.assertEqual((state/'bin'/name).read_bytes(),
                                 (app/'PaperRelease.app/Contents/MacOS'/name).read_bytes())
            for name in ('enrollment.json', 'standing.json', 'staged.json'):
                self.assertFalse((state/name).exists())
            self.assertTrue((path/'NOT_INSTALLED').is_file())

    def test_install_scope_rehearsal_preserves_shared_parents_and_fails_on_existing_paths(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            src=root/'staging'
            host=root/'host'
            src.mkdir()
            host.mkdir()
            parents=[host/'Library/Application Support',host/'Library/LaunchDaemons',host/'private/var/db']
            for folder in parents:
                folder.mkdir(parents=True)
                (folder/'existing').write_text('preserved')
            meta=[(f.stat().st_ino, f.stat().st_mode, f.stat().st_uid, f.stat().st_gid) for f in parents]
            raw=fixture()
            path=stage_admin_handoff(raw,digest(raw),SOURCE,src)
            plan=prepare_admin_install_plan(raw,digest(raw),SOURCE)
            created=apply_reviewed_layout(host,path/'root',plan)
            self.assertEqual(len(created),10)
            self.assertEqual(meta,[(f.stat().st_ino, f.stat().st_mode, f.stat().st_uid, f.stat().st_gid) for f in parents])
            self.assertTrue(all((f/'existing').read_text()=='preserved' for f in parents))
            with self.assertRaisesRegex(ValueError, 'TARGET_EXISTS'):
                apply_reviewed_layout(host,path/'root',plan)

    def test_install_scope_rehearsal_checks_all_input_before_creating_anything(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t)
            for name in ('Library/Application Support','Library/LaunchDaemons','private/var/db'):
                (root/'host'/name).mkdir(parents=True)
            raw=fixture()
            path=stage_admin_handoff(raw,digest(raw),SOURCE,root)
            (path/'root/private/var/db/paper-release/bin/sign-current-policy').write_bytes(b'changed')
            plan=prepare_admin_install_plan(raw,digest(raw),SOURCE)
            with self.assertRaisesRegex(ValueError, 'SOURCE_CHANGED'):
                apply_reviewed_layout(root/'host',path/'root',plan)
            self.assertFalse((root/'host/Library/Application Support/Pokadot').exists())

    def test_refuse_wrong_package_without_executing_it(self):
        for raw, reason in (
                (fixture(source='2' * 40), 'WRONG_TESTED_SOURCE'),
                (fixture(marker=b'Deployed\n'), 'STAGING_MARKER'),
                (fixture(cpu=b'ARM64 is not an actual header'), 'WRONG_CPU'),
                (fixture(excluded=next(iter(BINARIES))), 'TAR_INVENTORY')):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                validate_staging_zip(raw, digest(raw), SOURCE)
        raw = fixture()
        with self.assertRaisesRegex(ValueError, 'ZIP_DIGEST'):
            validate_staging_zip(raw, 'sha256:' + '0' * 64, SOURCE)


if __name__ == '__main__':
    unittest.main()
