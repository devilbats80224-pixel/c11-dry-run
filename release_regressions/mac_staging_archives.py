"""Validate reviewed Mac staging bytes without extracting or launching any code."""
from hashlib import sha256
from io import BytesIO
import gzip
import json
import os
import plistlib
from pathlib import Path
import re
import stat
import sys
import tarfile
import tempfile
import zipfile


TAR = 'c11-macos-policy-staging.tar.gz'
PAYLOAD_FILES = (TAR, 'source.sha', 'STAGING_ONLY')
MARKER = b'UNSIGNED_STAGING_ONLY_NOT_ENROLLED_DO_NOT_INSTALL\n'
DIRECTORIES = {
    'PaperRelease.app', 'PaperRelease.app/Contents',
    'PaperRelease.app/Contents/Library',
    'PaperRelease.app/Contents/Library/LaunchDaemons',
    'PaperRelease.app/Contents/MacOS',
    'PaperRelease.app/Contents/Resources',
}
BINARIES = {'PaperRelease.app/Contents/MacOS/' + name for name in (
    'paper-release-policy', 'register-paper-service', 'sign-current-policy',
    'verify-pinned-signature',
)}
FILES = BINARIES | {
    'PaperRelease.app/Contents/Info.plist',
    'PaperRelease.app/Contents/Library/LaunchDaemons/org.pokadot.paper-release.plist',
    'PaperRelease.app/Contents/Resources/paper-policy.pyz',
}
MAX_BYTES = 8 * 1024 * 1024


def _require(condition, reason):
    if not condition:
        raise ValueError('C11_MAC_STAGING_' + reason)


def validate_staging_zip(raw, expected_digest, expected_tested_source):
    """Both expected values must come from independent CI evidence, not this ZIP."""
    _require(len(raw) <= MAX_BYTES and
             'sha256:' + sha256(raw).hexdigest() == expected_digest, 'ZIP_DIGEST')
    _require(re.fullmatch('[0-9a-f]{40}', expected_tested_source), 'SOURCE_FORMAT')
    try:
        with zipfile.ZipFile(BytesIO(raw)) as archive:
            entries = archive.infolist()
            allowed = set(PAYLOAD_FILES) | {'SHA256SUMS'}
            _require(len(entries) == len(allowed) and
                     {i.filename for i in entries} == allowed, 'ZIP_INVENTORY')
            _require(all(stat.S_IFMT(i.external_attr >> 16) in (0, stat.S_IFREG)
                         and 0 < i.file_size <= (MAX_BYTES if i.filename == TAR else 1024)
                         for i in entries), 'ZIP_FILE_TYPE_OR_SIZE')
            blobs = {name: archive.read(name) for name in allowed}
        manifest = ''.join(sha256(blobs[name]).hexdigest() + '  ' + name + '\n'
                           for name in PAYLOAD_FILES).encode()
        _require(blobs['SHA256SUMS'] == manifest, 'FILE_DIGESTS')
        _require(blobs['STAGING_ONLY'] == MARKER, 'STAGING_MARKER')
        _require(blobs['source.sha'] == (expected_tested_source + '\n').encode(),
                 'WRONG_TESTED_SOURCE')
        with gzip.GzipFile(fileobj=BytesIO(blobs[TAR])) as compressed:
            expanded = compressed.read(MAX_BYTES + 1)
        _require(len(expanded) <= MAX_BYTES, 'TAR_EXPANDED_SIZE')
        with tarfile.open(fileobj=BytesIO(expanded), mode='r:') as packed:
            seen = set()
            for m in packed:
                _require(m.name not in seen, 'TAR_INVENTORY')
                seen.add(m.name)
                if m.name in DIRECTORIES:
                    _require(m.isdir(), 'TAR_FILE_TYPE')
                else:
                    _require(m.name in FILES and m.isfile() and 0 < m.size <= MAX_BYTES,
                             'TAR_FILE_TYPE')
                    if m.name in BINARIES:
                        f = packed.extractfile(m)
                        _require(m.mode & 0o111 and f is not None
                                 and f.read(8) == b'\xcf\xfa\xed\xfe\x0c\x00\x00\x01',
                                 'WRONG_CPU')
            _require(seen == DIRECTORIES | FILES, 'TAR_INVENTORY')
    except (OSError, EOFError, zipfile.BadZipFile, tarfile.TarError) as exc:
        raise ValueError('C11_MAC_STAGING_ARCHIVE_INVALID') from exc
    return 'C11_MAC_STAGING_BYTES_VERIFIED_NOT_AUTHORIZED'


def _verified_staged_files(raw, expected_digest, expected_tested_source):
    validate_staging_zip(raw, expected_digest, expected_tested_source)
    with zipfile.ZipFile(BytesIO(raw)) as archive:
        stored = archive.read(TAR)
    with tarfile.open(fileobj=BytesIO(stored), mode='r:gz') as packed:
        contents = {}
        for item in sorted(FILES):
            with packed.extractfile(item) as member:
                contents[item] = member.read()
    return contents


def prepare_admin_install_plan(raw, expected_digest, expected_tested_source):
    '''Produce inert handoff data; a protected, operator-approved installer is separate.'''
    contents = _verified_staged_files(raw, expected_digest, expected_tested_source)
    return _admin_install_plan(contents, expected_digest, expected_tested_source)


def _admin_install_plan(contents, expected_digest, expected_tested_source):
    from launcher_policy_relay import expected_mac_policy_service_spec

    plist_path = 'PaperRelease.app/Contents/Library/LaunchDaemons/org.pokadot.paper-release.plist'
    try:
        bundled = plistlib.loads(contents[plist_path])
    except (ValueError, TypeError) as exc:
        raise ValueError('C11_MAC_STAGING_DAEMON_SPEC') from exc
    # Apple's standalone LaunchDaemon uses Program, not an app-relative
    # BundleProgram. Convert only the exact proven socket-activated spec.
    expected = expected_mac_policy_service_spec()
    _require(bundled == expected and type(bundled['RunAtLoad']) is bool, 'DAEMON_SPEC')
    detached = dict(expected)
    relative_program = detached.pop('BundleProgram')
    detached['Program'] = '/Library/Application Support/Pokadot/PaperRelease.app/' + relative_program
    return {
        'schema': 'C11_MAC_ADMIN_INSTALL_PLAN_V1',
        'archive_digest': expected_digest,
        'tested_source': expected_tested_source,
        'files': {name: sha256(body).hexdigest() for name, body in contents.items()},
        'launchd': detached,
        'install_authorized': False,
        'start_authorized': False,
        'required': ['operator_approved_protected_install', 'independent_owner_policy_enrollment',
                     'release_receipt_authority', 'exact_final_image_and_original_ledger_handoff'],
    }


def stage_admin_handoff(raw, expected_digest, expected_tested_source, private_parent):
    '''Assemble actual files in a throwaway layout, never install or enroll.'''
    contents = _verified_staged_files(raw, expected_digest, expected_tested_source)
    plan = _admin_install_plan(contents, expected_digest, expected_tested_source)
    stage = Path(tempfile.mkdtemp(prefix='c11-mac-admin-handoff.', dir=private_parent))
    layout = stage / 'root'
    app = layout / 'Library/Application Support/Pokadot'
    authorization = layout / 'private/var/db/paper-release/bin'

    def put(path, body, mode):
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as out:
            out.write(body)
        path.chmod(mode)

    for name, item in contents.items():
        put(app / name, item, 0o755 if name in BINARIES else 0o644)
    for name in ('sign-current-policy', 'verify-pinned-signature'):
        put(authorization / name, contents[f'PaperRelease.app/Contents/MacOS/{name}'], 0o755)
    put(layout / 'Library/LaunchDaemons/org.pokadot.paper-release.plist',
        plistlib.dumps(plan['launchd']), 0o644)
    put(stage / 'REVIEW.json', (json.dumps(plan, sort_keys=True, indent=2) + '\n').encode(), 0o600)
    put(stage / 'NOT_INSTALLED', b'Unsigned review layout only; no enrollment, ledgers or launch.\n', 0o600)
    return stage


def apply_reviewed_layout(sandbox_root, staging_root, plan):
    '''Exercise copy/install semantics in a private shadow host. Not a system installer.'''
    # The real tool must obtain independent privileged approval; this path cannot
    # operate on / or the actual system directories, even when CI is root.
    sandbox_root = Path(sandbox_root).resolve(strict=True)
    tmp = Path(tempfile.gettempdir()).resolve()
    _require(sandbox_root.is_relative_to(tmp) and sandbox_root != tmp, 'REHEARSAL_HOST')
    _require(sandbox_root.parent.stat().st_uid == os.geteuid()
             and sandbox_root.parent.stat().st_mode & 0o077 == 0, 'REHEARSAL_HOST')
    app = Path('Library/Application Support/Pokadot')
    state = Path('private/var/db/paper-release')
    daemon = Path('Library/LaunchDaemons/org.pokadot.paper-release.plist')
    expected_files = {app / name: (plan['files'][name], 0o755 if name in BINARIES else 0o644)
                      for name in FILES}
    for name in ('sign-current-policy', 'verify-pinned-signature'):
        reference = f'PaperRelease.app/Contents/MacOS/{name}'
        expected_files[state / 'bin' / name] = (plan['files'][reference], 0o755)
    expected_files[daemon] = (sha256(plistlib.dumps(plan['launchd'])).hexdigest(), 0o644)

    # Read and verify all payload bytes before creating any destination files.
    verified = {}
    for name, (digest, mode) in expected_files.items():
        source = staging_root / name
        _require(source.resolve(strict=True) == staging_root.resolve(strict=True) / name
                 and source.is_file() and source.stat().st_size <= MAX_BYTES, 'SOURCE_CHANGED')
        body = source.read_bytes()
        _require(sha256(body).hexdigest() == digest, 'SOURCE_CHANGED')
        verified[name] = (body, mode)
    detached = _admin_install_plan(
        {name: verified[app / name][0] for name in FILES},
        plan['archive_digest'], plan['tested_source'])
    _require(detached == plan, 'REVIEW_PLAN_CHANGED')

    # Prior installer archives advertised overwriting these parents' metadata.
    # Read the shared parents, but only ever create the three owned targets.
    for parent in (app.parent, state.parent, daemon.parent):
        p = sandbox_root / parent
        _require(p.is_dir() and p.resolve() == p, 'SHARED_PARENT')
    _require(all(not os.path.lexists(sandbox_root / name) for name in (app, state, daemon)),
             'TARGET_EXISTS')
    (sandbox_root / app).mkdir()
    (sandbox_root / state).mkdir()
    for name, (body, mode) in verified.items():
        path = sandbox_root / name
        if name != daemon:
            path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('xb') as stream:
            stream.write(body)
        path.chmod(mode)
    return tuple(sorted(str(n) for n in verified))


if __name__ == '__main__':
    try:
        if len(sys.argv) == 3 and sys.argv[1] == '--test-ci-install-plan':
            root = Path(sys.argv[2])
            data = BytesIO()
            with zipfile.ZipFile(data, 'w') as archive:
                for name in (*PAYLOAD_FILES, 'SHA256SUMS'):
                    archive.writestr(name, (root / name).read_bytes())
            raw = data.getvalue()
            expected = 'sha256:' + sha256(raw).hexdigest()
            plan = prepare_admin_install_plan(raw, expected, (root / 'source.sha').read_text().strip())
            _require(plan['install_authorized'] is False and plan['start_authorized'] is False,
                     'ADMIN_PLAN_GRANTED_PERMISSION')
            with tempfile.TemporaryDirectory(prefix='c11-admin-ci.') as parent:
                stage = stage_admin_handoff(raw, expected, (root / 'source.sha').read_text().strip(),
                                            Path(parent))
                layout = stage / 'root'
                out = layout / 'Library/LaunchDaemons/org.pokadot.paper-release.plist'
                _require(plistlib.loads(out.read_bytes()) == plan['launchd'], 'ADMIN_PLAN_LAYOUT')
                for name, digest in plan['files'].items():
                    candidate = layout / 'Library/Application Support/Pokadot' / name
                    _require(sha256(candidate.read_bytes()).hexdigest() == digest, 'ADMIN_PLAN_FILE')
                sandbox = Path(parent) / 'shadow-host'
                for name in ('Library/Application Support', 'Library/LaunchDaemons', 'private/var/db'):
                    (sandbox / name).mkdir(parents=True)
                copied = apply_reviewed_layout(sandbox, layout, plan)
                _require(len(copied) == len(FILES) + 3, 'ADMIN_PLAN_LAYOUT')
            print('C11_MAC_EXACT_PACKAGE_ADMIN_PLAN_VERIFIED_NOT_AUTHORIZED')
            sys.exit(0)
        _require(len(sys.argv) == 4, 'USAGE')
        with open(sys.argv[1], 'rb') as source:
            raw = source.read(MAX_BYTES + 1)
        print(validate_staging_zip(raw, sys.argv[2], sys.argv[3]))
    except (OSError, ValueError) as exc:
        message = str(exc)
        raise SystemExit(message if re.fullmatch(r'C11_MAC_STAGING_[A-Z_]+', message)
                         else 'C11_MAC_STAGING_UNREADABLE') from None
