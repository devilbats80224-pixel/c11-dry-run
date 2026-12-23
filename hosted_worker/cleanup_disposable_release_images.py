"""Retire only unreferenced exact disposable images owned by this test run."""
import json
import pathlib
import re
import subprocess
import sys

CASES = ('complete', 'unreadable-as-runtime-user', 'missing-route', 'tampered')
ID = re.compile(r'sha256:[0-9a-f]{64}\Z')
RUN = re.compile(r'[0-9a-f]{32}\Z')


def docker(*args):
    return subprocess.check_output(['docker', *args], text=True, timeout=15).strip()


def image_ids():
    values = docker('image', 'ls', '-a', '-q', '--no-trunc').splitlines()
    if not all(ID.fullmatch(value) for value in values):
        raise ValueError('invalid image census')
    return set(values)


def cleanup(out, run):
    if not RUN.fullmatch(run):
        raise ValueError('invalid run identity')
    preexisting = set((out / 'preexisting-image-ids').read_text().splitlines())
    if not all(ID.fullmatch(value) for value in preexisting):
        raise ValueError('invalid pre-build census')
    failed = False
    for case in reversed(CASES):
        directory = out / case
        if not (directory / 'image-build-started').is_file():
            continue
        try:
            iid = (directory / 'image.iid').read_text().strip()
            if not ID.fullmatch(iid) or iid in preexisting:
                raise ValueError('not a newly created exact image')
            if iid not in image_ids():
                print(f'C11_TEST_IMAGE_ABSENT case={case}')
                continue
            template = '{{json .Id}} {{json (index .Config.Labels "com.pokadot.c11.test-run")}} {{json .RepoTags}} {{json .RepoDigests}}'
            # Parse each JSON field without requesting any image env or config content.
            raw = docker('image', 'inspect', '--format', template, iid)
            fields = []
            decoder = json.JSONDecoder()
            for _ in range(4):
                value, end = decoder.raw_decode(raw.lstrip())
                fields.append(value)
                raw = raw.lstrip()[end:]
            exact, run_label, tags, digests = fields
            if raw.strip() or exact != iid or run_label != run or tags not in (None, []) or digests not in (None, []):
                raise ValueError('foreign, tagged, or published image')
            if docker('container', 'ls', '-a', '-q', '--filter', f'ancestor={iid}'):
                raise ValueError('container or descendant referenced')
            # Normal daemon conflict checks remain enabled. Never prune parents.
            docker('image', 'rm', '--no-prune', iid)
            if iid in image_ids():
                raise ValueError('image still present')
            print(f'C11_TEST_IMAGE_REMOVED case={case}')
        except (OSError, ValueError, subprocess.SubprocessError):
            print(f'C11_TEST_IMAGE_CLEANUP_HELD case={case}', file=sys.stderr)
            failed = True
    return int(failed)


if __name__ == '__main__':
    try:
        sys.exit(cleanup(pathlib.Path(sys.argv[1]), sys.argv[2]))
    except (OSError, ValueError, subprocess.SubprocessError):
        print('C11_TEST_IMAGE_CLEANUP_CENSUS_FAILED', file=sys.stderr)
        sys.exit(1)
