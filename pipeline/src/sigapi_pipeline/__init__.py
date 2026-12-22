"""SIGAPI ETL pipeline (Role A, R1).

Stages follow docs/03-specs/data/03-etl-spec.md §3. S1 decides the requests (domain/planning.py), S2-S3 live in
the source adapter (sources/), and S4-S8 do not know where a file came from (OQ-28).

Layers, imported in one direction only: ``cli`` -> ``flows`` (one module per command) -> ``domain`` (rules, no
I/O) and ``sources``/``storage`` (I/O). ``models``, ``config``, ``redact`` and ``canonical_event`` (the contract
copy) are used by all of them.
"""

# Stage -> module that implements it (03-etl-spec §3).
STAGES = {
    "S1": "sigapi_pipeline.domain.planning",  # plan requests
    "S2": "sigapi_pipeline.sources.firms",  # fetch into raw zone (storage/raw_zone.py writes files + manifest)
    "S3": "sigapi_pipeline.sources.firms",  # validate file (rules in domain/validate/file.py)
    "S4": "sigapi_pipeline.domain.transform",  # row -> canonical event or rejection
    "S5": "sigapi_pipeline.domain.dedup",  # one event per detection_id
    "S6": "sigapi_pipeline.domain.region",  # INSIDE / OUTSIDE
    "S7": "sigapi_pipeline.flows.process_file",  # R2 writer calls (coverage records: domain/coverage.py)
    "S8": "sigapi_pipeline.storage.runlog",  # run log (checkpoint: storage/state.py)
}
