# Wireframe 02 — Perbandingan periode (`/bandingkan`) · Should (FR-07)

> Low-fi. Halaman ini ikut dipotong bila FR-07 didescoping ([MVP lock §3](../../../02-requirements/03-mvp-lock.md)): urutan 2, bersama FR-11.
> Contoh di kotak adalah tata letak, bukan data.

```text
+------------------------------------------------------------------------------------------+
| [SH-1] SIGAPI                                     Dashboard | Bandingkan periode | Status |
+------------------------------------------------------------------------------------------+
| [CP-1] PILIH PERIODE                                                                     |
|  Periode A [ 2026-10-01 ] - [ 2026-10-31 ]    Periode B [ 2026-11-01 ] - [ 2026-11-30 ]  |
|  Provinsi [ Semua (nasional) v ]   Satelit (o) NOAA-20 ( ) NOAA-21   <- satu satelit saja|
|  Confidence [x] low [x] nominal [x] high (?)                                             |
|  Opsi "NOAA-20 vs NOAA-21" tidak tersedia (perbandingan lintas sensor dilarang).         |
+------------------------------------------------------------------------------------------+
| [SH-3] Data terbaru (per satelit)                                                        |
+------------------------------------------------------------------------------------------+
| [CP-4] (peringatan bila ada tanggal tidak lengkap: "Periode B memuat <n> hari data tidak |
|         lengkap; angka bukan 0.")                                                        |
+---------------------------------------------+--------------------------------------------+
| [CP-2a] PERIODE A                           | [CP-2b] PERIODE B                          |
|  Total deteksi hotspot   <angka>            |  Total deteksi hotspot   <angka>           |
|  Provinsi aktif          <angka>            |  Provinsi aktif          <angka>           |
|  Linimasa (skala sama)   <grafik>           |  Linimasa (skala sama)   <grafik>          |
|  Satelit/produk: <...>  Versi batas: <...>  |  Satelit/produk: <...>  Versi batas: <...> |
+---------------------------------------------+--------------------------------------------+
| [CP-3] CATATAN METODOLOGI                                                                |
|  Hanya satelit dan versi batas wilayah yang sama. Jumlah deteksi bergantung pada jumlah  |
|  lintasan dan bukan ukuran kejadian. (usulan teks: spesifikasi §8; final: D-P6-005)      |
+------------------------------------------------------------------------------------------+
| [SH-4] Disclaimer ilmiah        [SH-5] Atribusi                                           |
+------------------------------------------------------------------------------------------+
```

## Catatan

- `[CP-2a]` dan `[CP-2b]` memanggil data yang sama dengan dashboard (Q-02, Q-03) satu kali per periode. Tidak ada endpoint khusus di usulan kontrak ([spesifikasi §7](../01-ui-spec.md#7-tabel-interaksi-ke-kebutuhan-data), G-9).
- Filter satelit di halaman ini **tunggal** (tanpa "keduanya"), supaya kedua periode memakai satelit yang sama (AC-07.1).
- Periode yang memuat produk berbeda (SP vs NRT) diberi keterangan di `[CP-2a/b]`; aturan pencampuran mengikuti FR-22.
