"""Repository kontrak C: antarmuka per Q-xx, baris per tabel, fake in-memory (C-P6-002).

Repository Cassandra (C-P6-007) ada di `.cassandra`; tidak diimpor di sini agar paket tetap ringan.
"""

from .fake import InMemoryRepository
from .protocol import HotspotRepository, RepositoryUnavailable
from .rows import (
    FRP_BINS,
    CoverageRow,
    DetectionRow,
    FrpHistogramRow,
    IngestRunRow,
    OutsideCountRow,
    ProvinceAggregateRow,
    RegistryRow,
    TimelineRow,
    frp_bin,
    local_month,
)

__all__ = [
    "FRP_BINS",
    "CoverageRow",
    "DetectionRow",
    "FrpHistogramRow",
    "HotspotRepository",
    "InMemoryRepository",
    "IngestRunRow",
    "OutsideCountRow",
    "ProvinceAggregateRow",
    "RegistryRow",
    "RepositoryUnavailable",
    "TimelineRow",
    "frp_bin",
    "local_month",
]
