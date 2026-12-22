from contextlib import nullcontext
import fcntl
from hashlib import sha256
import os
from pathlib import Path
from types import SimpleNamespace
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from binding import Hold,canonical
import operational_selected_grant as selected
import outer_seed_lock
import one_shot
import paper_runtime


class SelectedGrant(unittest.TestCase):
    def test_signed_exact_instance_and_role_not_hidden_namespace(self):
        # The real packaged runtime has this reviewed cryptography dependency.
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        signer=Ed25519PrivateKey.generate()
        public=signer.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw)
        row={key:sha256(key.encode()).hexdigest() for key in selected.HASH_FIELDS}
        row.update({key:[1,i] for i,key in enumerate(selected.ID_FIELDS,1)})
        row.update(schema=selected.SCHEMA,epoch='a'*32,role='rollback',wallet_usdt=1000,
                   dry_run=True,held_count=2,issued_ms=1000,expires_ms=2000,
                   publication=[2,3,4,5],generation_floor=27)
        expected={k:row[k] for k in ('install_sha','reservation_sha','runtime','catalog','role','scope_digest')}
        cgroup='0::/system.slice/docker-'+row['cid']+'.scope\n'
        def check(*, rec=row, want=expected, cg=cgroup, now=1500, domain=selected.DOMAIN):
            raw=canonical(rec)
            return selected.verify(raw,signer.sign(domain+raw),release_key=public,expected=want,cgroup=cg,now=now)
        self.assertEqual(check(),row)
        for kwargs in (
            {'cg':'0::/\n'},{'cg':'0::/unrelated\n'}, {'now':2000}, {'now':999},
            {'rec':row|{'role':'candidate'}}, {'rec':row|{'dry_run':False}},
            {'rec':row|{'prior_cid':row['cid']}}, {'rec':row|{'wallet_usdt':100}},
            {'want':expected|{'scope_digest':'b'*64}}, {'domain':b'other-purpose'},
        ):
            with self.subTest(kwargs=kwargs),self.assertRaisesRegex(Hold,selected.DENIED):
                check(**kwargs)

        fields={'epoch','role','install_sha','reservation_sha','runtime','catalog','scope_digest',
                'state','ledger','journal','writer','control'}
        approved={k:row[k] for k in fields}|{'schema':'C11_OPERATIONAL_SAME_ACCOUNT_ROLE_V1'}
        body=canonical(approved)
        signature=signer.sign(selected.ENROLLMENT_DOMAIN+body)
        args=dict(public_key=public,approved_sha=sha256(body).hexdigest(),grant=row)
        self.assertEqual(selected.verify_role(body,signature,**args),approved)
        for sig, drift in ((signer.sign(selected.DOMAIN+body),args),
                           (signature,args|{'approved_sha':'z'*64}),
                           (signature,args|{'grant':row|{'role':'candidate'}})):
            with self.assertRaisesRegex(Hold,selected.DENIED):
                selected.verify_role(body,sig,**drift)

    def test_existing_native_account_preserves_held_and_refuses_unconfirmed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            ledger=root/'trades.c11.paper.sqlite'
            journal=root/'intents.sqlite'
            writer=root/'c11-paper.writer.lock'
            writer.touch(mode=0o600)
            for p,script in (
                (ledger,'CREATE TABLE trades(id,is_open);INSERT INTO trades VALUES(17,1);CREATE TABLE orders(ft_is_open)'),
                (journal,'''CREATE TABLE intents(kind,ref);CREATE TABLE c11_paper_buy_precommit(id);
                    CREATE TABLE c11_route_exit(ref);CREATE TABLE c11_slot_claim(close_ms);
                    INSERT INTO c11_slot_claim VALUES(NULL);'''),
            ):
                with sqlite3.connect(p) as db:db.executescript(script)
                db.close()
                p.chmod(0o600)
            def digest(path):
                fd=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)
                try:return sha256(''.join(row+'\n' for row in fd.iterdump()).encode()).hexdigest()
                finally:fd.close()
            def ident(path):
                s=path.stat();return [s.st_dev,s.st_ino]
            with writer.open('r+b') as lock, patch.multiple(outer_seed_lock,ROOT=root,LEDGER=ledger,LOCK=writer):
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
                row=dict(writer=ident(writer),ledger=ident(ledger),journal=ident(journal),held_count=1,
                         trades_sha=digest(ledger),journal_sha=digest(journal))
                before=ledger.read_bytes(),journal.read_bytes()
                selected.verify_locked_account(row)
                self.assertEqual(before,(ledger.read_bytes(),journal.read_bytes()))
                with self.assertRaisesRegex(Hold,selected.DENIED):
                    selected.verify_locked_account(row|{'held_count':0})
                with sqlite3.connect(journal) as db:db.execute("INSERT INTO intents VALUES('entry',NULL)")
                db.close()
                with self.assertRaisesRegex(Hold,selected.DENIED):
                    selected.verify_locked_account(row|{'journal_sha':digest(journal)})
                with sqlite3.connect(journal) as db:db.execute("DELETE FROM intents")
                db.close()
            row |= dict(runtime='c'*64,catalog='d'*64,nonce='e'*64,epoch='f'*32)
            row['journal_sha']=digest(journal)
            checked=(row,sha256(canonical(row)).hexdigest())
            # The signed receipt/credential test above covers read_current
            # verification; this boundary fixture supplies its parsed result
            # and uses the real PaperState, native DB checks and O_EXCL marker.
            with patch.multiple(paper_runtime,ROOT=root,LOCK=writer,TRADE_DB=ledger,
                                AUDIT_DB=root/'startup.c11.sqlite'), \
                    patch.multiple(outer_seed_lock,ROOT=root,LEDGER=ledger,LOCK=writer), \
                    patch.multiple(one_shot,ROOT=root,LEDGER=ledger,LOCK=writer), \
                    patch('paper_runtime.private_mount'), patch('outer_seed_lock.mode',return_value='tmpfs'), \
                    patch.object(selected,'read_current',return_value=checked), \
                    patch.object(selected,'selected_admission',return_value=nullcontext(tuple(ident(writer)))):
                with paper_runtime.PaperState(require_existing=True,selected_grant=checked) as state:
                    outer=outer_seed_lock.ExistingOuterWriter(state,review_catalog=root/'review.json',
                        review_pin=row['catalog'],runtime_manifest_sha=row['runtime'],
                        expected_manifest_sha=row['runtime'],isolated_test=True)
                    scope=SimpleNamespace(outer=outer)
                    proof=one_shot.SelectedPaperOneShot(scope,checked,row['runtime'],row['catalog'],lambda:1500)
                    proof.check_lineage(state)
                    self.assertEqual(len(proof.consume(state)),64)
                    with self.assertRaisesRegex(Hold,'C11_AUTHORIZATION_ALREADY_USED_OR_UNCERTAIN'):
                        proof.consume(state)
                    with writer.open('r+b') as rival:
                        with self.assertRaises(BlockingIOError):
                            fcntl.flock(rival,fcntl.LOCK_EX|fcntl.LOCK_NB)



if __name__=='__main__':unittest.main()
