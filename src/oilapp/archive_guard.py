"""Bound ZIP resource use before handing archives to workbook/PDF readers.

These are desktop application limits, not a full XML/PDF security sandbox.
Validate the central directory before zipfile allocates its member list and
stream each member to check size/CRC before callers consume any of them.
"""
import os
import struct
import zipfile
import zlib
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .i18n import tr

_MIB = 1024 * 1024


@dataclass(frozen=True)
class ZipLimits:
    archive_bytes: int
    members: int
    member_bytes: int
    total_bytes: int
    directory_bytes: int = 8 * _MIB
    ratio: int = 1000


WORKBOOK_LIMITS = ZipLimits(128 * _MIB, 10000, 64 * _MIB, 256 * _MIB)
PDF_ZIP_LIMITS = ZipLimits(1024 * _MIB, 10000, 256 * _MIB, 2 * 1024 * _MIB)


class ArchiveValidationError(ValueError):
    """Archive refused before application-level processing."""


def _fail(path, reason):
    raise ArchiveValidationError(
        tr("Unsafe or invalid ZIP archive {name}: {reason}").format(name=path, reason=reason))


def _directory_count(handle, path, limits):
    """Read only the bounded standard EOCD tail; refuse ZIP64/multidisk."""
    size = os.fstat(handle.fileno()).st_size
    if size > limits.archive_bytes:
        _fail(path, f"archive exceeds {limits.archive_bytes} bytes")
    tail_size = min(size, 65535 + 22 + 20)
    handle.seek(size - tail_size)
    tail = handle.read(tail_size)
    pos = tail.rfind(b"PK\x05\x06")
    if pos < 0 or len(tail) - pos < 22:
        _fail(path, "missing or truncated ZIP end record")
    _, disk, cd_disk, disk_count, count, cd_size, cd_offset, comment = struct.unpack_from(
        "<4s4H2IH", tail, pos)
    if pos + 22 + comment != len(tail):
        _fail(path, "invalid ZIP end record or trailing data")
    if (disk or cd_disk or disk_count != count or count == 0xffff
            or cd_size == 0xffffffff or cd_offset == 0xffffffff
            or (pos >= 20 and tail[pos - 20:pos - 16] == b"PK\x06\x07")):
        _fail(path, "ZIP64 or multi-disk archives are unsupported")
    if count > limits.members or cd_size > limits.directory_bytes:
        _fail(path, "central directory member count or size exceeds limit")
    if cd_offset + cd_size != size - tail_size + pos:
        _fail(path, "invalid central directory bounds")
    return count


def _validate_members(archive, path, limits, workbook, count):
    infos = archive.infolist()
    if len(infos) != count or len(infos) > limits.members:
        _fail(path, "central directory member count mismatch or limit exceeded")
    total = 0
    names = set()
    for info in infos:
        name = info.filename
        if info.flag_bits & 1:
            _fail(path, f"encrypted member: {name}")
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            _fail(path, f"unsupported compression method: {name}")
        if info.file_size > limits.member_bytes:
            _fail(path, f"member exceeds {limits.member_bytes} bytes: {name}")
        total += info.file_size
        if total > limits.total_bytes:
            _fail(path, f"total uncompressed size exceeds {limits.total_bytes} bytes")
        if info.file_size > _MIB and info.file_size > limits.ratio * max(1, info.compress_size):
            _fail(path, f"compression ratio exceeds {limits.ratio}: {name}")
        if workbook:
            parts = name.rstrip("/").split("/")
            if (not name or "\\" in name or ":" in name or any(p in ("", ".", "..") for p in parts)
                    or info.orig_filename != name):
                _fail(path, f"unsafe workbook member name: {name}")
            key = name.rstrip("/").casefold()
            if key in names:
                _fail(path, f"duplicate workbook member: {name}")
            names.add(key)
    # Preflight integrity of every member, even ones the caller will ignore.
    # Small reads avoid materializing untrusted member contents during validation.
    for info in infos:
        actual = 0
        with archive.open(info) as member:
            for chunk in iter(lambda: member.read(64 * 1024), b""):
                actual += len(chunk)
                if actual > info.file_size or actual > limits.member_bytes:
                    _fail(path, f"member exceeded its declared size: {info.filename}")
        if actual != info.file_size:
            _fail(path, f"member size mismatch: {info.filename}")


@contextmanager
def checked_archive(path, *, workbook=True):
    path = Path(path)
    limits = WORKBOOK_LIMITS if workbook else PDF_ZIP_LIMITS
    with path.open("rb") as handle:
        archive = None
        try:
            count = _directory_count(handle, path, limits)
            archive = zipfile.ZipFile(handle)
            _validate_members(archive, path, limits, workbook, count)
        except ArchiveValidationError:
            if archive is not None:
                archive.close()
            raise
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError,
                EOFError, UnicodeError, ValueError, struct.error, zlib.error) as exc:
            if archive is not None:
                archive.close()
            _fail(path, str(exc))
        with archive:
            yield handle, archive


@contextmanager
def checked_workbook(path, **kwargs):
    """Validate and load from the same open file; close both even on failure."""
    from openpyxl import load_workbook

    with checked_archive(path) as (handle, _):
        handle.seek(0)
        try:
            book = load_workbook(handle, **kwargs)
        except Exception as exc:
            _fail(path, f"cannot load workbook: {exc}")
        try:
            yield book
        finally:
            book.close()
