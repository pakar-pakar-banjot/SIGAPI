/**
 * Teks tetap UI (spek §6 dan §8). Teks final `DISCLAIMER`, `ATTRIBUTION_FIRMS`, dan
 * `ATTRIBUTION_BIG` disetujui tim 4/4 pada 2026-12-14 (HD-25, HD-08) dan hanya diubah lewat CR.
 */
export const DISCLAIMER =
  'Data ini adalah deteksi hotspot (anomali panas) dari satelit VIIRS (NASA FIRMS), bukan konfirmasi kebakaran. Satu deteksi dapat berasal dari sumber panas lain, dan kejadian dapat tidak terdeteksi, misalnya tertutup awan atau di luar lintasan satelit. Jumlah deteksi bergantung pada jumlah lintasan satelit dan tidak boleh dibandingkan antar sensor.';

/** NFR-12, AC-20.3: tidak ada klaim real-time. */
export const LATENCY_NOTE =
  'Bukan data real-time: biasanya 2–3 jam, kadang hingga ±9 jam setelah satelit melintas.';

export const ATTRIBUTION_FIRMS =
  'Data deteksi hotspot: NASA FIRMS (Fire Information for Resource Management System), produk VIIRS NOAA-20 dan NOAA-21.';
export const FIRMS_URL = 'https://www.earthdata.nasa.gov/data/tools/firms';
export const ATTRIBUTION_BASEMAP = 'Peta dasar: © OpenStreetMap contributors.';
/** Teks BIG sesuai balasan resmi BIG 2026-12-14 (HD-08, FR-G5). */
export const ATTRIBUTION_BIG =
  'Sumber batas wilayah: Basis Data Batas Wilayah Nasional Tahun 2026, Badan Informasi Geospasial (BIG) — diunduh melalui geoservices.big.go.id, dengan pengolahan lanjutan berupa dissolve dan penyederhanaan geometri untuk visualisasi';
