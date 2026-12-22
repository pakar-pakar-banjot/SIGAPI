"""Time and attribute normalization (A-P5-003; SEM-03, 02-canonical-event-contract §3, §5).

- ``times``: UTC timestamp from ``acq_date`` + padded ``acq_time``, local date per province zone
  (WIB/WITA/WIT), and the UTC <-> local date windows that S7 and the NRT->SP replacement need.
- ``attributes``: processing level and product of a source ID, confidence class.

S4 builds every event with ``canonical_event.build_event``; these functions call the same rules, so a value
computed here always equals the field of the event.
"""

from sigapi_pipeline.domain.normalize.attributes import (
    PROCESSING_LEVELS,
    SourceProduct,
    confidence_class,
    source_product,
)
from sigapi_pipeline.domain.normalize.times import (
    ZONES,
    acq_datetime_utc,
    format_utc,
    local_date,
    local_dates_of_utc_dates,
    pad_acq_time,
    province_local_date,
    rollover_hour_utc,
    utc_dates_of_local_date,
    utc_window,
    zone_of,
)

__all__ = [
    "PROCESSING_LEVELS",
    "ZONES",
    "SourceProduct",
    "acq_datetime_utc",
    "confidence_class",
    "format_utc",
    "local_date",
    "local_dates_of_utc_dates",
    "pad_acq_time",
    "province_local_date",
    "rollover_hour_utc",
    "source_product",
    "utc_dates_of_local_date",
    "utc_window",
    "zone_of",
]
