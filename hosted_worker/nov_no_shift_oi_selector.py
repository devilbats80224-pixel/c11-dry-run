"""Select independently pinned NOV OI source by modeled close, not receipt time."""
from collections import Counter
from decimal import Decimal
import gzip
from hashlib import sha256
import json

from closed_oi_value import ClosedOiValue, OiFact, FIVE, DAY
from nov_sixteen_day_source_reader import SOURCE_PIN, START, STOP

MANIFEST_PIN='16b91018f191d850da2f1a61ea4a77f64910dc1814290da528203c7a56b4abe6'
ISSUE_PIN='33abc2b99aa3bda853c61f2f9559472d456527180976e268ceda3cf506e70637'
REASONS=('AMBIGUOUS_ORIGINAL_RAW_POINT','MISSING_ORIGINAL_RAW_POINT')


def need(check,reason):
    if not check:raise ValueError('C11_NOV_OI_SELECTOR_'+reason)


def pinned(path,expected):
    buf=path.read_bytes()
    need(sha256(buf).hexdigest()==expected,'PIN')
    return buf


class DayOiSelector:
    def __init__(self,root,pin=MANIFEST_PIN):
        need(pin==MANIFEST_PIN,'UNREVIEWED_TOP_PIN')
        self.root=root
        top=json.loads(pinned(root/'manifest.json',pin))
        need(top['schema']=='c11-nov16-original-oi-input-source-manifest-v1'
             and top['candidate_plan_sha256']==SOURCE_PIN and top['clock_shift_applied'] is False
             and len(top['days'])==16,'ROOT_SCOPE')
        issues=json.loads(pinned(root/'issues.json',ISSUE_PIN))
        need(issues['schema']=='c11-nov16-original-oi-gaps-v1'
             and issues['oi_manifest_sha256']==pin,'ISSUE_SCOPE')
        self.issues={}
        for e,s,r,at in issues['issues']:
            need(r in REASONS and START<=e<STOP and at<e and (e,s) not in self.issues,
                 'ISSUE_IDENTITY')
            self.issues[e,s]=(r,at)
        need(Counter(r for r,_ in self.issues.values())==
             Counter({r:top['counts'][r] for r in REASONS}),'ISSUE_COUNTS')
        self.manifest=top
        self.day=-1
        self.last=None
        self.loaded_days=0
        self.tables={}

    def advance(self,e):
        need(type(e) is int and START<=e<STOP and e%FIVE==0 and
             (self.last is None and e==START or self.last is not None and e==self.last+FIVE),
             'CLOCK_CONTINUITY')
        day=(e-START)//DAY
        if day!=self.day:
            need(day==self.day+1,'DAY_CONTINUITY')
            ref=self.manifest['days'][day]
            start=START+day*DAY;stop=start+DAY;name=f'day{day+1:02d}.json.gz'
            need(ref['file']==name and ref['range']==[start,stop] and ref['day']==day+1,'DAY_SCOPE')
            compact=pinned(self.root/name,ref['gzip_sha256'])
            need(len(compact)==ref['gzip_bytes'],'DAY_SIZE')
            raw=gzip.decompress(compact)
            need(sha256(raw).hexdigest()==ref['raw_sha256'],'DAY_RAW_PIN')
            staged=json.loads(raw)
            need(staged['range']==[start,stop] and staged['clock_shift_applied'] is False
                 and staged['schema']=='c11-nov-original-no-shift-oi-route-v1'
                 and staged['source_manifest_sha256']==SOURCE_PIN
                 and len(staged['markets'])==ref['markets'],'DAY_PAYLOAD_SCOPE')
            self.tables={s:tuple(OiFact(s,t,t+FIVE,v) for t,v in d['points'])
                         for s,d in staged['markets'].items()}
            self.day=day
            self.loaded_days+=1
        self.last=e

    def tape(self,s,e,endpoints):
        need(e==self.last and s in self.tables,'KEY_SCOPE')
        t,v,a,anchor=endpoints
        need(t==e-FIVE and a==t-DAY,'ENDPOINT_CLOCKS')
        tape=ClosedOiValue(s,e,self.tables[s])
        need(tape.values.get(t)==Decimal(v) and tape.values.get(a)==Decimal(anchor),'ORIGINAL_ENDPOINT_DRIFT')
        issue=self.issues.get((e,s))
        start=tape.episode(e)
        need((issue is None)==(start is not None),'ORIGINAL_EPISODE_CLASS_DRIFT')
        if issue is not None:
            reason,missing_clock=issue
            need(tape.ratio(missing_clock) is None,'ORIGINAL_MISSING_CLOCK_DRIFT')
            return tape,None,reason,missing_clock
        return tape,start,None,None
