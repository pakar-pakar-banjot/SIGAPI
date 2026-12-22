"""S3: parser per registered header and the file rules DQ-01, DQ-14, DQ-15 (03-etl-spec §3, §7).

A FIRMS CSV is plain text: one header line, then one detection per line, values separated by commas and not
quoted. The parser keeps every physical line with its number and exact text, so a rejected row can be found
again in the raw file and the number of rows read equals the manifest column ``rows`` (§0 principle 4: no row
is lost silently).
"""

from dataclasses import dataclass
from typing import Self

from sigapi_pipeline.canonical_event import SOURCES
from sigapi_pipeline.domain.validate.reasons import FILE_REASONS
from sigapi_pipeline.models import ERROR_DETAIL_MAX, RawFile
from sigapi_pipeline.storage.raw_zone import RawZoneError, sha256_hex

# Registered headers (01-dataset/02-data-dictionary, DQ-01). NRT has no `type` column (OQ-12).
NRT_HEADER = (
    "latitude",
    "longitude",
    "bright_ti4",
    "scan",
    "track",
    "acq_date",
    "acq_time",
    "satellite",
    "instrument",
    "confidence",
    "version",
    "bright_ti5",
    "frp",
    "daynight",
)
SP_HEADER = (*NRT_HEADER, "type")
HEADERS = {"SP": SP_HEADER, "NRT": NRT_HEADER}  # by processing level
assert len(SP_HEADER) == 15 and len(NRT_HEADER) == 14

_VALUE_SNIPPET = 80


class FileRejected(Exception):
    """S3 refused the whole file: the run is FAILED with ``error_code`` and nothing of the file is loaded.

    The file stays in the raw zone as evidence. ``detail`` fits the run log limit.
    """

    def __init__(self, error_code: str, detail: str) -> None:
        if error_code not in FILE_REASONS:
            raise ValueError(f"unknown file reason code: {error_code}")
        self.error_code = error_code
        self.detail = detail[:ERROR_DETAIL_MAX]
        super().__init__(f"{error_code}: {self.detail}")


@dataclass(frozen=True)
class Bbox:
    """Extraction box of a request, in degrees. Its edges belong to the box."""

    west: float
    south: float
    east: float
    north: float

    def __post_init__(self) -> None:
        if not (-180 <= self.west < self.east <= 180 and -90 <= self.south < self.north <= 90):
            raise ValueError(f"invalid bbox: {self}")

    @classmethod
    def parse(cls, text: str) -> Self:
        """``W,S,E,N``, the order of the FIRMS Area API."""
        west, south, east, north = (float(part) for part in text.split(","))
        return cls(west, south, east, north)

    def contains(self, latitude: float, longitude: float) -> bool:
        return self.south <= latitude <= self.north and self.west <= longitude <= self.east

    def __str__(self) -> str:
        return f"{self.west:g},{self.south:g},{self.east:g},{self.north:g}"


@dataclass(frozen=True)
class SourceRow:
    """One data line of a source file."""

    line_no: int  # physical line in the file; the header is line 1
    raw_line: str  # the line without its line terminator
    fields: tuple[str, ...]  # raw_line split at the commas, not stripped


@dataclass(frozen=True)
class ValidatedFile:
    """A raw file that passed S3, with what S4 needs to check its rows."""

    raw: RawFile
    header: tuple[str, ...]
    rows: tuple[SourceRow, ...]
    bbox: Bbox  # request metadata for DQ-04


def split_lines(content: bytes) -> list[str]:
    """Physical lines without their terminator (LF or CRLF).

    The number of lines after the header is the manifest definition of ``rows`` (raw_zone.count_data_rows):
    an empty line in the middle or at the end counts as a row and is rejected in S4. Bytes that are not
    UTF-8 become U+FFFD, so the value fails a row rule; the exact bytes stay in the raw zone.
    """
    if not content:
        return []
    pieces = content.split(b"\n")
    if pieces[-1] == b"":
        pieces.pop()
    return [piece.removesuffix(b"\r").decode("utf-8", errors="replace") for piece in pieces]


def parse_content(content: bytes, source_id: str) -> tuple[tuple[str, ...], tuple[SourceRow, ...]]:
    """File content of ``source_id`` -> (header, rows), or :class:`FileRejected`.

    - DQ-01: the first line must be exactly the registered header of the product (SP 15 columns, NRT 14).
    - DQ-15, DQ-14: no row may carry another satellite or version than its source ID. Rows are checked in
      file order, satellite before version; the first mismatch is the reason.

    An EMPTY satellite or version is not a mismatch: it is a missing value (DQ-02) and that row is rejected in
    S4. The same holds for a row that does not have one value per column (e.g. the cut-off last line of a
    truncated response, §12): it cannot be mapped to columns, so it is left to S4.
    """
    if source_id not in SOURCES:
        raise ValueError(f"unknown source_id: {source_id!r}")
    satellite, level, version = SOURCES[source_id]
    header = HEADERS[level]
    lines = split_lines(content)
    if not lines or lines[0] != ",".join(header):
        found = repr(lines[0][:200]) if lines else "an empty file"
        raise FileRejected(
            "SCHEMA_MISMATCH",
            f"{source_id}: line 1 is not the registered {level} header ({len(header)} columns), found {found}",
        )
    rows = tuple(
        SourceRow(line_no, line, tuple(line.split(",")))
        for line_no, line in enumerate(lines[1:], start=2)
    )
    checks = (
        ("satellite", header.index("satellite"), satellite, "SATELLITE_MISMATCH"),
        ("version", header.index("version"), version, "VERSION_MISMATCH"),
    )
    for row in rows:
        if len(row.fields) != len(header):
            continue
        for column, index, expected, code in checks:
            value = row.fields[index].strip()
            if value and value != expected:
                raise FileRejected(
                    code,
                    f"{source_id}: line {row.line_no} has {column}={value[:_VALUE_SNIPPET]!r}, "
                    f"expected {expected!r}",
                )
    return header, rows


def validate_file(raw: RawFile, *, bbox: Bbox) -> ValidatedFile:
    """S3 for one raw-zone file. Raises :class:`FileRejected` (DQ-01, DQ-14, DQ-15).

    The bytes that are parsed must be the bytes the manifest describes, because their SHA-256 becomes the
    provenance of every event of the file (``source_file_sha256``).
    """
    content = raw.read_bytes()
    if sha256_hex(content) != raw.sha256:
        raise RawZoneError(f"raw file differs from its manifest sha256: {raw.source_file}")
    header, rows = parse_content(content, raw.request.source_id)
    return ValidatedFile(raw=raw, header=header, rows=rows, bbox=bbox)
