"""Render a stopped-container plan. Never contact Docker or start anything."""
import argparse
import json
import re


def plan(image, name, state, publication, handoff, network):
    labels = (name, state, publication, handoff, network)
    if any(not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{1,95}", v) for v in labels):
        raise ValueError("Expected plain named Docker resources, not paths or flags")
    if len({state, publication, handoff}) != 3 or network in {"host", "bridge", "default", "none"}:
        raise ValueError("Use three distinct volumes and a dedicated egress network")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", image):
        raise ValueError("Use an exact verified local image ID, not a mutable tag")
    return [
        "docker", "create", "--pull=never", "--platform=linux/arm64", "--name=" + name,
        "--user=1000:2000", "--read-only", "--cap-drop=ALL",
        "--security-opt=no-new-privileges", "--restart=no", "--cgroupns=private",
        "--network=" + network, "--memory=768m", "--memory-swap=1536m",
        "--cpus=1", "--pids-limit=64", "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=64m,mode=1777",
        f"--mount=type=volume,src={state},dst=/c11-paper",
        f"--mount=type=volume,src={publication},dst=/oi20-docker-publication,readonly",
        f"--mount=type=volume,src={handoff},dst=/run/c11-paper-handoff,readonly",
        image,
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("image", "name", "state", "publication", "handoff", "network"):
        parser.add_argument("--" + field, required=True)
    try:
        print(json.dumps(plan(**vars(parser.parse_args()))))
    except ValueError as exc:
        parser.error(str(exc))
