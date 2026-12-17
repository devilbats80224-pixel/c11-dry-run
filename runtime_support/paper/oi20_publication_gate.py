"""Additional A1 launch-admission gate; does not replace native Publication."""
from datetime import datetime, timezone
import json
import re

QUERY = "ef5fea69e4bea1b579e2857dcf8dcc65f7516edecad0e0310a7b3a2ff377b815"
SOURCE = "paper-market-openmarket-oi20-v1"
SCHEMA = "independent_paper_market_observation_v1"
ORIGIN = "https://api.openmarket.xyz"
VOLUME = "oi20-provider-publication-a1-v1"
PATH = "published/latest.json"
PUBLISHER_IMAGE = "sha256:5a781c9c6c07e206e511f42a71653bfe21886a7d779b9b30d553fc9024b410fe"
TIME = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}\.[0-9]{3}Z",re.ASCII)


def _pairs(fields):
    result = dict(fields)
    if len(result)!=len(fields):
        raise ValueError("duplicate key")
    return result


def _time(value):
    if type(value) is not str or not TIME.fullmatch(value):
        raise ValueError("unrecognized timestamp")
    return datetime.fromisoformat(value[:-1]+"+00:00")


def fresh_a1_header(raw, *, publisher_image, volume_name, relative_path, now=None):
    """Checked on the observed installed publication immediately before handoff."""
    if (publisher_image,volume_name,relative_path)!=(PUBLISHER_IMAGE,VOLUME,PATH):
        raise ValueError("PAPER_OI20_A1_ROUTE_MISMATCH")
    now = datetime.now(timezone.utc) if now is None else now
    try:
        frame=json.loads(raw,object_pairs_hook=_pairs)
        feed=frame["provider_ingestion"]
        recv,lease=_time(feed["received_at"]),_time(feed["lease_until"])
        generation=frame["generation"]
        if not (
            len(raw)<=128*1024 and (frame["schema"],frame["source"],frame["origin"],
                                   frame["request_sha256"])==(SCHEMA,SOURCE,ORIGIN,QUERY)
            and frame["observation_only"] is True and frame["orders_enabled"] is False
            and frame["entry_authorized"] is False and frame["source_as_of"] is None
            and feed["status"]=="FRESH_OBSERVATION" and feed["terminal"] is False
            and type(feed["numeric_rows"]) is int and feed["numeric_rows"]>0
            and type(generation) is int and 0<generation<2**53
            and 0<(lease-recv).total_seconds()<=60 and recv<=now<lease
        ):
            raise ValueError("stale or out-of-scope")
    except (AttributeError, KeyError, TypeError, ValueError, OverflowError, RecursionError) as exc:
        raise ValueError("PAPER_OI20_A1_OBSERVATION_REFUSED") from exc
    return generation


def verify_mount_pair(records, *, fresh_epoch_volume):
    """Validate exact inspected mounts for the composed A1 paper namespace."""
    if (type(fresh_epoch_volume) is not str or fresh_epoch_volume==VOLUME
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{1,62}",fresh_epoch_volume)):
        raise ValueError("PAPER_OI20_A1_STATE_VOLUME_REFUSED")
    expected = {("/c11-paper","volume",fresh_epoch_volume,True),
                ("/oi20-docker-publication","volume",VOLUME,False)}
    try:
        values = [(row["Destination"],row["Type"],row["Name"],row["RW"]) for row in records]
        if len(values)!=2 or any(type(x[-1]) is not bool for x in values) or set(values)!=expected:
            raise ValueError("foreign or writable publisher mount")
    except (KeyError,TypeError,ValueError) as exc:
        raise ValueError("PAPER_OI20_A1_MOUNTS_REFUSED") from exc
