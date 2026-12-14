# Wireframe 01 — Dashboard (`/`)

> Low-fi, hanya tata letak dan urutan. Bukan desain visual: warna, tipografi, dan ikon belum ditetapkan. Tampilan desktop; tampilan layar kecil **belum diputuskan** (lihat [spesifikasi §10](../01-ui-spec.md#10-keputusan-terbuka-untuk-g3), O-UI-8).
> Kode `[SH-n]` / `[DB-n]` = ID elemen; maknanya dan sumber datanya ada di [spesifikasi §7](../01-ui-spec.md#7-tabel-interaksi-ke-kebutuhan-data).
> Semua angka dan nama di kotak adalah **contoh tata letak**, bukan data.

## Tampilan nasional (tidak ada provinsi dipilih)

```text
+------------------------------------------------------------------------------------------+
| [SH-1] SIGAPI                                     Dashboard | Bandingkan periode | Status |
+------------------------------------------------------------------------------------------+
| [SH-2] FILTER                                                          [Atur ulang filter]|
|  Rentang tanggal [ 2026-11-01 ] - [ 2026-11-30 ]   Provinsi [ Semua (nasional)   v ]      |
|  Confidence  [x] low  [x] nominal  [x] high  (?)    Satelit  (o) NOAA-20 ( ) NOAA-21 ( ) keduanya (?) |
|  [SH-2e] Tipe non-vegetasi: [ ] kecualikan (?)   <- Should, lihat catatan FR-10          |
+------------------------------------------------------------------------------------------+
| [SH-3] Data terbaru:  NOAA-20  <waktu lokal> (UTC <waktu>)  [ok]                          |
|                       NOAA-21  <waktu lokal> (UTC <waktu>)  [ok]                          |
|        Bukan data real-time: biasanya 2-3 jam, kadang hingga +-9 jam setelah satelit lewat|
+------------------------------------------------------------------------------------------+
| [SH-6] (notice, hanya bila perlu: nilai URL tidak valid / NOAA-21 sebelum 2023-03-01)    |
+------------------------------------------------------------------------------------------+
| [DB-1] Total deteksi hotspot | [DB-2] Provinsi dengan >=1 deteksi | [DB-3] Di luar provinsi|
|        <angka>               |        <angka> dari 38             |        <angka> (?)     |
+------------------------------+------------------------------------+------------------------+
| [DB-4] LINIMASA deteksi hotspot (nasional)       | [DB-5] PERINGKAT PROVINSI (Top-N)      |
|                                                  |  1. <provinsi>            <angka>      |
|   |        ||                                    |  2. <provinsi>            <angka>      |
|   |   ||   ||  ||     ///// = data tidak lengkap |  3. <provinsi>            <angka>      |
|   |  ||||  ||||||     (bukan 0)                  |  ...  (klik baris = pilih provinsi)    |
|   +-----------------------------                 |  Deteksi di luar provinsi tidak ikut   |
|   Granularitas: harian (otomatis)  [harian|bulanan]                                        |
+------------------------------------------------------------------------------------------+
| [DB-6] PETA                                                                              |
|  +----------------------------------------------------------------------------------+    |
|  |                                                                                  |    |
|  |     Peta dasar Indonesia (tanpa titik deteksi pada tampilan nasional)            |    |
|  |     "Pilih provinsi untuk melihat titik deteksi hotspot."                        |    |
|  |                                                                                  |    |
|  +----------------------------------------------------------------------------------+    |
+------------------------------------------------------------------------------------------+
| [DB-8] DISTRIBUSI FRP (Should)  <histogram, 5-10 kelas>                                  |
+------------------------------------------------------------------------------------------+
| [SH-4] Disclaimer ilmiah (teks final: HD-25)                                             |
| [SH-5] Atribusi: NASA FIRMS | BIG (batas wilayah) | basemap                              |
+------------------------------------------------------------------------------------------+
```

## Tampilan provinsi (provinsi dipilih; semua panel terfilter)

```text
+------------------------------------------------------------------------------------------+
| ... [SH-1], [SH-2] (Provinsi [ <provinsi> v ] [x hapus pilihan]), [SH-3], [SH-6] ...     |
+------------------------------------------------------------------------------------------+
| [DB-1] Total (provinsi ini) | [DB-2] -- (tidak ditampilkan; hanya satu provinsi)         |
+------------------------------------------------------------------------------------------+
| [DB-4] LINIMASA (provinsi ini)                   | [DB-5] PERINGKAT: baris provinsi ini   |
|                                                  |        tersorot, peringkat nasional    |
|                                                  |        tetap terlihat                  |
+------------------------------------------------------------------------------------------+
| [DB-6] PETA                                                                              |
|  [DB-6r] Rentang peta: [ 2026-11-24 ] - [ 2026-11-30 ]  (maks. 7 hari; dalam rentang filter)|
|  +----------------------------------------------------------------------------------+    |
|  |   o  o      o                    [DB-7] popup saat titik diklik:                 |    |
|  |      o   o     o                 +----------------------------------+            |    |
|  |    o    o   (o)<-----------------| Waktu akuisisi: UTC ...; lokal ...|           |    |
|  |         o      o                 | Satelit: ...   Confidence: ...    |            |    |
|  |                                  | FRP: ...  Siang/malam: ...        |            |    |
|  |                                  | Pemrosesan: SP/NRT  Versi produk  |            |    |
|  |                                  | Versi batas wilayah: ...          |            |    |
|  |                                  +----------------------------------+            |    |
|  +----------------------------------------------------------------------------------+    |
|  [DB-6n] (bila terpotong) "Menampilkan <n> dari <total> deteksi hotspot; peta dibatasi." |
+------------------------------------------------------------------------------------------+
| [DB-8] DISTRIBUSI FRP (provinsi ini)                                                     |
+------------------------------------------------------------------------------------------+
| [SH-4] ... [SH-5] ...                                                                     |
+------------------------------------------------------------------------------------------+
```

## Catatan tata letak

- Tidak ada rute atau halaman provinsi terpisah (FR-12, AC-12.3). Memilih provinsi hanya mengubah filter.
- Urutan panel dari atas: filter → kesegaran → KPI → linimasa + peringkat → peta → FRP → disclaimer + atribusi. Disclaimer dan atribusi ada di setiap halaman tanpa interaksi (AC-G2.1, AC-G5.1).
- `[SH-2e]` hanya tampil bila FR-10 masuk MVP (Should). Saat rentang memuat data NRT, kontrol ini nonaktif dengan keterangan keterbatasan (AC-10.3).
- Panel `[DB-8]` hanya ada bila FR-11 (Should) dikerjakan; urutan pemotongan cakupan: [MVP lock §3](../../../02-requirements/03-mvp-lock.md).
