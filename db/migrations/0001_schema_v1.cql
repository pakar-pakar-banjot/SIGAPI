-- NusaFire — Spesifikasi Skema Cassandra v1 (B-P3-002)
-- Target: Apache Cassandra 5.0.9 (ADR-001)
-- Aturan: tanpa counter table, tanpa filter sisi server, idempoten (IF NOT EXISTS).
-- Penggunaan: jalankan terhadap keyspace target (yang sudah dibuat oleh init-dev-keyspace.cql
-- atau konfigurasi klaster 3 node), misalnya:
--   cqlsh -k nusafire_dev -f docs/03-specs/database/schema-v1.cql

-- ============================================================================
-- Q-01 & FR-14/NFR-13: Metadata sistem, 38 provinsi BIG, dan status per source
-- ============================================================================
CREATE TABLE IF NOT EXISTS metadata_registry (
  registry_scope text,
  entry_type text,
  entry_key text,
  province_name text,
  local_tz text,
  boundary_version text,
  min_date date,
  max_date date,
  available_from date,
  sp_end_date date,
  data_updated_at timestamp,
  last_poll_at_utc timestamp,
  last_success_at_utc timestamp,
  consecutive_failures int,
  state text,
  latest_acq_datetime_utc timestamp,
  latest_acq_n20_utc timestamp,
  latest_acq_n21_utc timestamp,
  payload_json text,
  updated_at_utc timestamp,
  PRIMARY KEY ((registry_scope), entry_type, entry_key)
) WITH CLUSTERING ORDER BY (entry_type ASC, entry_key ASC)
  AND comment = 'Q-01 & status source: 38 provinsi (PROVINCE), 4 source (SOURCE), 1 sistem (SYSTEM) dalam 1 partisi GLOBAL';

-- ============================================================================
-- Q-02 & Q-04: Agregat harian per provinsi (KPI & Ranking Top-N)
-- Menjawab RC-03: satellite & confidence_raw di clustering key.
-- FR-10 (Should): veg_detection_count menyimpan jumlah type=0 (SP-only).
-- ============================================================================
CREATE TABLE IF NOT EXISTS daily_province_aggregates (
  local_month text,
  local_date date,
  province_code text,
  satellite text,
  confidence_raw text,
  detection_count int,
  veg_detection_count int,
  processing_levels set<text>,
  rebuilt_at_utc timestamp,
  PRIMARY KEY ((local_month), local_date, province_code, satellite, confidence_raw)
) WITH CLUSTERING ORDER BY (local_date ASC, province_code ASC, satellite ASC, confidence_raw ASC)
  AND comment = 'Q-02 & Q-04: agregat absolut harian per provinsi, satelit, dan confidence';

-- ============================================================================
-- Q-02 (FR-02): Jumlah deteksi OUTSIDE terpisah (tidak masuk ranking/detail)
-- ============================================================================
CREATE TABLE IF NOT EXISTS daily_outside_counts (
  acq_year int,
  source_acq_date_utc date,
  satellite text,
  confidence_raw text,
  outside_count int,
  veg_outside_count int,
  updated_at_utc timestamp,
  PRIMARY KEY ((acq_year), source_acq_date_utc, satellite, confidence_raw)
) WITH CLUSTERING ORDER BY (source_acq_date_utc ASC, satellite ASC, confidence_raw ASC)
  AND comment = 'Q-02 (FR-02): jumlah deteksi OUTSIDE per tanggal UTC (di-rebuild dari raw zone)';

-- ============================================================================
-- Q-03: Timeline harian & bulanan (nasional atau per provinsi)
-- ============================================================================
CREATE TABLE IF NOT EXISTS timeline_aggregates (
  scope_key text,
  granularity text,
  period_start date,
  satellite text,
  confidence_raw text,
  detection_count int,
  veg_detection_count int,
  processing_levels set<text>,
  rebuilt_at_utc timestamp,
  PRIMARY KEY ((scope_key, granularity), period_start, satellite, confidence_raw)
) WITH CLUSTERING ORDER BY (period_start ASC, satellite ASC, confidence_raw ASC)
  AND comment = 'Q-03: timeline DAILY/MONTHLY untuk NATIONAL atau province_code';

-- ============================================================================
-- Q-05: Titik deteksi untuk peta interaktif (bounded per provinsi + rentang <= 7 hari)
-- Urutan clustering sesuai pemotongan deterministik KEP-05 / SEM-12.
-- ============================================================================
CREATE TABLE IF NOT EXISTS detections_by_province_date (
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
  AND comment = 'Q-05: detail deteksi INSIDE per (province_code, local_date) terurut KEP-05';

-- ============================================================================
-- Q-06: Histogram distribusi FRP (Should, 8 bin tetap)
-- ============================================================================
CREATE TABLE IF NOT EXISTS daily_frp_histogram (
  local_month text,
  local_date date,
  province_code text,
  satellite text,
  confidence_raw text,
  frp_bin text,
  detection_count int,
  veg_detection_count int,
  rebuilt_at_utc timestamp,
  PRIMARY KEY ((local_month), local_date, province_code, satellite, confidence_raw, frp_bin)
) WITH CLUSTERING ORDER BY (local_date ASC, province_code ASC, satellite ASC, confidence_raw ASC, frp_bin ASC)
  AND comment = 'Q-06: histogram FRP 8 bin tetap';

-- ============================================================================
-- Q-07 & upsert_coverage (A-P3-002): Status kelengkapan per (satellite, acq_date_utc)
-- ============================================================================
CREATE TABLE IF NOT EXISTS incomplete_days (
  acq_year int,
  acq_date_utc date,
  satellite text,
  status text,
  reason_code text,
  source_note text,
  recorded_at_utc timestamp,
  PRIMARY KEY ((acq_year), acq_date_utc, satellite)
) WITH CLUSTERING ORDER BY (acq_date_utc ASC, satellite ASC)
  AND comment = 'Q-07 & upsert_coverage: status COMPLETE/INCOMPLETE_DAY/OPEN per (acq_year, acq_date_utc, satellite)';

-- ============================================================================
-- Q-08: Status pipeline & daftar run ingest terbaru (selaras A-P3-002 §8)
-- ============================================================================
CREATE TABLE IF NOT EXISTS ingest_runs (
  run_month text,
  started_at_utc timestamp,
  run_id text,
  finished_at_utc timestamp,
  mode text,
  source_id text,
  processing_level text,
  satellite text,
  window_start date,
  window_days int,
  status text,
  failed_stage text,
  error_code text,
  error_detail text,
  warnings list<text>,
  fetched_from text,
  tx_cost int,
  source_file text,
  source_file_sha256 text,
  rows_read int,
  events_loaded int,
  outside_count int,
  rejected_count int,
  rejected_by_reason map<text, int>,
  duplicate_rows int,
  duplicate_conflicts int,
  latest_acq_datetime_utc timestamp,
  boundary_version text,
  pipeline_version text,
  PRIMARY KEY ((run_month), started_at_utc, run_id)
) WITH CLUSTERING ORDER BY (started_at_utc DESC, run_id ASC)
  AND comment = 'Q-08: log run ingest (A-P3-002 S8); run_month (YYYY-MM UTC) & started_at_utc diambil dari record run agar upsert S8 idempoten';

-- ============================================================================
-- Internal ETL: Indeks penggantian NRT -> SP & deteksi perubahan FRP per detection_id
-- ============================================================================
CREATE TABLE IF NOT EXISTS detections_by_source_date (
  satellite text,
  source_acq_date_utc date,
  detection_id text,
  processing_level text,
  province_code text,
  local_date date,
  frp double,
  acq_datetime_utc timestamp,
  PRIMARY KEY ((satellite, source_acq_date_utc), detection_id)
) WITH CLUSTERING ORDER BY (detection_id ASC)
  AND comment = 'Internal ETL (HD-10 / SEM-06): menyimpan primary key lengkap untuk row delete saat NRT->SP atau perubahan FRP';

-- ============================================================================
-- Internal ETL (CE-04): Metadata file sumber (menghindari duplikasi SHA-256 64 B per baris)
-- ============================================================================
CREATE TABLE IF NOT EXISTS ingest_source_files (
  source_file text,
  source_file_sha256 text,
  fetched_at_utc timestamp,
  source_id text,
  ingest_run_id text,
  row_count int,
  PRIMARY KEY ((source_file))
) WITH comment = 'Internal ETL (CE-04): metadata provenance per file sumber';
