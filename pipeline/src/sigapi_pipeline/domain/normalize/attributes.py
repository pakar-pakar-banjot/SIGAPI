"""Attribute normalization: product of a source ID and confidence class (02-canonical-event-contract §3).

- ``source_id`` -> ``satellite``, ``processing_level`` (SP | NRT) and the expected ``version`` value
  (DQ-14, DQ-15, CR-03). The processing level comes from the request, never from the row.
- ``confidence`` ``l``/``n``/``h`` is kept as ``confidence_raw`` and mapped to ``confidence_class``
  ``low``/``nominal``/``high``; every class is stored (OQ-09), anything else is rejected (DQ-13).

The tables live once, in ``canonical_event`` (the contract reference copy).
"""

from typing import NamedTuple

from sigapi_pipeline import canonical_event as ce
from sigapi_pipeline.canonical_event import RowRejected

PROCESSING_LEVELS = ("SP", "NRT")


class SourceProduct(NamedTuple):
    satellite: str  # N20 | N21
    processing_level: str  # SP | NRT
    version_raw: str  # "2" (SP) | "2.0NRT" (NRT): the value the row's `version` column must have


def source_product(source_id: str) -> SourceProduct:
    """Product attributes of a registered source ID; an unknown source ID is a program error (ValueError)."""
    try:
        return SourceProduct(*ce.SOURCES[source_id])
    except KeyError:
        raise ValueError(f"unknown source_id: {source_id!r}") from None


def confidence_class(confidence_raw: str | None) -> str:
    """FIRMS ``confidence`` -> ``confidence_class``. Surrounding spaces are ignored, case is not."""
    value = (confidence_raw or "").strip()
    if value == "":
        raise RowRejected("MISSING_FIELD", "confidence")  # DQ-02
    try:
        return ce.CONFIDENCE_CLASS[value]
    except KeyError:
        raise RowRejected("INVALID_CONFIDENCE", repr(confidence_raw)) from None  # DQ-13
