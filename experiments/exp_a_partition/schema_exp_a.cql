-- SIGAPI — Skema Eksperimen A: Strategi Partisi & Bucketing (B-P7-001, 05-experiment-plan.md §3)
-- Target: Apache Cassandra 5.0.9 (ADR-001)
-- Aturan: keyspace terisolasi sigapi_exp_partition (RF=1), idempoten (IF NOT EXISTS),
-- tanpa counter table, tanpa filter sisi server, tanpa DROP/TRUNCATE.
-- Kolom mengikuti detections_by_province_date di db/migrations/0001_schema_v1.cql agar ukuran
-- partisi fisik (MB) mencerminkan lebar baris produksi aktual.

CREATE KEYSPACE IF NOT EXISTS sigapi_exp_partition
  WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1};

-- ============================================================================
-- Varian V1 (daily): desain B-P3-001 / produksi SIGAPI
-- PRIMARY KEY ((province_code, local_date), frp, acq_datetime_utc, detection_id)
-- ============================================================================
CREATE TABLE IF NOT EXISTS sigapi_exp_partition.exp_v1_daily (
  province_code text,
  local_date date,
  frp double,
  acq_datetime_utc timestamp,
  detection_id text,
  source_id text,
  processing_level text,
  version_raw text,
  satellite text,
  instrument text,
  source_acq_date_utc date,
  local_tz text,
  latitude double,
  longitude double,
  region_status text,
  province_name text,
  boundary_version text,
  bright_ti4 double,
  bright_ti5 double,
  scan double,
  track double,
  confidence_raw text,
  confidence_class text,
  daynight text,
  type int,
  dq_flags set<text>,
  source_file text,
  ingest_run_id text,
  PRIMARY KEY ((province_code, local_date), frp, acq_datetime_utc, detection_id)
) WITH CLUSTERING ORDER BY (frp DESC, acq_datetime_utc DESC, detection_id ASC)
  AND comment = 'Eksperimen A V1: partisi harian (province_code, local_date)';

-- ============================================================================
-- Varian V2 (monthly_unbucketed): partisi bulanan tanpa bucketing
-- PRIMARY KEY ((province_code, local_month), local_date, frp, acq_datetime_utc, detection_id)
-- ============================================================================
CREATE TABLE IF NOT EXISTS sigapi_exp_partition.exp_v2_monthly (
  province_code text,
  local_month text,
  local_date date,
  frp double,
  acq_datetime_utc timestamp,
  detection_id text,
  source_id text,
  processing_level text,
  version_raw text,
  satellite text,
  instrument text,
  source_acq_date_utc date,
  local_tz text,
  latitude double,
  longitude double,
  region_status text,
  province_name text,
  boundary_version text,
  bright_ti4 double,
  bright_ti5 double,
  scan double,
  track double,
  confidence_raw text,
  confidence_class text,
  daynight text,
  type int,
  dq_flags set<text>,
  source_file text,
  ingest_run_id text,
  PRIMARY KEY ((province_code, local_month), local_date, frp, acq_datetime_utc, detection_id)
) WITH CLUSTERING ORDER BY (local_date ASC, frp DESC, acq_datetime_utc DESC, detection_id ASC)
  AND comment = 'Eksperimen A V2: partisi bulanan tanpa bucketing (province_code, local_month)';

-- ============================================================================
-- Varian V3 (monthly_bucketed): partisi bulanan dengan 8 bucket (crc32(detection_id) % 8)
-- PRIMARY KEY ((province_code, local_month, bucket), local_date, frp, acq_datetime_utc, detection_id)
-- ============================================================================
CREATE TABLE IF NOT EXISTS sigapi_exp_partition.exp_v3_bucketed (
  province_code text,
  local_month text,
  bucket int,
  local_date date,
  frp double,
  acq_datetime_utc timestamp,
  detection_id text,
  source_id text,
  processing_level text,
  version_raw text,
  satellite text,
  instrument text,
  source_acq_date_utc date,
  local_tz text,
  latitude double,
  longitude double,
  region_status text,
  province_name text,
  boundary_version text,
  bright_ti4 double,
  bright_ti5 double,
  scan double,
  track double,
  confidence_raw text,
  confidence_class text,
  daynight text,
  type int,
  dq_flags set<text>,
  source_file text,
  ingest_run_id text,
  PRIMARY KEY ((province_code, local_month, bucket), local_date, frp, acq_datetime_utc, detection_id)
) WITH CLUSTERING ORDER BY (local_date ASC, frp DESC, acq_datetime_utc DESC, detection_id ASC)
  AND comment = 'Eksperimen A V3: partisi bulanan dengan 8 bucket (province_code, local_month, bucket)';
