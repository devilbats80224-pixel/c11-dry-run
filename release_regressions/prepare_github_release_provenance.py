"""Stage a provenance subject only; this is not consent or a launch request."""
from pathlib import Path
import json
import sys
from host_release_readiness import publishable_provenance, ReadinessError
import subprocess
import zipfile

if __name__=='__main__':
    try:
        if len(sys.argv)!=3:
            raise ReadinessError('C11_PROVENANCE_INPUT_INVALID')
        print(json.dumps(publishable_provenance(sys.argv[1],Path(sys.argv[2])),sort_keys=True))
    except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError,zipfile.BadZipFile) as exc:
        raise SystemExit(str(exc) if isinstance(exc,ReadinessError)
                         else 'C11_PROVENANCE_SOURCE_UNAVAILABLE') from None
