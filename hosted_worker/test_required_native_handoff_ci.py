"""Keep packaged continuation checks wired into the required ARM64 job."""
from pathlib import Path
import os
import runpy


def main() -> None:
    workflow = Path(__file__).resolve().parents[1] / ".github/workflows/c11-ci.yml"
    text = workflow.read_text(encoding="utf-8")
    check = runpy.run_path(str(Path(__file__).with_name('c11_case_lanes.py')))['workflow_cases']
    try:
        cases = check(text)
    except ValueError:
        cases = set()
    needed = {
        "warm-terminal-gap",
        "warm-mixed-history-pressure",
        "warm-renewed-custody",
        "warm-renewed-custody-held",
        "mixed-advanced-direct-conflict",
    }
    missing = sorted(needed - cases)
    if missing:
        message = (
            "C11_REQUIRED_NATIVE_HANDOFF_CASE_MISSING\n"
            "Step: verify required packaged continuation matrix.\n"
            "Expected: terminal-gap, overlapping recovery and original decision cases, including a held peer.\n"
            f"Actual missing: {', '.join(missing)}.\n"
            "First confirmed cause: these cases are not in the GitHub Actions matrix.\n"
        )
        if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
            with Path(summary).open("a", encoding="utf-8") as stream:
                stream.write(message)
        raise SystemExit(message)


if __name__ == "__main__":
    main()
