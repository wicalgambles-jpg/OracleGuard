"""GitHub Actions entry. Only the pinned action's own source goes on the import path."""

import os
import re
import sys
import tempfile
from pathlib import Path


def output(**fields):
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf8", newline="\n") as out:
        for key, value in fields.items():
            print(key.replace("_", "-") + "=" + str(value), file=out)


def prepare(workspace):
    base, head = os.environ["OG_BASE"], os.environ["OG_HEAD"]
    if os.environ.get("GITHUB_EVENT_NAME") == "pull_request_target" or not all(
        re.fullmatch(r"[a-fA-F0-9]{40}", ref) for ref in (base, head)
    ):
        raise ValueError("Use pull_request or provide a full base-sha on push.")
    work = Path(tempfile.mkdtemp(prefix=".og-", dir=workspace))
    output(folder=work.name, base=base, head=head)
    return 0


def compare(workspace):
    from oracleguard import ContractError
    from oracleguard.review import review
    from oracleguard.review_report import render

    name = os.environ["OG_FOLDER"]
    if not re.fullmatch(r"\.og-[a-z0-9_]+", name):
        raise ValueError("Invalid snapshot folder.")
    path = workspace / name
    if not path.is_dir() or path.resolve() != path:
        raise ValueError("Missing snapshot folder.")
    root = os.environ.get("OG_SOURCE_ROOT", "")
    required = os.environ.get("OG_REQUIRE", "")
    try:
        result = review(
            path / "after",
            base=path / "before",
            fail_on=os.environ.get("OG_POLICY", "review"),
            source_roots=[root] if root else [],
            required=[required] if required else [],
        )
    except ContractError:
        print(
            "OracleGuard could not read these snapshots. Check inputs and size limits with the local CLI.",
            file=sys.stderr,
        )
        return 2
    summary = render(result, "markdown")
    if len(summary.encode()) > 900000:
        summary = "## OracleGuard\n\nReport too long. Re-run locally with JSON output."
    with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a", encoding="utf8", newline="\n") as f:
        print(summary, file=f)
    s = result["summary"]
    output(
        introduced=s["introduced"],
        blocking=s["blocking"],
        previously_bound=s["previously_bound"],
    )
    print(
        f"OracleGuard: {s['introduced']} new, {s['blocking']} blocking, {len(result['errors'])} errors. See the job summary."
    )
    return result["exit_code"]


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    try:
        command = {"prepare": prepare, "compare": compare}[sys.argv[1]]
        raise SystemExit(command(Path(os.environ["GITHUB_WORKSPACE"]).resolve()))
    except (ValueError, KeyError, OSError, IndexError):
        print(
            "OracleGuard needs a pull_request event or a full base-sha and two readable snapshots.",
            file=sys.stderr,
        )
        raise SystemExit(2) from None
