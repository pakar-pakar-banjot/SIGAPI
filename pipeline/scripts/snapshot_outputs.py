"""Refactor safety net: run every CLI command offline over fixed inputs and write everything it produced.

Usage, from the repo root (the BIG snapshot and a few raw units are read from the main checkout's data/,
read-only; everything is written below --out):

    uv run --project pipeline python pipeline/scripts/snapshot_outputs.py \
        --data-dir D:/Kuliah/apiwowok/data --out <dir>

Then compare two snapshots with ``diff -r <before> <after>``. The output holds, per command: exit code,
stdout/stderr, log lines (DEBUG and up, after the redacting filter that ``main`` installs), every FIRMS request
and every pause, every call to the writer (sink) in order, and finally every file under DATA_DIR except the raw
CSVs themselves (their bytes are inputs; the manifest records their SHA-256).

Nothing here is volatile: the clock, the transport, the sink and the environment are all fixed. The only
rewritten values are the temporary directory (``<TMP>``), the fake MAP_KEY (``<KEY>`` in request URLs) and the
age in seconds of a lock file the scenario writes itself (``renewed <N> s ago``, ``(<N> s old)``;
wall-clock time).
No network: FIRMS is a scripted transport and the database is an in-memory recording sink.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

try:  # the CLI moves during the refactor; the call itself does not change
    from sigapi_pipeline.cli import main
except ImportError:
    from sigapi_pipeline.cli import main
from sigapi_pipeline.sources.http import HttpResponse

FAKE_KEY = "".join(format(i % 16, "x") for i in range(32))  # same shape as a real MAP_KEY, not one
FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "firms"
BOUNDARIES = "boundaries/big_kabkota_2026_06_off0.001"

SP20 = "VIIRS_NOAA20_SP"
SP21 = "VIIRS_NOAA21_SP"
NRT20 = "VIIRS_NOAA20_NRT"
NRT21 = "VIIRS_NOAA21_NRT"
SP_HEADER = (
    "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,"
    "version,bright_ti5,frp,daynight,type"
)
NRT_HEADER = SP_HEADER.removesuffix(",type")


# --- inputs -------------------------------------------------------------------------------------------------


def _dirty_sp_unit() -> bytes:
    """N20 SP window 2023-01-11 (5 days): one row per reason code, duplicates, flags and odd bytes."""
    good = "-2.88674,116.2264,327.42,0.34,0.56,2023-01-11,508,N20,VIIRS,n,2,271.36,1.66,D,0"
    rows = [
        good,
        good,  # exact copy: duplicate, not a conflict
        good.replace(",1.66,D,0", ",9.99,D,0"),  # same identity, higher frp: kept, conflict
        "-7e-05,116.2264,327.42,0.34,0.56,2023-01-12,508,N20,VIIRS,n,2,271.36,1.66,D,0",
        "-2.1,113.9,367,0.34,0.56,2023-01-12,1803,N20,VIIRS,h,2,271.36,0,N,0",  # TI4_SATURATED + FRP_ZERO
        "5.28458,116.18638,334.92,0.51,0.49,2023-01-13,510,N20,VIIRS,l,2,295.36,2.95,D,0",  # OUTSIDE?
        "-2.5,114.0,320,0.3,0.4,2023-01-13,510,N20,VIIRS,n,2,290,3,D,",  # empty type: accepted
        "-2.5,114.0,320,0.3,0.4,2023-01-13,510,N20,VIIRS,n,2,290,3,D,2",  # NON_VEGETATION_TYPE
        "-2.5,114.0,320,0.3",  # MISSING_FIELD (too few columns)
        good + ",extra",  # CONTRACT_VIOLATION (too many)
        "",  # empty line
        good.replace("327.42", "abc"),  # NON_NUMERIC
        good.replace("-2.88674", "20.0"),  # COORD_OUT_OF_RANGE (bbox)
        good.replace(",508,", ",2460,"),  # INVALID_TIME
        good.replace("2023-01-11", "2023-01-20"),  # OUT_OF_WINDOW
        good.replace(",n,2,", ",x,2,"),  # INVALID_CONFIDENCE
        good.replace(",D,0", ",D,7"),  # CONTRACT_VIOLATION type
        good.replace(",1.66,", ",-1,"),  # CONTRACT_VIOLATION negative frp
        good.replace(",D,0", ",X,0"),  # CONTRACT_VIOLATION daynight
        good.replace("VIIRS", "MODIS"),  # CONTRACT_VIOLATION instrument
        good.replace("2023-01-11", "2023-1-11"),  # CONTRACT_VIOLATION acq_date
        good.replace(",N20,", ",,"),  # MISSING_FIELD satellite
        good.replace(",n,2,", ",,2,"),  # MISSING_FIELD confidence
        good.replace("116.2264", "1e400"),  # overflow -> out of range
        good.replace("116.2264", "+116.2264"),  # NON_NUMERIC
    ]
    text = SP_HEADER + "\n" + "\n".join(rows) + "\n"
    return (
        text.encode("utf-8")
        + b"-2.6,114.1,320,0.3,0.4,2023-01-14,510,N20,VIIRS,n,2,29\xff0,3,D,0\r\n"
    )


def _sp_from_nrt(nrt: bytes) -> bytes:
    """A made-up SP file with the rows of an NRT file (reconcile input): version 2 and a type column."""
    lines = nrt.decode("utf-8").splitlines()
    rows = [line.replace(",2.0NRT,", ",2,") + ",0" for line in lines[1:]]
    return (SP_HEADER + "\n" + "\n".join(rows) + "\n").encode("utf-8")


class Transport:
    """Scripted FIRMS: area responses per (source, DATE, N), each a list consumed in order (last one repeats)."""

    def __init__(self, data_dir: Path) -> None:
        self.calls: list[str] = []
        self.area: dict[tuple[str, str, int], list] = {}
        self.missing_data: HttpResponse | Exception = HttpResponse(
            200,
            json.dumps(
                {"html": "<table><tr><td>2023-01-03</td><td>NOAA-20 (VIIRS)</td></tr></table>"}
            ).encode(),
        )
        self.status_body = json.dumps({"current_transactions": 0}).encode()
        empty_sp = (SP_HEADER + "\n").encode()
        empty_nrt = (NRT_HEADER + "\n").encode()
        self.default = {SP20: empty_sp, SP21: empty_sp, NRT20: empty_nrt, NRT21: empty_nrt}
        real = data_dir / "firms" / "raw"
        for source, day in (
            (SP20, "2023-01-01"),
            (SP20, "2023-01-06"),
            (SP21, "2023-03-01"),
            (SP21, "2023-03-06"),
        ):
            self.area[(source, day, 5)] = [
                HttpResponse(200, (real / source / f"{day}_5d.csv").read_bytes())
            ]
        self.area[(SP20, "2023-01-11", 5)] = [HttpResponse(200, _dirty_sp_unit())]
        self.area[(SP20, "2023-01-16", 5)] = [
            HttpResponse(200, b"lat,lon\n1,2\n")
        ]  # not a FIRMS CSV
        satellite_mix = (
            SP_HEADER + "\n-2.5,114.0,320,0.3,0.4,2023-01-21,510,N21,VIIRS,n,2,290,3,D,0\n"
        )
        self.area[(SP20, "2023-01-21", 5)] = [HttpResponse(200, satellite_mix.encode())]
        self.area[(SP20, "2023-01-26", 5)] = [HttpResponse(500, b"Internal Server Error")]
        self.area[(SP20, "2023-01-31", 5)] = [
            HttpResponse(503, b"busy"),
            OSError("connection reset"),
            HttpResponse(200, (FIXTURES / SP20 / "2023-01-01_5d.csv").read_bytes()),
        ]
        self.area[(SP20, "2023-02-05", 5)] = [
            HttpResponse(200, f"Invalid MAP_KEY {FAKE_KEY}.".encode())
        ]
        nrt_row = "-2.5,114.0,320,0.3,0.4,2023-02-10,510,N20,VIIRS,n,2,290,3,D"
        self.area[(SP20, "2023-02-10", 5)] = [
            HttpResponse(200, f"{NRT_HEADER}\n{nrt_row}\n".encode())
        ]
        version_mix = (
            SP_HEADER + "\n-2.5,114.0,320,0.3,0.4,2023-02-15,510,N20,VIIRS,n,2.0NRT,290,3,D,0\n"
        )
        self.area[(SP20, "2023-02-15", 5)] = [HttpResponse(200, version_mix.encode())]
        nrt_real = real / NRT20 / "2026-08-01_5d.csv"
        nrt = (
            nrt_real.read_bytes()
            if nrt_real.exists()
            else (FIXTURES / NRT20 / "2026-08-01_5d.csv").read_bytes()
        )
        self.area[(NRT20, "2026-08-01", 5)] = [HttpResponse(200, nrt)]
        self.area[(SP20, "2026-08-01", 5)] = [HttpResponse(200, _sp_from_nrt(nrt))]

    def __call__(self, url: str, timeout: float) -> HttpResponse:
        self.calls.append(f"{url.replace(FAKE_KEY, '<KEY>')} timeout={timeout}")
        if "/api/missing_data/" in url:
            if isinstance(self.missing_data, Exception):
                raise self.missing_data
            return self.missing_data
        if "/mapserver/mapkey_status/" in url:
            return HttpResponse(200, self.status_body)
        parts = url.split("/")
        source, days, day = parts[-4], int(parts[-2]), parts[-1]
        queue = self.area.get((source, day, days))
        if not queue:
            return HttpResponse(200, self.default[source])
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item


class Clock:
    def __init__(self, start: datetime) -> None:
        self.moment = start

    def __call__(self) -> datetime:
        current = self.moment
        self.moment += timedelta(minutes=1)
        return current


def _jsonable(value):
    if isinstance(value, date | datetime):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple | set | frozenset):
        items = [_jsonable(v) for v in value]
        return sorted(items, key=json.dumps) if isinstance(value, set | frozenset) else items
    return value


class RecordingSink:
    """Every writer call in order, with its arguments; enough state to answer ``get_source_statuses``."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self.statuses: dict[str, dict] = {}
        self.events: dict[str, dict] = {}

    def _record(self, name: str, **kwargs) -> None:
        self.calls.append({"call": name, **_jsonable(kwargs)})

    def upsert_events(self, events) -> None:
        self._record("upsert_events", events=list(events))
        for event in events:
            self.events[event["detection_id"]] = dict(event)

    def delete_events_for_source_date(
        self, satellite, source_acq_date_utc, *, processing_level=None
    ):
        day = source_acq_date_utc.isoformat()
        victims = [
            k
            for k, e in self.events.items()
            if e["satellite"] == satellite
            and e["source_acq_date_utc"] == day
            and (processing_level is None or e["processing_level"] == processing_level)
        ]
        for k in victims:
            del self.events[k]
        self._record(
            "delete_events_for_source_date",
            satellite=satellite,
            day=day,
            processing_level=processing_level,
            deleted=len(victims),
        )
        return len(victims)

    def recompute_aggregates(self, satellite, local_dates) -> None:
        self._record("recompute_aggregates", satellite=satellite, local_dates=list(local_dates))

    def upsert_coverage(self, records) -> None:
        self._record("upsert_coverage", records=list(records))

    def upsert_outside_counts(self, records, *, satellite, window_dates) -> None:
        self._record(
            "upsert_outside_counts",
            records=list(records),
            satellite=satellite,
            window_dates=list(window_dates),
        )

    def record_run(self, run) -> None:
        self._record("record_run", run=dict(run))

    def upsert_source_status(self, status) -> None:
        self._record("upsert_source_status", status=dict(status))
        self.statuses[status["source_id"]] = dict(status)

    def get_source_statuses(self):
        return [dict(s) for s in self.statuses.values()]

    def seed_source_metadata(self, sources) -> None:
        self._record("seed_source_metadata", sources=list(sources))


class LogCapture(logging.Handler):
    def __init__(self) -> None:
        super().__init__(level=logging.DEBUG)
        self.lines: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        text = f"{record.levelname} {record.name} {record.getMessage()}"
        if record.exc_text:
            text += "\n" + record.exc_text
        self.lines.append(text)


# --- scenario -----------------------------------------------------------------------------------------------


class Snapshot:
    def __init__(self, out: Path, tmp: Path, real_data: Path) -> None:
        self.out = out
        self.tmp = tmp
        self.data = tmp / "data"
        self.transport = Transport(real_data)
        self.sink = RecordingSink()
        self.capture = LogCapture()
        self.step = 0
        self.leaks: list[str] = []
        root = logging.getLogger()
        root.handlers[:] = [self.capture]
        root.setLevel(logging.DEBUG)
        shutil.copytree(real_data / BOUNDARIES, self.data / BOUNDARIES)

    def normalize(self, text: str) -> str:
        for form in {str(self.tmp), self.tmp.as_posix(), str(self.tmp).replace("\\", "\\\\")}:
            text = text.replace(form, "<TMP>")
        # The only wall-clock value: the age of a lock file written by the scenario a moment earlier.
        text = re.sub(r"renewed \d+ s ago", "renewed <N> s ago", text)
        text = re.sub(r"\(\d+ s old\)", "(<N> s old)", text)
        return text.replace(FAKE_KEY, "<KEY>")

    def run(
        self,
        name: str,
        argv: list[str],
        *,
        now: datetime,
        env: dict[str, str] | None = None,
        connect: Callable | None = None,
        before: Callable[[], None] | None = None,
    ) -> int:
        self.step += 1
        label = f"{self.step:02d}-{name}"
        environment = {"FIRMS_MAP_KEY": FAKE_KEY, "DATA_DIR": str(self.data)}
        environment.update(env or {})
        for key in [
            k for k in os.environ if k.startswith(("FIRMS_", "SP_END_DATE_", "POLL_INTERVAL_"))
        ]:
            del os.environ[key]
        os.environ.update(environment)
        if before:
            before()
        self.capture.lines.clear()
        for handler in logging.getLogger().handlers:
            handler.filters.clear()
        calls_before = len(self.transport.calls)
        sink_before = len(self.sink.calls)
        sleeps: list[float] = []

        @contextlib.contextmanager
        def default_connect():
            yield self.sink

        dependencies = {
            "connect": connect or default_connect,
            "transport": self.transport,
            "now": Clock(now),
            "sleep": sleeps.append,
            "monotonic": time.monotonic,
        }
        out_buffer, stderr = io.BytesIO(), io.StringIO()
        real_stdout, real_stderr = sys.stdout, sys.stderr
        wrapper = io.TextIOWrapper(out_buffer, encoding="utf-8", write_through=True)
        sys.stdout = wrapper
        sys.stderr = stderr
        try:
            code = main(argv, **({} if argv[0] == "dq-report" else dependencies))
        except SystemExit as exc:
            code = f"SystemExit({exc.code})"
        finally:
            wrapper.flush()
            stdout_text = out_buffer.getvalue().decode("utf-8")
            sys.stdout, sys.stderr = real_stdout, real_stderr
        sink_json = json.dumps(self.sink.calls[sink_before:])
        raw = {
            "stdout": stdout_text,
            "stderr": stderr.getvalue(),
            "logs": "\n".join(self.capture.lines),
            "sink": sink_json,
        }
        result = {
            "argv": [self.normalize(arg) for arg in argv],
            "exit": code,
            "key_leaks": sorted(name for name, text in raw.items() if FAKE_KEY in text),
            "stdout": self.normalize(raw["stdout"]),
            "stderr": self.normalize(raw["stderr"]),
            "logs": [self.normalize(line) for line in self.capture.lines],
            "requests": self.transport.calls[calls_before:],
            "sleeps": sleeps,
            "sink": json.loads(self.normalize(sink_json)),
        }
        self.leaks += [f"{label}:{name}" for name in result["key_leaks"]]
        (self.out / f"{label}.json").write_text(
            json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        return code

    def dump_data_dir(self) -> None:
        target = self.out / "data_dir"
        for path in sorted(self.data.rglob("*")):
            if path.is_dir() or BOUNDARIES in path.as_posix():
                continue
            relative = path.relative_to(self.data).as_posix()
            if relative.startswith("firms/raw/") and path.suffix == ".csv":
                continue  # inputs; the manifest has their SHA-256
            destination = target / relative.replace("/", "__")
            destination.parent.mkdir(parents=True, exist_ok=True)
            text = path.read_bytes().decode("utf-8", "replace")
            if FAKE_KEY in text:
                self.leaks.append(f"data_dir:{relative}")
            destination.write_text(self.normalize(text), encoding="utf-8")
        listing = [
            path.relative_to(self.data).as_posix()
            for path in sorted(self.data.rglob("*"))
            if path.is_file() and BOUNDARIES not in path.as_posix()
        ]
        (self.out / "data_dir_files.txt").write_text("\n".join(listing) + "\n", encoding="utf-8")


def scenario(snap: Snapshot) -> None:
    t = lambda *args: datetime(*args, tzinfo=UTC)  # noqa: E731
    run = snap.run
    run("help", ["--help"], now=t(2026, 12, 7, 10))
    for command in ("backfill", "replay-poll", "poll", "reconcile", "dq-report"):
        run(f"help-{command}", [command, "--help"], now=t(2026, 12, 7, 10))
    run("bad-argument", ["backfill", "--satellite", "N99"], now=t(2026, 12, 7, 10))
    run("bad-date", ["backfill", "--from", "2023-13-01"], now=t(2026, 12, 7, 10))
    run(
        "to-before-from",
        ["backfill", "--from", "2023-02-01", "--to", "2023-01-01"],
        now=t(2026, 12, 7, 10),
    )
    run("config-error", ["backfill"], now=t(2026, 12, 7, 10), env={"POLL_INTERVAL_SECONDS": "abc"})
    run(
        "config-key-space",
        ["backfill"],
        now=t(2026, 12, 7, 10),
        env={"FIRMS_MAP_KEY": FAKE_KEY + " x"},
    )
    run(
        "config-sp-end", ["backfill"], now=t(2026, 12, 7, 10), env={"SP_END_DATE_N20": "2026-02-30"}
    )

    window = ["--from", "2023-01-01", "--to", "2023-03-10"]
    run("backfill", ["backfill", *window], now=t(2026, 12, 7, 10))
    run("backfill-again", ["backfill", *window], now=t(2026, 12, 7, 11))
    run(
        "backfill-force-n20",
        ["backfill", "--satellite", "N20", "--from", "2023-01-01", "--to", "2023-01-15", "--force"],
        now=t(2026, 12, 7, 12),
    )

    def stale_missing_data() -> None:
        snap.transport.missing_data = OSError(f"no route to {FAKE_KEY}")

    run(
        "backfill-missing-data-down",
        ["backfill", "--satellite", "N21", "--from", "2023-03-01", "--to", "2023-03-05", "--force"],
        now=t(2026, 12, 7, 13),
        before=stale_missing_data,
    )

    lock = snap.data / "state" / "backfill.lock"

    def fresh_lock() -> None:
        lock.parent.mkdir(parents=True, exist_ok=True)
        lock.write_text('{"pid": 1, "host": "other", "token": "t"}\n')

    def stale_lock() -> None:
        fresh_lock()
        old = time.time() - 31 * 60
        os.utime(lock, (old, old))

    run("backfill-locked", ["backfill", *window], now=t(2026, 12, 7, 14), before=fresh_lock)
    run("poll-while-backfill", ["poll", "--once"], now=t(2026, 8, 5, 10))
    lock.unlink()
    run(
        "backfill-stale-lock",
        ["backfill", "--from", "2023-01-01", "--to", "2023-01-05"],
        now=t(2026, 12, 7, 15),
        before=stale_lock,
    )

    run("poll-1", ["poll", "--once"], now=t(2026, 8, 5, 10))
    run("poll-2-same-content", ["poll", "--once"], now=t(2026, 8, 5, 10, 15))
    run("poll-3-next-day", ["poll", "--once"], now=t(2026, 8, 6, 9))
    run("poll-stale-lock", ["poll", "--once"], now=t(2026, 8, 6, 10), before=stale_lock)
    lock.unlink()

    @contextlib.contextmanager
    def no_database():
        raise ConnectionError(f"Cassandra down at host with {FAKE_KEY}")
        yield  # pragma: no cover

    run("poll-no-database", ["poll", "--once"], now=t(2026, 8, 6, 11), connect=no_database)
    run(
        "poll-sp-end-today",
        ["poll", "--once"],
        now=t(2026, 8, 6, 12),
        env={"SP_END_DATE_N21": "2026-08-06"},
    )
    run(
        "replay-poll",
        ["replay-poll", "--from", "2026-08-01", "--to", "2026-08-06"],
        now=t(2026, 8, 6, 13),
    )

    reconcile = ["reconcile", "--satellite", "N20", "--from", "2026-08-01", "--to", "2026-08-05"]
    run("reconcile-dry-run", reconcile, now=t(2026, 8, 10, 10))
    run("reconcile-to-today", [*reconcile[:-1], "2026-08-10"], now=t(2026, 8, 10, 10))
    run("reconcile-confirm", [*reconcile, "--confirm-delete-nrt"], now=t(2026, 8, 10, 11))

    versions = snap.data / "state" / "versions.json"
    saved = versions.read_bytes()
    versions.write_text('{"boundary_version": "BIG-other"}\n')
    run("boundary-version-changed", ["backfill", *window], now=t(2026, 12, 7, 16))
    run("poll-boundary-version-changed", ["poll", "--once"], now=t(2026, 8, 6, 14))
    versions.write_bytes(saved)

    data = str(snap.data)
    run("dq-latest-stdout", ["dq-report", "--data-dir", data, "--output", "-"], now=t(2026, 12, 7))
    run(
        "dq-last-8-stdout",
        ["dq-report", "--data-dir", data, "--last", "8", "--output", "-"],
        now=t(2026, 12, 7),
    )
    dirty = next(
        json.loads(line)["run_id"]
        for line in (snap.data / "runs" / "runs.jsonl").read_text().splitlines()
        if '"window_start": "2023-01-11"' in line
    )
    run(
        "dq-dirty-run",
        ["dq-report", "--data-dir", data, "--run-id", dirty, "--output", "-", "--max-samples", "3"],
        now=t(2026, 12, 7),
    )
    run("dq-default-file", ["dq-report", "--data-dir", data], now=t(2026, 12, 7))
    run("dq-last-3-file", ["dq-report", "--data-dir", data, "--last", "3"], now=t(2026, 12, 7))
    run("dq-unknown-run", ["dq-report", "--data-dir", data, "--run-id", "nope"], now=t(2026, 12, 7))
    run(
        "dq-run-id-and-last",
        ["dq-report", "--data-dir", data, "--run-id", dirty, "--last", "2"],
        now=t(2026, 12, 7),
    )
    snap.dump_data_dir()


def main_snapshot(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--data-dir", type=Path, required=True, help="data/ with the BIG snapshot and raw units"
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="empty or new directory for the snapshot"
    )
    args = parser.parse_args(argv)
    if args.out.exists() and any(args.out.iterdir()):
        parser.error(f"{args.out} is not empty")
    args.out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        snap = Snapshot(args.out, Path(tmp), args.data_dir)
        scenario(snap)
        leaks = snap.leaks
        logging.getLogger().handlers.clear()
    print(f"snapshot written to {args.out}; MAP_KEY outside request URLs: {leaks or 'none'}")
    return 1 if leaks else 0


if __name__ == "__main__":
    sys.exit(main_snapshot())
