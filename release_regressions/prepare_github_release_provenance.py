"""Stage a provenance subject only; this is not consent or a launch request."""
from pathlib import Path
import json
import sys
from host_release_readiness import publishable_provenance, ReadinessError
import subprocess
import zipfile

if __name__=='__main__':
    try:
        staging_mac=sys.argv[1:2]==['--mac-staging']
        args=sys.argv[2:] if staging_mac else sys.argv[1:]
        if len(args)!=2:
            raise ReadinessError('C11_PROVENANCE_INPUT_INVALID')
        print(json.dumps(publishable_provenance(args[0],Path(args[1]),staging_mac=staging_mac),
                         sort_keys=True))
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as exc:
        raise SystemExit(str(exc) if isinstance(exc,ReadinessError)
                         else 'C11_PROVENANCE_SOURCE_UNAVAILABLE') from None
