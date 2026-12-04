"""Host ⇄ Docker attach check using the real bounded wire, never the paper volume."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import os
import socket
from pathlib import Path
import subprocess
import sys
import tempfile

from unittest.mock import patch

from launcher_policy_relay import (
    MacStandingAttachSession,
    _query_system_provider, _read_protected_policy, frame,
    fresh_paper_policy_issuer, serve_policy_connection,
)

if sys.argv[1:] == ['--check-policy-storage']:
    import unittest
    from test_host_release_readiness import TestMacStandingProvider
    result = unittest.TextTestRunner().run(unittest.TestSuite(
        TestMacStandingProvider(name) for name in (
            'test_standing_policy_source_rejects_mutable_or_substituted_files',
            'test_mac_attach_session_forwards_fresh_exact_receipt_queries',
            'test_attach_awaits_owned_native_run_not_the_early_banner',
            'test_policy_binds_only_verified_release_and_rechecks_at_issuance',
            'test_mac_helper_package_denies_shell_override_unsigned_and_wrong_binary',
            'test_darwin_code_requirement_has_independent_publisher_and_no_overrides',
            'test_host_prepare_binds_verified_ticket_to_revocable_policy_and_stable_trust',
            'test_standing_stage_cannot_mix_legacy_or_change_enrolled_scope',
            'test_standing_overlay_seals_public_data_without_command_or_mount_override',
        )))
    raise SystemExit(0 if result.wasSuccessful() else 1)

image, overlay = sys.argv[1], sys.argv[2:]
subprocess.run([sys.executable, '-B', __file__, '--check-policy-storage'], check=True, timeout=10)
source=Path(__file__).resolve().parent.parent/'hosted_worker/source/c11_owned_modules'
cmd=['docker','create','-i','--pull','never','--network','none','--read-only','--cap-drop','ALL',
     '--security-opt=no-new-privileges','--user','1000:2000']
if overlay:
    assert overlay==['--development-overlay']
    cmd+=['--mount',f'type=bind,src={source}/standing_launch_wire.py,dst=/opt/c11_owned_modules/standing_launch_wire.py,readonly']
probe=r'''
import sys
import tempfile
sys.path.insert(0,'/opt/c11_owned_modules')
from standing_launch_wire import PolicyWire
from release_stage import _emit_reviewed_run_phase

# The message consumed by the future launcher is from the installed
# startup module, not an early pre-lock status or a fabricated host reply.
events = []
for phase in ('REVIEWED_LOCKED_START', 'PAPER_WRITER_CHECK',
              'ONE_SHOT_CONSUME', 'NATIVE_WORKER_CONSTRUCTOR'):
    _emit_reviewed_run_phase(phase, events.append)
assert events == [], 'C11_ATTACH_EARLY_STARTUP_WAS_NOT_READY'
_emit_reviewed_run_phase('NATIVE_WORKER_RUN', events.append)
assert events == ['NATIVE_RUN_ENTERED'], 'C11_ATTACH_NATIVE_START_MARKER_MISSING'
_emit_reviewed_run_phase('STATE_FILES_CHECK', events.append)
assert events == ['NATIVE_RUN_ENTERED'], 'C11_ATTACH_DIAGNOSTIC_NOT_ALLOWLISTED'
wire=PolicyWire(0,1,timeout_s=5)
for index in (1,2,3,4):
    c=str(index)*64
    status,sig=wire(c,'f'*64)
    assert (status,sig)==(c.encode(),b'12345678')
def native_status(state):
    import json
    print(json.dumps(dict(schema='c11-reviewed-startup-info-v1',state=state),
                     separators=(',',':')),file=sys.stderr,flush=True)
_emit_reviewed_run_phase('NATIVE_WORKER_RUN', native_status)
'''
cid=subprocess.check_output(cmd+['--entrypoint','python',image,'-B','-c',probe],text=True,timeout=20).strip()
seen=[]
def isolated_issuer(challenge,digest):
    assert digest=='f'*64
    seen.append(challenge)
    return challenge.encode(), b'12345678'
def fixture_provider(challenge,digest):
    # Disposable transport fixture. No listening endpoint, enrollment,
    # production identity or policy proof is constructed here.
    with tempfile.TemporaryDirectory() as directory:
        grant = dict(schema='PAPER_LAUNCH_POLICY_V1', state='active',
                     policy_revision=1, ledger_digest='e' * 64, scope_digest='a' * 64)
        policy = Path(directory) / 'policy.json'
        policy.write_bytes(frame(grant))
        policy.chmod(0o600)
        fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            expected = {k: grant[k] for k in ('policy_revision', 'ledger_digest', 'scope_digest')}
            expected['policy_digest'] = sha256(frame(grant)).hexdigest()

            def lookup(value):
                return dict(expected) if value == 'f' * 64 else None

            issuer = fresh_paper_policy_issuer(
                lambda: _read_protected_policy(fd, ('policy.json',), os.getuid()),
                lookup,
                lambda c, d, _: isolated_issuer(c,d),
            )

            client, server = socket.socketpair()
            with client, server, ThreadPoolExecutor(max_workers=1) as executor:
                incoming = executor.submit(serve_policy_connection, server,
                                           allowed_uid=os.getuid() or 1000,
                                           verified_receipt=lambda value: lookup(value) is not None,
                                           issue=issuer,
                                           peer_ids=lambda _: (os.getuid() or 1000, os.getgid()))
                answer = _query_system_provider(client, challenge, digest, lambda _: (0, 0))
                incoming.result(timeout=3)
                return answer
        finally:
            os.close(fd)

try:
    proc=subprocess.Popen(['docker','start','-ai',cid],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    with proc.stdin,proc.stdout,proc.stderr,patch('launcher_policy_relay.mac_system_policy_provider',fixture_provider):
        session = MacStandingAttachSession('f'*64)
        assert session.await_native_run(proc.stdout.fileno(),proc.stdin.fileno(),
                                        proc.stderr.fileno(),timeout_s=25)=='NATIVE_RUN_ENTERED'
        proc.stdin.close()
        assert proc.wait(timeout=8)==0
    assert seen==[str(i)*64 for i in (1,2,3,4)]
finally:
    subprocess.run(['docker','rm','-f',cid],check=True,capture_output=True,timeout=15)
print('C11_DOCKER_ATTACHED_POLICY_PIPE_PASS')
