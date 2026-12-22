"""Where S7 and S8 write: the R2 writer, aggregate builder and run log store (contract B, 03-etl-spec §13).

The pipeline has no CQL. :class:`Sink` names the calls it needs; :class:`CassandraSink` passes each one to
``sigapi_db``. ``sigapi_db`` is imported only inside :func:`connect_cassandra`, because
``cassandra-driver`` cannot be imported on Windows with Python 3.13 (no event loop), and S1-S6 and the tests
must still work there.
"""

import os
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import date
from typing import Protocol

from sigapi_pipeline.config import ConfigError

DEFAULT_KEYSPACE = "nusafire_dev"


class Sink(Protocol):
    """Every write is idempotent (absolute values, upsert by key)."""

    def upsert_events(self, events: list[dict]) -> None: ...

    def delete_events_for_source_date(
        self,
        satellite: str,
        source_acq_date_utc: date,
        *,
        processing_level: str | None = None,
    ) -> int: ...

    def recompute_aggregates(self, satellite: str, local_dates: Iterable[date]) -> None: ...

    def upsert_coverage(self, records: list[dict]) -> None: ...

    def upsert_outside_counts(
        self, records: list[dict], *, satellite: str, window_dates: list[date]
    ) -> None: ...

    def record_run(self, run: dict) -> None: ...

    def upsert_source_status(self, status: dict) -> None: ...

    def get_source_statuses(self) -> list[dict]: ...

    def seed_source_metadata(self, sources: list[dict]) -> None: ...


class CassandraSink:
    """:class:`Sink` over the three R2 classes. Run log and source status go through ``RunLogStore``."""

    def __init__(self, writer, aggregates, run_log) -> None:
        self._writer = writer
        self._aggregates = aggregates
        self._run_log = run_log

    def upsert_events(self, events: list[dict]) -> None:
        self._writer.upsert_events(events)

    def delete_events_for_source_date(
        self,
        satellite: str,
        source_acq_date_utc: date,
        *,
        processing_level: str | None = None,
    ) -> int:
        return self._writer.delete_events_for_source_date(
            satellite, source_acq_date_utc, processing_level=processing_level
        )

    def recompute_aggregates(self, satellite: str, local_dates: Iterable[date]) -> None:
        self._aggregates.recompute_aggregates(satellite, local_dates)

    def upsert_coverage(self, records: list[dict]) -> None:
        self._writer.upsert_coverage(records)

    def upsert_outside_counts(
        self, records: list[dict], *, satellite: str, window_dates: list[date]
    ) -> None:
        self._writer.upsert_outside_counts(records, satellite=satellite, window_dates=window_dates)

    def record_run(self, run: dict) -> None:
        self._run_log.record_run(run)

    def upsert_source_status(self, status: dict) -> None:
        self._run_log.upsert_source_status(status)

    def get_source_statuses(self) -> list[dict]:
        return self._run_log.get_source_statuses()

    def seed_source_metadata(self, sources: list[dict]) -> None:
        self._run_log.seed_source_metadata(sources)


@contextmanager
def connect_cassandra(env: Mapping[str, str] | None = None) -> Iterator[CassandraSink]:
    """Session from ``CASSANDRA_HOSTS`` / ``CASSANDRA_PORT`` / ``CASSANDRA_KEYSPACE`` (names of the Compose
    stack). The schema must already be migrated (db/scripts/migrate.sh)."""
    env = os.environ if env is None else env
    raw_hosts = env.get("CASSANDRA_HOSTS", "").strip() or "127.0.0.1"
    hosts = [h.strip() for h in raw_hosts.split(",") if h.strip()]
    if not hosts:
        raise ConfigError("CASSANDRA_HOSTS must contain at least one host")
    port_text = env.get("CASSANDRA_PORT", "").strip() or "9042"
    try:
        port = int(port_text)
    except ValueError:
        raise ConfigError("CASSANDRA_PORT must be an integer") from None
    if not 1 <= port <= 65535:
        raise ConfigError("CASSANDRA_PORT must be between 1 and 65535")
    keyspace = env.get("CASSANDRA_KEYSPACE", "").strip() or DEFAULT_KEYSPACE

    from cassandra.cluster import EXEC_PROFILE_DEFAULT, Cluster, ExecutionProfile
    from cassandra.policies import DCAwareRoundRobinPolicy, TokenAwarePolicy
    from sigapi_db import AggregateBuilder, CassandraWriter, RunLogStore

    # The local datacenter is the one of the contact points (single DC: dev and the 3-node cluster).
    profile = ExecutionProfile(load_balancing_policy=TokenAwarePolicy(DCAwareRoundRobinPolicy()))
    cluster = Cluster(
        hosts,
        port=port,
        protocol_version=5,
        execution_profiles={EXEC_PROFILE_DEFAULT: profile},
    )
    try:
        try:
            session = cluster.connect(keyspace)
            sink = CassandraSink(
                CassandraWriter(session), AggregateBuilder(session), RunLogStore(session)
            )
        except Exception as exc:
            # No host, unknown keyspace, or unmigrated schema: stop before any request.
            raise ConfigError(
                f"Cassandra not usable at {','.join(hosts)}:{port} keyspace {keyspace}: "
                f"{type(exc).__name__}"
            ) from exc
        yield sink
    finally:
        cluster.shutdown()
