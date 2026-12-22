"""SIGAPI ETL pipeline (Role A, R1).

Stages follow docs/03-specs/data/03-etl-spec.md §3. S1-S3 live in the source adapter (sources/), S4-S8 do not
know where a file came from (OQ-28). Implementation is A-P5; this package is the A-P4-001 skeleton.
"""

# Stage -> module that implements it (03-etl-spec §3).
STAGES = {
    "S1": "sigapi_pipeline.sources.firms",  # plan requests
    "S2": "sigapi_pipeline.sources.firms",  # fetch into raw zone (raw_zone.py writes files + manifest)
    "S3": "sigapi_pipeline.sources.firms",  # validate file (header, version, satellite)
    "S4": "sigapi_pipeline.domain.transform",  # row -> canonical event or rejection
    "S5": "sigapi_pipeline.domain.dedup",  # one event per detection_id
    "S6": "sigapi_pipeline.domain.region",  # INSIDE / OUTSIDE
    "S7": "sigapi_pipeline.domain.coverage",  # R2 writer calls
    "S8": "sigapi_pipeline.storage.runlog",  # run log + checkpoint
}
