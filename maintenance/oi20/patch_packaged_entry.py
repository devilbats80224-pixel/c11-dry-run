"""Derive two small entrypoint overlays without distributing the old publisher."""
from pathlib import Path
from hashlib import sha256
import argparse

PUBLISHER = "linux_docker_publisher_only.py"
SUPERVISOR = "docker_native_route_a_supervisor.py"
IMPORT = "from portable_publisher_stage import atomic,evaluate,original"
REPLACEMENT = """from portable_publisher_stage import atomic,evaluate as original_evaluate,original
from expired_observation import evaluate_observation
def evaluate(broker,clock):
    return evaluate_observation(broker,clock,original_evaluate,original.projection,original.unavailable,original.LEASE)"""

def derive(base, destination, publisher_pin, supervisor_pin):
    raw = (base/PUBLISHER).read_bytes()
    old_supervisor = (base/SUPERVISOR).read_bytes()
    actual = sha256(raw).hexdigest()
    if actual != publisher_pin or sha256(old_supervisor).hexdigest() != supervisor_pin:
        raise ValueError("REVIEWED_BASE_CONTENT_MISMATCH")
    source = raw.decode('utf-8')
    if source.count(IMPORT) != 1 or old_supervisor.count(actual.encode()) != 1:
        raise ValueError("REVIEWED_BASE_SEAMS_CHANGED")
    result = source.replace(IMPORT, REPLACEMENT).encode('utf-8')
    for name, payload in (
        (PUBLISHER, result),
        (SUPERVISOR, old_supervisor.replace(actual.encode(), sha256(result).hexdigest().encode())),
    ):
        with (destination/name).open("xb") as f:
            f.write(payload)

if __name__ == "__main__":
    p=argparse.ArgumentParser()
    for name in ("base","destination","publisher_pin","supervisor_pin"):
        p.add_argument(name,type=Path if name in {"base","destination"} else str)
    a=p.parse_args()
    derive(a.base,a.destination,a.publisher_pin,a.supervisor_pin)
