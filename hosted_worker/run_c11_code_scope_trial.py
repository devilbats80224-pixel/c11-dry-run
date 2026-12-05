"""GitHub-only code-scope trial; never publishes a required status or release."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from c11_doc_fast_proof import REPO, gh, parse_checkout_sha, run
from c11_formal_reuse import check_old_cases, git_scope

HEAD='9de38979f6df342ea35b2e88a433816b4b8b3995'
TESTED='366f029ed6e5612c22f88d6345492c2b64d45fb6'
WORKER_RUN=47441574150
IMAGE='docker.io/freqtradeorg/freqtrade@sha256:956c03780934eeb93734a1f352e7e150b73becdafa3767a947a25ad2422fba2e'


def test():
    baseline=gh(f'actions/runs/{WORKER_RUN}')
    assert (baseline['repository']['full_name']==REPO and baseline['head_sha']==HEAD
            and baseline['event']=='pull_request' and baseline['status']=='completed'
            and baseline['conclusion']=='success')
    jobs=gh(f'actions/runs/{WORKER_RUN}/attempts/{baseline["run_attempt"]}/jobs?per_page=100')
    assert len(jobs['jobs'])==jobs['total_count']<=100
    builds=[j for j in jobs['jobs'] if j['name']=='Build one disabled ARM64 C11 artifact']
    assert len(builds)==1 and builds[0]['conclusion']=='success'
    raw=run('gh','api','--allow-escape-sequences',f'repos/{REPO}/actions/jobs/{builds[0]["id"]}/logs')
    assert parse_checkout_sha(raw.decode())==TESTED
    manifest=run('git','show',TESTED+':.github/workflows/c11-ci.yml').decode()
    cases=re.findall(r'(?m)^ +case: \[([^\n]+)\]$',manifest)
    assert len(cases)==1
    check_old_cases(jobs['jobs'],tuple(c.strip() for c in cases[0].split(',')))
    with tempfile.TemporaryDirectory(dir=os.environ['RUNNER_TEMP']) as temp:
        scratch=Path(temp)/'checkout'
        subprocess.run(['git','worktree','add','--detach',str(scratch),TESTED],check=True)
        prev=Path.cwd()
        try:
            os.chdir(scratch)
            fixture=Path('release_regressions/public_freqtrade_replay.py')
            code=fixture.read_text()
            line='        require(not test_scope(malformed, ex.end * 1000), "MALFORMED_OI20_ACCEPTED")\n'
            assert code.count(line)==1
            fixture.write_text(code.replace(line,line+
                '        incompatible = {**snapshot, "status": "FRESH"}\n'
                '        require(not test_scope(incompatible, ex.end * 1000), "MISMATCHED_SCOPE_STATUS_ACCEPTED")\n'
                '        print(f"C11_PORTABLE_SCOPE_STATUS_REFUSED {case}")\n'))
            note=Path('docs/version-records/portable-case-shadow.md')
            note.write_text(f'# Isolated CI fixture\n## 基於哪一版\n{TESTED}\n'
                '## 改了什麼\nExercise an incompatible publication status directly.\n'
                '## 解決了什麼\nRequire an explicit outcome for the rejected frame.\n'
                '## 尚未解決或未驗證\nNot evidence of runtime release or protection.\n'
                '## 保留項目與驗證\nAll prior native portable checks remain required.\n')
            subprocess.run(['git','add',str(fixture),str(note)],check=True)
            subprocess.run(['git','-c','user.name=CI trial','-c','user.email=actions@users.noreply.github.com',
                            'commit','-qm','Isolated portable Python code change'],check=True)
            candidate=run('git','rev-parse','HEAD').decode().strip()
            assert git_scope(TESTED,candidate)['fresh_portable_fixture'] is True
            step=manifest.split('      - name: Run offline OI20 handoff and native Freqtrade together\n')[1]
            body=step.split('        run: |\n')[1].split('\n      - name:',1)[0]
            program='\n'.join(line[10:] for line in body.splitlines() if line.startswith('          '))
            env=dict(os.environ, FT_IMAGE=IMAGE)
            result=subprocess.run(['bash','-e','-o','pipefail','-c',program],env=env,capture_output=True,
                                  text=True, timeout=120)
            print(result.stdout)
            if result.returncode:
                print(result.stderr)
                raise RuntimeError('C11_PORTABLE_TRIAL_FAILED')
            assert all(f'C11_PORTABLE_SCOPE_STATUS_REFUSED {name}' in result.stdout
                       for name in ('blank','partial','stale'))
            print(json.dumps({'candidate':candidate,'fresh_portable_variants':3,
                              'verified_prior_worker_groups':len(cases[0].split(','))+2,
                              'shadow_only':True,'protection_approval':False}))
        finally:
            os.chdir(prev)
            subprocess.run(['git','worktree','remove','--force',str(scratch)],check=True)


if __name__=='__main__':
    test()
