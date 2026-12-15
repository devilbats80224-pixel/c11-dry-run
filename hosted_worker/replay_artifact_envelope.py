"""Bind one exact Actions image and its two reviewed fixtures to the checked merge."""
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
import re
import sys

FILES = ('image.tar.gz','image.iid','runtime.sha','source.sha','input.tgz','warm-input.tgz',
         'a1-fresh-boot.pyz','a1-fresh-supervise.pyz')


class EnvelopeError(ValueError):
    pass


def digest(path):
    with path.open('rb') as stream:
        result=sha256()
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            result.update(chunk)
        return result.hexdigest()


def verify_and_copy(artifact,merge,paper_pin,warm_pin,destination):
    if not artifact.is_dir() or artifact.is_symlink():
        raise EnvelopeError('C11_ARTIFACT_DIRECTORY_MISSING')
    expected=set(FILES)|{'SHA256SUMS'}
    if {p.name for p in artifact.iterdir()}!=expected or any(
            p.is_symlink() or not p.is_file() for p in artifact.iterdir()):
        raise EnvelopeError('C11_ARTIFACT_FILE_SET_INVALID')
    if re.fullmatch('[a-f0-9]{40}',merge) is None or (artifact/'source.sha').read_text()!=merge+'\n':
        raise EnvelopeError('C11_ARTIFACT_EFFECTIVE_MERGE_MISMATCH')
    lines=(artifact/'SHA256SUMS').read_text().splitlines()
    entries=tuple(re.fullmatch('([a-f0-9]{64})  ([a-z0-9.-]+)',s) for s in lines)
    if len(entries)!=len(FILES) or any(m is None for m in entries):
        raise EnvelopeError('C11_ARTIFACT_MANIFEST_INVALID')
    seals={m[2]:m[1] for m in entries if m is not None}
    if set(seals)!=set(FILES):
        raise EnvelopeError('C11_ARTIFACT_MANIFEST_INVALID')
    pins={'input.tgz':paper_pin,'warm-input.tgz':warm_pin}
    if any(seals[name]!=pin for name,pin in pins.items()):
        raise EnvelopeError('C11_ARTIFACT_REVIEWED_FIXTURE_PIN_MISMATCH')
    for filename in FILES:
        if digest(artifact/filename)!=seals[filename]:
            raise EnvelopeError('C11_ARTIFACT_BLOB_TAMPERED '+filename)
    # Independent hardcoded runtime pins were checked above, not merely
    # upload metadata. Recheck bytes in the writable extraction input.
    for filename,pin in pins.items():
        copyfile(artifact/filename,destination/filename)
        if digest(destination/filename)!=pin:
            (destination/filename).unlink(missing_ok=True)
            raise EnvelopeError('C11_ARTIFACT_FIXTURE_COPY_MISMATCH '+filename)


if __name__=='__main__':
    if len(sys.argv)!=6:
        raise SystemExit(64)
    try:
        verify_and_copy(Path(sys.argv[1]),*sys.argv[2:5],Path(sys.argv[5]))
    except EnvelopeError as error:
        print(error,file=sys.stderr)
        raise SystemExit(1)
    except (OSError,UnicodeError):
        print('C11_ARTIFACT_READ_UNAVAILABLE',file=sys.stderr)
        raise SystemExit(1)
    print('C11_REVIEWED_FIXTURES_REUSED_OFFLINE',flush=True)
