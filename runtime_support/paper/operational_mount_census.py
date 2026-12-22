"""Conservative comparator only; no daemon or host mutation authority."""
import re
CID = re.compile(r'[0-9a-f]{64}')

class Refused(ValueError):
    pass

def check(ok):
    if not ok:
        raise Refused('C11_OPERATIONAL_MOUNT_CENSUS_REFUSED')

def ident(pair):
    return type(pair) is tuple and len(pair)==2 and type(pair[0]) is int and pair[0]>=0 and type(pair[1]) is int and pair[1]>0

def census(rows, *, exact_daemon_ids, predecessor, successor, state, protected):
    """Pure comparison of authenticated root observations; it grants no right to start.

    The collector must compare daemon-wide inventory against both snapshots under
    an independently enforced mutation boundary; `impact` is determined by
    descriptor walk of every effective source, not by Docker labels or filenames.
    """
    check(type(exact_daemon_ids) is frozenset and type(protected) is frozenset and
          len(exact_daemon_ids)<=1024 and len(protected)>=4 and all(ident(x) for x in protected) and
          ident(state) and state in protected and predecessor!=successor and
          all(type(c) is str and CID.fullmatch(c) for c in exact_daemon_ids) and
          {predecessor,successor}<=exact_daemon_ids and type(rows) is tuple and len(rows)==len(exact_daemon_ids))
    seen=set()
    writable=set()
    for row in rows:
        check(type(row) is dict and set(row)=={'cid','status','pid','restart','mounts'})
        cid=row['cid']
        check(type(cid) is str and cid in exact_daemon_ids and cid not in seen and
              row['status'] in ('created','exited','running','paused','restarting','dead') and
              type(row['pid']) is int and row['pid']>=0 and type(row['mounts']) is tuple)
        seen.add(cid)
        attached=[]
        destinations=set()
        for mount in row['mounts']:
            check(type(mount) is dict and set(mount)=={'target','rw','direct','impact'} and
                  type(mount['target']) is str and mount['target'].startswith('/') and
                  mount['target'] not in destinations and type(mount['rw']) is bool and
                  ident(mount['direct']) and type(mount['impact']) is frozenset and
                  all(ident(x) for x in mount['impact']) and mount['impact']<=protected)
            destinations.add(mount['target'])
            if mount['direct'] in protected:
                check(mount['direct'] in mount['impact'])
            if mount['impact']:
                attached.append(mount)
        if cid not in (predecessor,successor):
            # Refuse a foreign alias even on stopped, or RO with later writable potential.
            check(not attached)
            continue
        check(row['pid']==0 and row['restart']=='no' and
              row['status']==('exited' if cid==predecessor else 'created') and len(attached)==1)
        only=attached[0]
        check(only['target']=='/c11-paper' and only['rw'] is True and
              only['direct']==state and only['impact']==protected)
        writable.add(cid)
    check(seen==exact_daemon_ids and writable=={predecessor,successor})
    return True
