"""Network-none Linux A1 host adapter with distinct real ephemeral Ed25519 roles."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
import os
import json
import sqlite3
import socket
import subprocess
import sys
import time
from a1_fresh_boot import run

from binding import canonical
from fresh_epoch_receipt import (PURPOSE, SCHEMA, inspect_signed_fresh_ticket,
                                 verify_fresh_policy_witness, verify_fresh_consumption)
from standing_launch_wire import PolicyWire
from fresh_policy_boot import A1_LABEL,serve_a1_guarded_fresh_attach
from independent_release_review import digest,prepare_fresh_authorization_expectation


class A1FreshProtected(TestCase):
    def test_descriptor_directions_and_pipe_identity_before_review(self):
        with TemporaryDirectory() as tmp:
            # Use actual Linux FIFO endpoints, not mocks or installed state.
            from contextlib import ExitStack
            with ExitStack() as exits:
                a, peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
                exits.callback(a.close)
                exits.callback(peer.close)
                stream, stream_peer = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
                exits.callback(stream.close)
                exits.callback(stream_peer.close)
                def keep(fd):
                    exits.callback(os.close,fd)
                    return fd
                rootfd=keep(os.open(tmp,os.O_RDONLY|os.O_DIRECTORY))
                req_r,req_w=map(keep,os.pipe())
                rsp_r,rsp_w=map(keep,os.pipe())
                diag_r,diag_w=map(keep,os.pipe())
                args=dict(directory_fd=rootfd,signing_fd=a.fileno(),request_fd=req_r,
                          reply_fd=rsp_w,diagnostic_fd=diag_r,_owner=os.getuid())
                with self.assertRaises(FileNotFoundError) as valid:
                    run(**args)
                self.assertEqual(valid.exception.filename,'review.json')
                for change in (dict(request_fd=req_w),dict(reply_fd=rsp_r),
                               dict(diagnostic_fd=diag_w),dict(diagnostic_fd=keep(os.dup(req_r))),
                               dict(reply_fd=req_w),dict(signing_fd=stream.fileno())):
                    with self.subTest(change=change):
                        with self.assertRaisesRegex(PermissionError,'C11_A1_FRESH_DESCRIPTOR_REFUSED'):
                            run(**(args|change))

    def test_real_distinct_ed25519_bound_old_new_and_no_replay(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey as Key
        root_supervisor=os.environ.get('C11_TEST_A1_SUPERVISOR_ROOT')=='1'
        if root_supervisor:
            self.assertEqual(os.getuid(),0)
        t0=time.time_ns()//1_000_000-1200 if root_supervisor else 0
        now=lambda: time.time_ns()//1_000_000 if root_supervisor else 1200
        release,policy=Key.generate(),Key.generate()
        rk,pk=release.public_key().public_bytes_raw(),policy.public_key().public_bytes_raw()
        roles=dict(release_public_key=rk.hex(),policy_public_key=pk.hex())
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            old,new,registry=(root/k for k in ('archive.sqlite','target.sqlite','fresh-registry.sqlite'))
            for p,rows in ((old,(17,)),(new,())):
                with sqlite3.connect(p) as conn:
                    conn.execute('CREATE TABLE trades (id INTEGER PRIMARY KEY)')
                    conn.executemany('INSERT INTO trades VALUES (?)',((n,) for n in rows))
            if not root_supervisor:
                with sqlite3.connect(registry) as conn:
                    conn.execute('CREATE TABLE spent_fresh_epoch(nonce TEXT PRIMARY KEY,ticket TEXT NOT NULL,volume TEXT NOT NULL UNIQUE,scope TEXT NOT NULL)')
            old_bytes,new_bytes=old.read_bytes(),new.read_bytes()
            backup=digest(dict(archive_sha=sha256(old_bytes).hexdigest()))
            zero=digest(dict(target_sha=sha256(new_bytes).hexdigest(),rows=0))
            scope=dict(mode='FRESH_PAPER_EPOCH_V1',dry_run=True,wallet_usdt=1000,
                       old_snapshot_receipt_sha=backup,new_volume_identity='8'*64,
                       ledger_identity=[1,11],lock_identity=[1,12],archive_identity=[1,13],
                       native_row_zero_proof_sha=zero,publication_binding='a'*64,generation_floor=12)
            ci='a'*64
            base,rollback,runtime=('sha256:'+c*64 for c in ('1','2','3'))
            review=dict(state='FRESH_PAPER_REVIEW_NOT_AUTHORIZED',operation=PURPOSE,bindings=dict(
                scope_digest=digest(scope),candidate_runtime='6'*64,catalog_digest='7'*64,
                ci_evidence=ci,old_backup=backup,predecessor_digest='e'*64,proof_digest='f'*64,
                candidate_base_image=base,rollback_image=rollback))
            owner=dict(schema='C11_PAPER_FRESH_EPOCH_OWNER_INTENT_V1',operation=PURPOSE,
                state='active',review_digest=digest(review),scope_digest=digest(scope),policy_revision=3,
                owner_nonce='4'*64,starts_ms=t0+1000,expires_ms=t0+61000)
            expected=prepare_fresh_authorization_expectation(review=review,scope=scope,
                                                             policy=owner,now_ms=now())['expected']
            ticket=canonical({k:v for k,v in expected.items() if k!='scope'} | dict(schema=SCHEMA,
                operation=PURPOSE,issuer=sha256(rk).hexdigest(),scope_digest=digest(scope),issued_ms=t0+1000,expires_ms=t0+(10000 if root_supervisor else 2000)))
            signed=release.sign(ticket)
            attach=dict(container_id='6'*64,runtime_image=runtime,new_volume_identity=scope['new_volume_identity'],
                        publication_binding=scope['publication_binding'])
            artifacts=dict.fromkeys(('service_artifact_sha256','native_release_signer_sha256',
                'native_policy_signer_sha256','native_verifier_sha256','fresh_registry_schema_sha256'),'7'*64)
            installed=dict(schema='C11_FRESH_PROTECTED_INSTALLED_V1',label=A1_LABEL,state='active',
                reviewed_artifacts_sha256=digest(artifacts),role_pins_sha256=digest(roles),
                approved_review_sha256=digest(review),scope_sha256=digest(scope))
            operator=dict(schema='C11_A1_OPERATOR_FRESH_CUTOVER_REVIEW_V1',operation=PURPOSE,
                state='approved_fresh_scope',review_sha256=digest(review),scope_sha256=digest(scope),
                incumbent_backup_sha256=backup,fresh_volume_identity=scope['new_volume_identity'],
                candidate_base_image=base,final_runtime_image=runtime)
            oci=dict(state='C11_A1_ATTESTED_FINAL_IMAGE_VERIFIED',candidate_base_image=base,
                     ci_evidence=ci,runtime_image=runtime,runtime_scope_sha256=digest(scope),rollback_image=rollback)

            def accounts():
                return dict(state='C11_A1_FRESH_TARGET_AND_OLD_ARCHIVE_RECONCILED',
                    incumbent_backup_sha256=digest(dict(archive_sha=sha256(old.read_bytes()).hexdigest())),
                    new_volume_identity=scope['new_volume_identity'],
                    zero_rows_proof_sha256=digest(dict(target_sha=sha256(new.read_bytes()).hexdigest(),rows=0)),
                    old_writer_count=0,fresh_writer_count=1,positions_open=0,orders_pending=0,unconfirmed=0)

            req_r,req_w=os.pipe()
            rsp_r,rsp_w=os.pipe()
            diag_r,diag_w=os.pipe()
            try:
                args=dict(read_operator_review=lambda:dict(operator),read_final_oci=lambda:dict(oci),
                    read_account_proof=accounts,review=review,scope=scope,staged_attach=attach,
                    receipt=ticket,signature=signed,read_enrolled_roles=lambda:dict(roles),
                    read_installed_registration=lambda:dict(installed),read_artifact_hashes=lambda:dict(artifacts),
                    read_policy=lambda:dict(owner),read_attach=lambda:dict(attach),request_fd=req_r,reply_fd=rsp_w,
                    diagnostic_fd=diag_r,native_verify=lambda data,sig,key,expected,now:
                        inspect_signed_fresh_ticket(data,sig,key,expected,now) is not None,
                    native_policy_sign=lambda body,key:policy.sign(body) if key==pk else b'',
                    open_registry=lambda:sqlite3.connect(registry.as_uri()+'?mode=rw',uri=True,isolation_level=None),
                    clock_ms=now,timeout_s=3)
                for bad in (dict(read_operator_review=lambda:operator|{'incumbent_backup_sha256':'f'*64}),
                            dict(read_final_oci=lambda:oci|{'runtime_image':base}),
                            dict(read_account_proof=lambda:accounts()|{'old_writer_count':1}),
                            dict(read_account_proof=lambda:accounts()|{'positions_open':1}),
                            dict(read_account_proof=lambda:accounts()|{'positions_open':False}),
                            dict(read_account_proof=lambda:accounts()|{'orders_pending':1}),
                            dict(read_account_proof=lambda:accounts()|{'unconfirmed':1}),
                            dict(read_account_proof=lambda:accounts()|{'zero_rows_proof_sha256':'f'*64})):
                    with self.assertRaisesRegex(PermissionError,'C11_PROTECTED_FRESH_BOOTSTRAP_REFUSED'):
                        serve_a1_guarded_fresh_attach(**(args|bad))
                if not root_supervisor:
                    with sqlite3.connect(registry) as conn:
                        self.assertEqual(conn.execute('SELECT COUNT(*) FROM spent_fresh_epoch').fetchone(),(0,))
                    registry.chmod(0o600)
                records=dict(review=review,scope=scope,roles=roles,registration=installed,
                    artifacts=artifacts,policy=owner,**{'staged-attach':attach,'actual-attach':attach,
                    'operator-review':operator,'oci-proof':oci,'account-proof':accounts()})
                for name, value in records.items():
                    path=root/(name+'.json')
                    path.write_bytes(canonical(value))
                    path.chmod(0o400)
                for name, value in (('release-receipt',ticket),('release-signature',signed)):
                    path=root/name
                    path.write_bytes(value)
                    path.chmod(0o400)
                rootfd=os.open(root,os.O_RDONLY|os.O_DIRECTORY)
                if root_supervisor:
                    server=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
                    parent=socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET)
                    self.addCleanup(server.close)
                    sockpath=root/'policy.sock'
                    server.bind(str(sockpath))
                    sockpath.chmod(0o600)
                    server.listen(1)
                    parent.connect(str(sockpath))
                    child,_=server.accept()
                    server.close()
                else:
                    parent,child=socket.socketpair(socket.AF_UNIX,socket.SOCK_SEQPACKET)
                self.addCleanup(os.close,rootfd)
                self.addCleanup(parent.close)
                self.addCleanup(child.close)
                protected=dict(directory_fd=rootfd,signing_fd=parent.fileno(),request_fd=req_r,
                               reply_fd=rsp_w,diagnostic_fd=diag_r,_owner=os.getuid(),_clock=now)
                with self.assertRaisesRegex(PermissionError,'C11_A1_FRESH_DESCRIPTOR_REFUSED'):
                    run(**(protected|{'_owner':os.getuid()+1}))
                (root/'registration.json').chmod(0o600)
                with self.assertRaisesRegex(PermissionError,'C11_A1_FRESH_DESCRIPTOR_REFUSED'):
                    run(**protected)
                (root/'registration.json').chmod(0o400)
                def run_supervisor(overrides=None):
                    def artifact_supervise():
                        settings=protected| (overrides or {})
                        command=[str(venv_python),'-I','/ci/a1-fresh-supervise.pyz']
                        handles=[]
                        for key in ('directory_fd','signing_fd','request_fd','reply_fd','diagnostic_fd'):
                            handles.append(settings[key])
                            command += ['--'+key.replace('_','-'),str(settings[key])]
                        env=dict(os.environ,PYTHONUSERBASE='/home/ftuser')
                        return subprocess.run(command,env=env,pass_fds=handles,timeout=7,capture_output=True,text=True)
                    return artifact_supervise()

                if root_supervisor:
                    venv=root/'runtime'
                    (venv/'bin').mkdir(parents=True)
                    venv_python=venv/'bin'/'python'
                    venv_python.symlink_to(sys.executable)
                    version=f'python{sys.version_info.major}.{sys.version_info.minor}'
                    (venv/'lib'/version).mkdir(parents=True)
                    (venv/'lib'/version/'site-packages').symlink_to(
                        Path('/home/ftuser/.local/lib')/version/'site-packages')
                    (venv/'pyvenv.cfg').write_text('home = /usr/local/bin\ninclude-system-site-packages = false\n')
                    registry_cli=[str(venv_python),'-I','/ci/a1-fresh-supervise.pyz','--registry-tool']
                    registry_args=['--directory-fd',str(rootfd),'--registry','fresh-registry.sqlite',
                                   '--purpose',PURPOSE]
                    def provision(tool,*tail):
                        result=subprocess.run(registry_cli+[tool]+registry_args+list(tail),
                                              pass_fds=(rootfd,),capture_output=True,text=True,timeout=3)
                        self.assertEqual(result.returncode,0,result.stderr)
                        return json.loads(result.stdout)
                    self.assertFalse(registry.exists())
                    self.assertEqual(provision('initialize')['state'],'A1_FRESH_REGISTRY_CREATED')
                    preflight=provision('preflight','--policy-socket','policy.sock')
                    self.assertEqual(preflight['state'],'A1_FRESH_REGISTRY_SOCKET_CHECKED_NOT_AUTHORIZED')
                    self.assertEqual(preflight['registry_inode'],registry.stat().st_ino)
                    self.assertEqual(preflight['socket_inode'],sockpath.stat().st_ino)
                    self.assertEqual(preflight['consumed_count'],0)
                    artifact=root/'a1-fresh-boot.pyz'
                    artifact.write_bytes(Path('/ci/a1-fresh-boot.pyz').read_bytes())
                    artifact.chmod(0o400)
                    supervisor=root/'supervisor.json'
                    manifest=dict(schema='C11_A1_FRESH_SUPERVISOR_V1',operation=PURPOSE,
                                  launcher_sha256=sha256(artifact.read_bytes()).hexdigest())
                    supervisor.write_bytes(canonical(manifest|{'launcher_sha256':'f'*64}))
                    supervisor.chmod(0o400)
                    refused=run_supervisor()
                    self.assertEqual((refused.returncode,refused.stderr.strip()),(1,'C11_A1_FRESH_SUPERVISOR_REFUSED'))
                    supervisor.unlink()
                    supervisor.write_bytes(canonical(manifest))
                    supervisor.chmod(0o400)
                    auth=root/'operator-review.json'
                    auth.unlink()
                    auth.write_bytes(canonical(operator|{'incumbent_backup_sha256':'f'*64}))
                    auth.chmod(0o400)
                    refused=run_supervisor()
                    self.assertEqual((refused.returncode,refused.stderr.strip()),(1,'C11_A1_FRESH_SUPERVISOR_REFUSED'))
                    auth.unlink()
                    auth.write_bytes(canonical(operator))
                    auth.chmod(0o400)
                    with sqlite3.connect(registry) as conn:
                        self.assertEqual(conn.execute('SELECT COUNT(*) FROM spent_fresh_epoch').fetchone(),(0,))
                    # A real policy socket with an incorrect rollback image
                    # or exchanged FD cannot mint a new-scope witness.
                    oci_file=root/'oci-proof.json'
                    oci_file.unlink()
                    oci_file.write_bytes(canonical(oci|{'rollback_image':runtime}))
                    oci_file.chmod(0o400)
                    refused=run_supervisor()
                    self.assertEqual((refused.returncode,refused.stderr.strip()),(1,'C11_A1_FRESH_SUPERVISOR_REFUSED'))
                    oci_file.unlink()
                    oci_file.write_bytes(canonical(oci))
                    oci_file.chmod(0o400)
                    refused=run_supervisor({'signing_fd':diag_r,'diagnostic_fd':parent.fileno()})
                    self.assertEqual((refused.returncode,refused.stderr.strip()),(1,'C11_A1_FRESH_SUPERVISOR_REFUSED'))
                    self.assertEqual(provision('preflight','--policy-socket','policy.sock')['consumed_count'],0)
                    self.assertEqual((old.read_bytes(),new.read_bytes()),(old_bytes,new_bytes))
                    # The other side of the isolated worker transport receives
                    # only these three pipes, never signer or directory authority.
                    worker_fds=(req_w,rsp_r,diag_w)
                    check=subprocess.run([str(venv_python),'-I','-c',
                        'import os,stat,sys; assert all(stat.S_ISFIFO(os.fstat(int(f)).st_mode) for f in sys.argv[1:4]); '
                        'assert all(not os.path.exists("/proc/self/fd/"+f) for f in sys.argv[4:])',
                        *(str(f) for f in (*worker_fds,rootfd,parent.fileno()))],
                        pass_fds=worker_fds,capture_output=True,timeout=3)
                    self.assertEqual(check.returncode,0,check.stderr)
                pid=os.fork()
                if pid==0:
                    try:
                        parent.close()
                        child.settimeout(5)
                        for _ in range(2):
                            child.sendall(policy.sign(child.recv(4096)))
                    except Exception:
                        os._exit(1)
                    os._exit(0)
                child.close()
                wire=PolicyWire(rsp_r,req_w)
                h=sha256(ticket).hexdigest()
                with ThreadPoolExecutor(max_workers=1) as pool:
                    running=pool.submit(run_supervisor) if root_supervisor else pool.submit(run,**protected)
                    w,ws=wire('2'*64,h)
                    verified=inspect_signed_fresh_ticket(ticket,signed,rk,expected,now())
                    self.assertTrue(verify_fresh_policy_witness(ticket,verified,'2'*64,w,ws,pk,now()))
                    c,cs=wire.consume_fresh('2'*64,h,owner['owner_nonce'],scope['new_volume_identity'],digest(scope))
                    self.assertTrue(verify_fresh_consumption(ticket,expected,c,cs,pk,started_ms=t0+1100,now_ms=now()))
                    self.assertFalse(verify_fresh_consumption(ticket,expected,c,cs,rk,started_ms=t0+1100,now_ms=now()))
                    os.write(diag_w,canonical(dict(schema='c11-reviewed-startup-info-v1',state='NATIVE_RUN_ENTERED'))+b'\n')
                    outcome=running.result(6)
                    if root_supervisor:
                        self.assertEqual((outcome.returncode,outcome.stdout.strip(),outcome.stderr),(0,'NATIVE_RUN_ENTERED',''))
                    else:
                        self.assertEqual(outcome,'NATIVE_RUN_ENTERED')
                self.assertEqual(os.waitpid(pid,0),(pid,0))
                os.write(req_w,canonical(dict(schema='C11_POLICY_PROBE_V1',challenge='3'*64,receipt_sha256=h))+b'\n')
                with self.assertRaisesRegex(PermissionError,'C11_HOST_FRESH_EPOCH_AUTHORITY_DENIED'):
                    run(**protected)
                self.assertEqual((old.read_bytes(),new.read_bytes()),(old_bytes,new_bytes))
                if root_supervisor:
                    self.assertEqual(provision('preflight','--policy-socket','policy.sock')['consumed_count'],1)
            finally:
                for fd in (req_r,req_w,rsp_r,rsp_w,diag_r,diag_w):
                    os.close(fd)
