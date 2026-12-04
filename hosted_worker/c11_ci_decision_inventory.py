"""Measure CI work eligibility by scope; this inventory cannot pass a job."""
from pathlib import PurePosixPath
import json
import re
import subprocess
import sys

SUITES=('version_record','portable','mac_native','package','packaged_worker','historical_routes',
        'wallet_snapshot','release_activation')
NEVER={'release_activation','version_record'}
SHA=re.compile('[0-9a-f]{40}')
_SCOPE={
 'release_regressions/macos/': {'mac_native','portable'},
 'hosted_worker/source/': {'portable','package','packaged_worker','historical_routes','mac_native'},
 'release_regressions/c11_profit_acceptance.py': {'wallet_snapshot','portable','packaged_worker','package'},
}
_VERSION_ONLY='docs/version-records/'


def impact(paths):
    required={'version_record'}
    unknown=[]
    for p in paths:
        if (type(p) is not str or not p or p.startswith('/') or '..' in PurePosixPath(p).parts
                or '\\' in p or any(ord(c)<32 for c in p)):
            raise ValueError('C11_INVALID_GIT_CHANGE_PATH')
        if p.startswith(_VERSION_ONLY) and p.endswith('.md'):
            continue
        matched=False
        for prefix,suites in _SCOPE.items():
            if p==prefix or (prefix.endswith('/') and p.startswith(prefix)):
                required.update(suites)
                matched=True
        if not matched:
            required.update(SUITES)
            unknown.append(p)
    return dict(fresh=sorted(required),snapshot_candidates=sorted(set(SUITES)-required-NEVER),
                verified_reuse=[],never_reuse=sorted(NEVER),unknown=sorted(set(unknown)))


def git_impact(base, head):
    if not SHA.fullmatch(base) or not SHA.fullmatch(head):
        raise ValueError('C11_EXPECT_EXACT_GIT_OBJECT_IDS')
    # --no-renames includes both paths when a rename crosses a trust boundary.
    raw=subprocess.check_output(['git','diff','--name-only','--no-renames','-z',base,head,'--'])
    paths=[p.decode('utf-8') for p in raw.split(b'\0') if p]
    return impact(paths)|{'base':base,'head':head,'changed_paths':len(paths),
                           'authority':'SCHEDULING_ONLY_NOT_AUTHORIZATION_OR_CACHE_PROOF'}


if __name__=='__main__':
    if len(sys.argv)!=3:
        raise SystemExit('Usage: c11_ci_decision_inventory.py BASE_SHA HEAD_SHA')
    print(json.dumps(git_impact(*sys.argv[1:]),sort_keys=True))
