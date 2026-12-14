# Wireframe 03 — Status pipeline (`/status`) · FR-13, FR-14, FR-20

> Low-fi. Halaman sederhana untuk operator (persona OP). Contoh di kotak adalah tata letak, bukan data.

```text
+------------------------------------------------------------------------------------------+
| [SH-1] SIGAPI                                     Dashboard | Bandingkan periode | Status |
+------------------------------------------------------------------------------------------+
| [ST-1] KESEGARAN DATA PER SUMBER                                                         |
|  NOAA-20 (SP)   data terbaru: <waktu lokal> (UTC <waktu>)  umur: <n> jam  [OK|PERINGATAN|BASI|TIDAK DIKETAHUI]|
|  NOAA-20 (NRT)  ...                                                                      |
|  NOAA-21 (SP)   ...                                                                      |
|  NOAA-21 (NRT)  ...                                                                      |
|  Aturan status: lihat spesifikasi §6 (ambang dari NFR-13).                               |
|  Bukan data real-time: biasanya 2-3 jam, kadang hingga +-9 jam.        <- [ST-5]        |
+------------------------------------------------------------------------------------------+
| [ST-2] Poll terakhir yang berhasil: <waktu>     Kegagalan berturut-turut: <n>            |
|        Kondisi: [normal | terganggu]  (terganggu = 3 kegagalan berturut-turut)            |
+------------------------------------------------------------------------------------------+
| [ST-3] RUN TERBARU                         Filter: Mode [semua v]  Status [semua v]      |
|  Mulai | Selesai | Mode | Sumber | Rentang | Status | Dibaca | Dimuat | Ditolak | Duplikat | Di luar provinsi |
|  ------+---------+------+--------+---------+--------+--------+--------+---------+----------+-----------------|
|  <...> | <...>   | <..> | <...>  | <...>   | <...>  | <n>    | <n>    | <n>     | <n>      | <n>             |
|  [ST-4] klik baris: rincian "Ditolak" per kode alasan DQ-xx + galat (sudah diredaksi)    |
|  Keadaan kosong: "Belum ada run ingest."                                                 |
|  Bila ada run lebih lama di luar batas: "Menampilkan <n> run terbaru."                   |
+------------------------------------------------------------------------------------------+
| [SH-4] Disclaimer ilmiah        [SH-5] Atribusi                                           |
+------------------------------------------------------------------------------------------+
```

## Catatan

- Run berstatus `FAILED` ditandai jelas dan tetap tampil di daftar (AC-14.1); filter status memungkinkan melihat hanya yang gagal.
- Halaman ini tidak punya filter global; waktu ditampilkan dalam UTC dan lokal.
- Jumlah run per tampilan mengikuti `limit` API (default 20, maksimum 100). Paginasi di luar itu **tidak ada** di kontrak; bila tidak cukup, keputusan terbuka O-UI-9.
