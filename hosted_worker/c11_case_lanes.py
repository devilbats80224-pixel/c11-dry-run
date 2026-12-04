"""Schedule exact pre-existing C11 cases into bounded runner lanes."""
from collections import Counter
from pathlib import Path
import json
import re
import sys

LANES=9
CASES=(
    'package-entry',
    'warm',
    'warm-missing-analysis',
    'warm-renewed-custody',
    'warm-renewed-custody-held',
    'warm-primary-renewal-race',
    'warm-unicode',
    'warm-ready-basis',
    'warm-terminal-gap',
    'warm-divergent-fallback',
    'warm-mixed-history-pressure',
    'early-roster-return',
    'auto-stale',
    'reviewed-partial',
    'reviewed-opg',
    'cached-blank',
    'cached-stale',
    'pinned-remote-blank',
    'pinned-remote-stale',
    'pinned-remote-no-listing',
    'prepared-blank',
    'prepared-stale',
    'prepared-return',
    'unseeded-on-demand',
    'archive-source-outage',
    'background-blank',
    'mixed-blank',
    'mixed-unusable',
    'mixed-retained-blank',
    'mixed-advanced',
    'mixed-retained-thin-classifier',
    'mixed-advanced-direct-conflict',
    'mixed-adaptive-partial',)

EXTRA_RESTART='warm-durable-fill-restart'
ALL=CASES+(EXTRA_RESTART,)


def verify(groups):
    if (type(groups) is not list or len(groups)!=LANES
            or any(type(g) is not list or not g or any(type(x) is not str for x in g) for g in groups)
            or Counter(x for g in groups for x in g)!=Counter(ALL)):
        raise ValueError('C11_CASE_LANES_MISSING_DUPLICATE_OR_UNKNOWN_CASE')


def plan(measured_seconds):
    if (type(measured_seconds) is not dict or not set(measured_seconds)<=set(ALL)
            or any(type(n) is not int or not 1<=n<=900 for n in measured_seconds.values())):
        raise ValueError('C11_CASE_LANES_INVALID_TIMINGS')
    # Timings influence allocation only. They cannot skip a case.
    weights={x:measured_seconds.get(x,90) for x in ALL}
    # The original warm job time includes the dedicated restart case, which
    # had a separate isolated execution; do not double bill that duration.
    if 'warm' in measured_seconds and EXTRA_RESTART not in measured_seconds:
        weights[EXTRA_RESTART]=min(45,weights['warm']//2)
        weights['warm']-=weights[EXTRA_RESTART]
    groups=[[] for _ in range(LANES)]
    loads=[0]*LANES
    for case in sorted(ALL,key=lambda x:(-weights[x],x)):
        lane=min(range(LANES),key=lambda i:(loads[i],i))
        groups[lane].append(case)
        loads[lane]+=weights[case]
    verify(groups)
    return groups


def read_plan():
    path=Path(__file__).with_name('c11-short-observed-seconds.json')
    return plan(json.loads(path.read_bytes()))


def workflow_cases(text):
    matrix=re.findall(r"(?m)^ +lane: \[([^\n]*)\]$",text)
    expected=','.join(str(i) for i in range(LANES))
    if (len(matrix)!=1 or matrix[0].replace(' ','')!=expected
            or 'c11_case_lanes.py "$LANE"' not in text
            or 'C11_CASE_COMPLETED $case' not in text
            or 'C11_CI_DURABLE_FILL_RESTART=yes sh hosted_worker/run-github-replay.sh' not in text):
        raise ValueError('C11_CASE_WORKFLOW_MATRIX_OR_EXECUTION_NOT_WIRED')
    groups=read_plan()
    verify(groups)
    return {x for group in groups for x in group}


if __name__=='__main__':
    groups=read_plan()
    if sys.argv[1:]==['--verify']:
        print('C11_CASE_LANE_INVENTORY',len(ALL),len(groups))
    elif len(sys.argv)==2 and sys.argv[1].isdigit() and 0<=int(sys.argv[1])<LANES:
        print('\n'.join(groups[int(sys.argv[1])]))
    else:
        sys.exit('C11_CASE_LANE_NO_SUCH_GROUP')
