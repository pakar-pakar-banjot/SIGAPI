"""Absolute read-model aggregate builder and full-rebuild helper (B-P5-003).

Implements docs/03-specs/database/04-aggregates.md:
- Absolute values only (no counter tables, no increment).
- Zero server-side filtering; reads targeted partitions and filters in memory.
- Zero-row cleanup across daily_province_aggregates, daily_frp_histogram, and
  timeline_aggregates (DAILY and MONTHLY).
- Monotonic updates to metadata_registry (SYSTEM/GLOBAL) min_date, max_date,
  and data_updated_at.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sigapi_db.writer import (
    WriterConfig,
    _parse_date,
    _parse_datetime_utc,
    execute_write_with_retry,
)

if TYPE_CHECKING:
    from cassandra.cluster import Session
    from cassandra.query import PreparedStatement

# Canonical 38 BIG province codes (docs/03-specs/data/samples/canonical_event.py)
PROVINCE_CODES: tuple[str, ...] = (
    "11", "12", "13", "14", "15", "16", "17", "18", "19", "21",
    "31", "32", "33", "34", "35", "36", "51", "52", "53", "61",
    "62", "63", "64", "65", "71", "72", "73", "74", "75", "76",
    "81", "82", "91", "92", "93", "94", "95", "96",
)  # fmt: skip

FRP_BIN_EDGES: tuple[tuple[float, str], ...] = (
    (5.0, "01_0-5"),
    (10.0, "02_5-10"),
    (20.0, "03_10-20"),
    (50.0, "04_20-50"),
    (100.0, "05_50-100"),
    (200.0, "06_100-200"),
    (500.0, "07_200-500"),
)
FRP_BIN_OVERFLOW = "08_500+"


def frp_to_bin(frp: float) -> str:
    """Map an FRP value (MW) into one of the 8 fixed bins (02-access-patterns.md §4.5)."""
    val = float(frp)
    for upper, label in FRP_BIN_EDGES:
        if val < upper:
            return label
    return FRP_BIN_OVERFLOW


@dataclass
class _AggBucket:
    detection_count: int = 0
    veg_detection_count: int = 0
    processing_levels: set[str] | None = None

    def add(self, processing_level: str, event_type: int | None) -> None:
        self.detection_count += 1
        if processing_level == "SP" and event_type == 0:
            self.veg_detection_count += 1
        if self.processing_levels is None:
            self.processing_levels = set()
        self.processing_levels.add(processing_level)

    def merge(self, count: int, veg_count: int, levels: Iterable[str] | None) -> None:
        self.detection_count += count
        self.veg_detection_count += veg_count
        if self.processing_levels is None:
            self.processing_levels = set()
        if levels:
            self.processing_levels.update(levels)


class AggregateBuilder:
    """Computes and writes absolute Cassandra read-model aggregates."""

    def __init__(
        self,
        session: Session,
        config: WriterConfig | None = None,
        province_codes: Iterable[str] = PROVINCE_CODES,
    ) -> None:
        self._session = session
        self._config = config or WriterConfig()
        self._province_codes = tuple(province_codes)
        self._prepared: dict[str, PreparedStatement] = {}
        self._prepare_statements()

    def _write(self, query: Any, params: Any = None) -> Any:
        """Idempotent write with bounded retry on transient timeouts (see `execute_write_with_retry`)."""
        return execute_write_with_retry(self._session, self._config, query, params)

    def _prepare(self, name: str, cql: str) -> PreparedStatement:
        stmt = self._session.prepare(cql)
        stmt.consistency_level = self._config.consistency_level
        self._prepared[name] = stmt
        return stmt

    def _prepare_statements(self) -> None:
        self._prepare(
            "select_detail_partition",
            """
            SELECT satellite, confidence_raw, processing_level, type, frp
            FROM detections_by_province_date
            WHERE province_code = ? AND local_date = ?
            """,
        )
        self._prepare(
            "select_daily_prov_date",
            """
            SELECT province_code, satellite, confidence_raw, detection_count
            FROM daily_province_aggregates
            WHERE local_month = ? AND local_date = ?
            """,
        )
        self._prepare(
            "select_daily_prov_month",
            """
            SELECT local_date, province_code, satellite, confidence_raw,
                   detection_count, veg_detection_count, processing_levels
            FROM daily_province_aggregates
            WHERE local_month = ?
            """,
        )
        self._prepare(
            "upsert_daily_prov",
            """
            INSERT INTO daily_province_aggregates (
                local_month, local_date, province_code, satellite, confidence_raw,
                detection_count, veg_detection_count, processing_levels, rebuilt_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
        )
        self._prepare(
            "delete_daily_prov",
            """
            DELETE FROM daily_province_aggregates
            WHERE local_month = ? AND local_date = ? AND province_code = ?
              AND satellite = ? AND confidence_raw = ?
            """,
        )
        self._prepare(
            "select_hist_date",
            """
            SELECT province_code, satellite, confidence_raw, frp_bin, detection_count
            FROM daily_frp_histogram
            WHERE local_month = ? AND local_date = ?
            """,
        )
        self._prepare(
            "upsert_hist",
            """
            INSERT INTO daily_frp_histogram (
                local_month, local_date, province_code, satellite, confidence_raw, frp_bin,
                detection_count, veg_detection_count, rebuilt_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
        )
        self._prepare(
            "delete_hist",
            """
            DELETE FROM daily_frp_histogram
            WHERE local_month = ? AND local_date = ? AND province_code = ?
              AND satellite = ? AND confidence_raw = ? AND frp_bin = ?
            """,
        )
        self._prepare(
            "select_timeline_period",
            """
            SELECT satellite, confidence_raw, detection_count
            FROM timeline_aggregates
            WHERE scope_key = ? AND granularity = ? AND period_start = ?
            """,
        )
        self._prepare(
            "upsert_timeline",
            """
            INSERT INTO timeline_aggregates (
                scope_key, granularity, period_start, satellite, confidence_raw,
                detection_count, veg_detection_count, processing_levels, rebuilt_at_utc
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
        )
        self._prepare(
            "delete_timeline",
            """
            DELETE FROM timeline_aggregates
            WHERE scope_key = ? AND granularity = ? AND period_start = ?
              AND satellite = ? AND confidence_raw = ?
            """,
        )
        self._prepare(
            "select_system_meta",
            """
            SELECT min_date, max_date, data_updated_at
            FROM metadata_registry
            WHERE registry_scope = 'GLOBAL' AND entry_type = 'SYSTEM' AND entry_key = 'GLOBAL'
            """,
        )
        self._prepare(
            "upsert_system_meta",
            """
            INSERT INTO metadata_registry (
                registry_scope, entry_type, entry_key,
                min_date, max_date, data_updated_at, updated_at_utc
            ) VALUES ('GLOBAL', 'SYSTEM', 'GLOBAL', ?, ?, ?, ?)
            """,
        )

    def recompute_aggregates(
        self,
        satellite: str,
        local_dates: Iterable[date | str],
        *,
        province_codes: Iterable[str] | None = None,
    ) -> dict[str, int]:
        """Recompute all absolute aggregates for (satellite, local_dates).

        Follows 04-aggregates.md §3.2:
        - Steps 1-4a per local_date (detail scan, daily_province_aggregates,
          daily_frp_histogram, timeline DAILY + zero-row cleanup).
        - Step 4b once per distinct local_month (timeline MONTHLY + zero-row cleanup).
        - Step 5 monotonic update to metadata_registry SYSTEM/GLOBAL.
        """
        dates = sorted({_parse_date(d) for d in local_dates})
        if not dates:
            return {
                "dates_processed": 0,
                "months_processed": 0,
                "daily_rows_written": 0,
                "daily_rows_deleted": 0,
                "hist_rows_written": 0,
                "hist_rows_deleted": 0,
                "timeline_rows_written": 0,
                "timeline_rows_deleted": 0,
            }

        provinces = tuple(province_codes) if province_codes is not None else self._province_codes
        now_utc = datetime.now(UTC)

        daily_written = 0
        daily_deleted = 0
        hist_written = 0
        hist_deleted = 0
        timeline_written = 0
        timeline_deleted = 0
        dates_with_data: list[date] = []
        distinct_months: set[str] = set()

        for loc_date in dates:
            loc_month = loc_date.strftime("%Y-%m")
            distinct_months.add(loc_month)

            # 1-2. Read detail partitions for each province and aggregate for target satellite
            daily_buckets: dict[tuple[str, str], _AggBucket] = defaultdict(_AggBucket)
            hist_buckets: dict[tuple[str, str, str], tuple[int, int]] = defaultdict(lambda: (0, 0))

            for prov in provinces:
                rows = self._session.execute(
                    self._prepared["select_detail_partition"], (prov, loc_date)
                )
                for row in rows:
                    if row.satellite != satellite:
                        continue
                    conf = str(row.confidence_raw)
                    proc = str(row.processing_level)
                    ev_type = int(row.type) if row.type is not None else None
                    daily_buckets[(prov, conf)].add(proc, ev_type)

                    fbin = frp_to_bin(float(row.frp))
                    cur_cnt, cur_veg = hist_buckets[(prov, conf, fbin)]
                    hist_buckets[(prov, conf, fbin)] = (
                        cur_cnt + 1,
                        cur_veg + (1 if proc == "SP" and ev_type == 0 else 0),
                    )

            if daily_buckets:
                dates_with_data.append(loc_date)

            # 3a. daily_province_aggregates upsert + zero-row cleanup
            existing_daily_rows = list(
                self._session.execute(
                    self._prepared["select_daily_prov_date"], (loc_month, loc_date)
                )
            )
            existing_daily_keys = {
                (row.province_code, row.confidence_raw)
                for row in existing_daily_rows
                if row.satellite == satellite
            }
            existing_provs_for_date = {prov for prov, _ in existing_daily_keys}

            for (prov, conf), bucket in daily_buckets.items():
                self._write(
                    self._prepared["upsert_daily_prov"],
                    (
                        loc_month,
                        loc_date,
                        prov,
                        satellite,
                        conf,
                        bucket.detection_count,
                        bucket.veg_detection_count,
                        bucket.processing_levels or set(),
                        now_utc,
                    ),
                )
                daily_written += 1

            for stale_prov, stale_conf in existing_daily_keys - set(daily_buckets):
                self._write(
                    self._prepared["delete_daily_prov"],
                    (loc_month, loc_date, stale_prov, satellite, stale_conf),
                )
                daily_deleted += 1

            # 3b. daily_frp_histogram upsert + zero-row cleanup
            existing_hist_rows = list(
                self._session.execute(self._prepared["select_hist_date"], (loc_month, loc_date))
            )
            existing_hist_keys = {
                (row.province_code, row.confidence_raw, row.frp_bin)
                for row in existing_hist_rows
                if row.satellite == satellite
            }

            for (prov, conf, fbin), (cnt, veg_cnt) in hist_buckets.items():
                self._write(
                    self._prepared["upsert_hist"],
                    (loc_month, loc_date, prov, satellite, conf, fbin, cnt, veg_cnt, now_utc),
                )
                hist_written += 1

            for stale_prov, stale_conf, stale_bin in existing_hist_keys - set(hist_buckets):
                self._write(
                    self._prepared["delete_hist"],
                    (loc_month, loc_date, stale_prov, satellite, stale_conf, stale_bin),
                )
                hist_deleted += 1

            # 4a. timeline_aggregates (DAILY) upsert + zero-row cleanup
            daily_timeline_by_scope: dict[str, dict[str, _AggBucket]] = defaultdict(
                lambda: defaultdict(_AggBucket)
            )
            for (prov, conf), bucket in daily_buckets.items():
                daily_timeline_by_scope[prov][conf].merge(
                    bucket.detection_count, bucket.veg_detection_count, bucket.processing_levels
                )
                daily_timeline_by_scope["NATIONAL"][conf].merge(
                    bucket.detection_count, bucket.veg_detection_count, bucket.processing_levels
                )

            affected_scopes = (
                {"NATIONAL"} | {prov for prov, _ in daily_buckets} | existing_provs_for_date
            )
            for scope_key in sorted(affected_scopes):
                w, d = self._sync_timeline_period(
                    scope_key,
                    "DAILY",
                    loc_date,
                    satellite,
                    daily_timeline_by_scope.get(scope_key, {}),
                    now_utc,
                )
                timeline_written += w
                timeline_deleted += d

        # 4b. timeline_aggregates (MONTHLY) once per distinct local_month
        for loc_month in sorted(distinct_months):
            year_str, month_str = loc_month.split("-")
            month_start = date(int(year_str), int(month_str), 1)
            month_rows = list(
                self._session.execute(self._prepared["select_daily_prov_month"], (loc_month,))
            )
            monthly_by_scope: dict[str, dict[str, _AggBucket]] = defaultdict(
                lambda: defaultdict(_AggBucket)
            )
            for row in month_rows:
                if row.satellite != satellite:
                    continue
                conf = str(row.confidence_raw)
                prov = str(row.province_code)
                cnt = int(row.detection_count)
                veg = int(row.veg_detection_count)
                levels = row.processing_levels or set()
                monthly_by_scope[prov][conf].merge(cnt, veg, levels)
                monthly_by_scope["NATIONAL"][conf].merge(cnt, veg, levels)

            monthly_scopes = {"NATIONAL"} | set(provinces) | set(monthly_by_scope)
            for scope_key in sorted(monthly_scopes):
                w, d = self._sync_timeline_period(
                    scope_key,
                    "MONTHLY",
                    month_start,
                    satellite,
                    monthly_by_scope.get(scope_key, {}),
                    now_utc,
                )
                timeline_written += w
                timeline_deleted += d

        # 5. Monotonic update to metadata_registry SYSTEM/GLOBAL
        self._update_system_metadata(dates_with_data, now_utc)

        return {
            "dates_processed": len(dates),
            "months_processed": len(distinct_months),
            "daily_rows_written": daily_written,
            "daily_rows_deleted": daily_deleted,
            "hist_rows_written": hist_written,
            "hist_rows_deleted": hist_deleted,
            "timeline_rows_written": timeline_written,
            "timeline_rows_deleted": timeline_deleted,
        }

    def _sync_timeline_period(
        self,
        scope_key: str,
        granularity: str,
        period_start: date,
        satellite: str,
        buckets_by_conf: dict[str, _AggBucket],
        now_utc: datetime,
    ) -> tuple[int, int]:
        existing_rows = list(
            self._session.execute(
                self._prepared["select_timeline_period"],
                (scope_key, granularity, period_start),
            )
        )
        existing_confs = {row.confidence_raw for row in existing_rows if row.satellite == satellite}

        written = 0
        deleted = 0
        new_confs: set[str] = set()
        for conf, bucket in buckets_by_conf.items():
            if bucket.detection_count > 0:
                self._write(
                    self._prepared["upsert_timeline"],
                    (
                        scope_key,
                        granularity,
                        period_start,
                        satellite,
                        conf,
                        bucket.detection_count,
                        bucket.veg_detection_count,
                        bucket.processing_levels or set(),
                        now_utc,
                    ),
                )
                new_confs.add(conf)
                written += 1

        for stale_conf in existing_confs - new_confs:
            self._write(
                self._prepared["delete_timeline"],
                (scope_key, granularity, period_start, satellite, stale_conf),
            )
            deleted += 1

        return written, deleted

    def _update_system_metadata(self, dates_with_data: list[date], now_utc: datetime) -> None:
        existing = list(self._session.execute(self._prepared["select_system_meta"]))
        existing_min = (
            _parse_date(existing[0].min_date)
            if existing and existing[0].min_date is not None
            else None
        )
        existing_max = (
            _parse_date(existing[0].max_date)
            if existing and existing[0].max_date is not None
            else None
        )
        existing_updated = (
            _parse_datetime_utc(existing[0].data_updated_at)
            if existing and existing[0].data_updated_at is not None
            else None
        )

        new_min = existing_min
        new_max = existing_max
        if dates_with_data:
            d_min = min(dates_with_data)
            d_max = max(dates_with_data)
            new_min = d_min if new_min is None else min(new_min, d_min)
            new_max = d_max if new_max is None else max(new_max, d_max)

        new_updated = now_utc if existing_updated is None else max(existing_updated, now_utc)
        self._write(
            self._prepared["upsert_system_meta"],
            (new_min, new_max, new_updated, now_utc),
        )

    def full_rebuild(
        self,
        date_from: date | str,
        date_to: date | str,
        *,
        satellites: Iterable[str] = ("N20", "N21"),
        province_codes: Iterable[str] | None = None,
    ) -> dict[str, int]:
        """Rebuild aggregates for every calendar local_date in [date_from, date_to] (Procedure A)."""
        start = _parse_date(date_from)
        end = _parse_date(date_to)
        if end < start:
            raise ValueError(f"date_to ({end}) must be >= date_from ({start})")

        by_month: dict[str, list[date]] = defaultdict(list)
        cur = start
        while cur <= end:
            by_month[cur.strftime("%Y-%m")].append(cur)
            cur += timedelta(days=1)

        totals: dict[str, int] = defaultdict(int)
        for sat in satellites:
            for month_dates in by_month.values():
                res = self.recompute_aggregates(sat, month_dates, province_codes=province_codes)
                for key, val in res.items():
                    totals[key] += val
        return dict(totals)

    def verify_consistency(
        self,
        satellite: str,
        local_dates: Iterable[date | str],
        *,
        province_codes: Iterable[str] | None = None,
    ) -> dict[str, Any]:
        """Verify SEM-00 invariants: detail == daily_province == timeline DAILY == histogram."""
        dates = sorted({_parse_date(d) for d in local_dates})
        provinces = tuple(province_codes) if province_codes is not None else self._province_codes

        detail_count = 0
        daily_prov_sum = 0
        timeline_daily_national_sum = 0
        hist_sum = 0

        for loc_date in dates:
            loc_month = loc_date.strftime("%Y-%m")
            for prov in provinces:
                for row in self._session.execute(
                    self._prepared["select_detail_partition"], (prov, loc_date)
                ):
                    if row.satellite == satellite:
                        detail_count += 1

            for row in self._session.execute(
                self._prepared["select_daily_prov_date"], (loc_month, loc_date)
            ):
                if row.satellite == satellite and row.province_code in provinces:
                    daily_prov_sum += int(row.detection_count)

            for row in self._session.execute(
                self._prepared["select_timeline_period"], ("NATIONAL", "DAILY", loc_date)
            ):
                if row.satellite == satellite:
                    timeline_daily_national_sum += int(row.detection_count)

            for row in self._session.execute(
                self._prepared["select_hist_date"], (loc_month, loc_date)
            ):
                if row.satellite == satellite and row.province_code in provinces:
                    hist_sum += int(row.detection_count)

        consistent = detail_count == daily_prov_sum == timeline_daily_national_sum == hist_sum
        return {
            "detail_count": detail_count,
            "daily_province_sum": daily_prov_sum,
            "timeline_daily_national_sum": timeline_daily_national_sum,
            "histogram_sum": hist_sum,
            "consistent": consistent,
        }
