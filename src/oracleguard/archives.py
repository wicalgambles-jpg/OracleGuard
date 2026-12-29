"""Read bounded ZIP members in memory. Never extract files or follow archive links."""

import re
import stat
import zipfile
import zlib

from .batch import IGNORE, MAX_FILES
from .contracts import ContractError, require
from .inputs import MAX_BYTES

MAX_TOTAL = 16 << 20
MAX_ENTRIES = 25_000
MAX_ARCHIVE = 32 << 20


def _parts(item):
    name = item.filename
    parts = name.removesuffix("/").split("/")
    require(
        name == item.orig_filename
        and name.isprintable()
        and len(name) <= 1200
        and "\\" not in name
        and ":" not in name
        and all(p not in ("", ".", "..") for p in parts),
        "invalid archive path",
    )
    return parts


def _prefix(items, comment):
    """Strip the single enclosing directory in a GitHub commit archive."""
    if items and re.fullmatch(rb"[a-f0-9]{40}", comment):
        first = _parts(items[0])[0]
        if first.endswith("-" + comment.decode()) and all(
            item.filename.startswith(first + "/") for item in items
        ):
            return first + "/"
    return ""


def archive_files(path, size):
    """Yield relative names and inert bytes for stored or deflated files."""
    require(path.suffix.lower() == ".zip", "expected a project directory or ZIP archive")
    require(size <= MAX_ARCHIVE, "ZIP archive exceeds 32 MiB")
    try:
        with zipfile.ZipFile(path, "r") as z:
            items = z.infolist()
            require(len(items) <= MAX_ENTRIES, "archive has over 25,000 entries")
            prefix = _prefix(items, z.comment)
            total = 0
            seen = set()
            for info in items:
                _parts(info)
                name = info.filename.removeprefix(prefix)
                if info.is_dir() or not name.endswith(".py"):
                    continue
                if any(p in IGNORE or p.startswith(".") for p in name.split("/")[:-1]):
                    continue
                require(
                    len(name) <= 1024 and name.casefold() not in seen,
                    "duplicate or invalid Python path in archive",
                )
                seen.add(name.casefold())
                require(len(seen) <= MAX_FILES, "over 1,000 Python files in a project")
                require(
                    stat.S_IFMT(info.external_attr >> 16) in (0, stat.S_IFREG),
                    "linked or special Python file in archive",
                )
                require(info.file_size <= MAX_BYTES, "Python file exceeds 1 MiB")
                total += info.file_size
                require(total <= MAX_TOTAL, "project exceeds 16 MiB of Python source")
                require(
                    not info.flag_bits & 1
                    and info.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED),
                    "expected plain stored or deflated ZIP entries",
                )
                with z.open(info) as handle:
                    data = handle.read(MAX_BYTES + 1)
                require(len(data) == info.file_size, "invalid size of archived source")
                yield name, data
    except (
        zipfile.BadZipFile,
        zipfile.LargeZipFile,
        zlib.error,
        NotImplementedError,
        EOFError,
        RuntimeError,
        ValueError,
        UnicodeError,
    ) as exc:
        if isinstance(exc, ContractError):
            raise
        raise ContractError("cannot read ZIP archive") from exc
