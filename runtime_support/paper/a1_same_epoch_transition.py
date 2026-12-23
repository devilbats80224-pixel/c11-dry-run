"""Nonactivating transition orchestration for an already approved owner controller.

The installed old binary does not implement selected operational admission;
no production CLI invokes this coordinator. Callbacks in the test fixture are
not substitutes for independently authorized, installed host/Worker custody.
"""
import fcntl
import json
import os
import re
import stat

DENIED="PAPER_SAME_EPOCH_TRANSITION_REFUSED"


def need(ok):
    if not ok:
        raise PermissionError(DENIED)


def _record(fd,epoch,attempt,phase,subject):
    """Durable no-overwrite progress; a crash never silently replays start."""
    name=f"{epoch}.{attempt}.{phase}.json"
    raw=json.dumps(dict(epoch=epoch,attempt=attempt,phase=phase,subject=subject),
                   sort_keys=True,separators=(",",":")).encode()
    target=os.open(name,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,
                   0o400,dir_fd=fd)
    try:
        need(os.write(target,raw)==len(raw));os.fsync(target);os.fsync(fd)
    finally:os.close(target)


def _subject(doc, *, epoch, account):
    need(type(doc) is dict and set(doc)=={"cid","image","approval_sha","epoch","account","strategy_sha","configuration_sha","bootproof_sha"}
         and doc["epoch"]==epoch and doc["account"]==account
         and all(type(doc[k]) is str and re.fullmatch(pattern,doc[k]) for k,pattern in (
             ("cid",r"[0-9a-f]{64}"),("image",r"sha256:[0-9a-f]{64}"),("approval_sha",r"[0-9a-f]{64}"),("strategy_sha",r"[0-9a-f]{64}"),
             ("configuration_sha",r"[0-9a-f]{64}"),("bootproof_sha",r"[0-9a-f]{64}"))))


def _checkpoint(proof, account):
    need(type(proof) is dict and set(proof)=={"account","restore_sha","activation_authorized"}
         and proof["account"]==account and proof["activation_authorized"] is False
         and type(proof["restore_sha"]) is str and re.fullmatch(r"[0-9a-f]{64}",proof["restore_sha"]))


def controlled_maintenance(*, journal_fd, reservation_dir_fd, expected_reservation, epoch, attempt,
                           account, old, candidate, rollback, observe, stop,
                           protect, start, verify_native, verify_custody, publish_selected=None):
    """In-test controller. Actual owner proofs and callbacks are mandatory.

    Only a uniquely pledged installed launcher may let selected Worker take
    the native writer lock while this root reservation is held exclusively.
    Neither a local directory, an approved package nor a callback here
    authenticates such launcher authority by itself.
    """
    need(type(epoch) is str and re.fullmatch(r"[0-9a-f]{32}",epoch) and
         type(attempt) is int and attempt>0 and type(account) is str and re.fullmatch(r"[0-9a-f]{64}",account))
    for s in (old,candidate,rollback): _subject(s,epoch=epoch,account=account)
    need(len({s["cid"] for s in (old,candidate,rollback)})==3
         and old["image"]!=candidate["image"] and candidate["image"]!=rollback["image"]
         and old["strategy_sha"]==rollback["strategy_sha"]
         and old["configuration_sha"]==rollback["configuration_sha"]
         and len({s["approval_sha"] for s in (old,candidate,rollback)})==3
         and len({s["bootproof_sha"] for s in (old,candidate,rollback)})==3)
    parent=os.fstat(journal_fd)
    need(stat.S_ISDIR(parent.st_mode) and parent.st_uid==os.geteuid() and stat.S_IMODE(parent.st_mode)==0o700)
    reservation_fd=os.open("account-transition.lock",os.O_RDONLY|os.O_NOFOLLOW|os.O_CLOEXEC,
                           dir_fd=reservation_dir_fd)
    try:
        lease=os.fstat(reservation_fd)
        need(stat.S_ISREG(lease.st_mode) and lease.st_nlink==1
             and (lease.st_dev,lease.st_ino)==expected_reservation)
        fcntl.flock(reservation_fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        need(verify_custody(old,candidate,rollback) is True and
             observe()==dict(only=old["cid"],account=account,writer=True))
        # This specimen has no trusted reconciliation reader. Deny every
        # subsequent attempt, even with a different number, after an intent.
        need(not any(name.startswith(epoch+".") for name in os.listdir(journal_fd)))
        _record(journal_fd,epoch,attempt,"stop-intent",old)
        stop(old)
        quiescent=dict(only=None,account=account,writer=False)
        selected=dict(only=candidate["cid"],account=account,writer=True)
        need(observe()==quiescent)
        proof=protect(old)
        _checkpoint(proof,account)
        _record(journal_fd,epoch,attempt,"prepared",proof)
        def publish_if_selected(subject, snapshot):
            if publish_selected is not None:
                # The selected publisher receives the exact fresh reservation
                # OFD that this controller retains through the native ACK.
                stamp=publish_selected(reservation_fd,subject,snapshot)
                need(type(stamp) is str and re.fullmatch(r"[0-9a-f]{64}",stamp))
                _record(journal_fd,epoch,attempt,
                        "candidate-published" if subject==candidate else "rollback-published",stamp)

        _record(journal_fd,epoch,attempt,"candidate-intent",candidate)
        publish_if_selected(candidate,proof)
        started=False
        try:
            start(candidate,proof)
            started=True
        except (OSError, TimeoutError):
            # Launch transport failure is not authority to infer its result.
            pass
        current=observe()
        if started and current==selected and verify_native(candidate,proof) is True:
            _record(journal_fd,epoch,attempt,"candidate-native",candidate)
            return "candidate"
        need(current==selected or current==quiescent)
        if current==selected:
            _record(journal_fd,epoch,attempt,"rollback-stop-intent",candidate)
            stop(candidate)
        need(observe()==quiescent)
        # The current account may legitimately have advanced. Capture and
        # independently verify its current state; never restore the old bytes.
        post=protect(candidate)
        _checkpoint(post,account)
        need(verify_custody(old,candidate,rollback) is True and observe()==quiescent)
        _record(journal_fd,epoch,attempt,"rollback-verified-current",post)
        _record(journal_fd,epoch,attempt,"rollback-intent",rollback)
        publish_if_selected(rollback,post)
        start(rollback,post)
        need(observe()==dict(only=rollback["cid"],account=account,writer=True)
             and verify_native(rollback,post) is True)
        _record(journal_fd,epoch,attempt,"rollback-native",rollback)
        return "rollback"
    finally:
        os.close(reservation_fd)
