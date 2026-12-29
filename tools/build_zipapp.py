"""Build the same offline Python application from either LF or CRLF checkouts."""

import argparse
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = "from oracleguard.cli import main\nraise SystemExit(main())\n"


def build(target):
    target.parent.mkdir(exist_ok=True, parents=True)
    files = {"__main__.py": LAUNCHER, "LICENSE": (ROOT / "LICENSE").read_text(encoding="utf-8")}
    for file in (ROOT / "src" / "oracleguard").glob("*.py"):
        files["oracleguard/" + file.name] = file.read_text(encoding="utf-8")
    # Fixed metadata and stored entries avoid timestamps and zlib version differences.
    with zipfile.ZipFile(target, "x") as out:
        for name, source in sorted(files.items()):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            out.writestr(info, source.encode("utf-8"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    build(parser.parse_args().target)
