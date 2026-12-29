"""Build an offline, dependency-free application from the source checkout."""

import argparse
import tempfile
import zipapp
from pathlib import Path
from shutil import copyfile

ROOT = Path(__file__).resolve().parents[1]


def build(target):
    if target.exists():
        raise FileExistsError(target)
    target.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory() as folder:
        stage = Path(folder)
        (stage / "oracleguard").mkdir()
        for file in (ROOT / "src" / "oracleguard").glob("*.py"):
            copyfile(file, stage / "oracleguard" / file.name)
        copyfile(ROOT / "LICENSE", stage / "LICENSE")
        # zipapp's generated launcher discards the return value. CI needs the exit code.
        (stage / "__main__.py").write_text(
            "from oracleguard.cli import main\nraise SystemExit(main())\n", encoding="utf-8"
        )
        zipapp.create_archive(stage, target, compressed=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target", type=Path)
    build(parser.parse_args().target)
