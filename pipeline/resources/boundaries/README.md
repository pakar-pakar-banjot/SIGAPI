# Batas provinsi tersederhanakan untuk peta web (A-P5-009)

Berkas: `provinces-simplified.geojson` di folder ini. Pemilik: Role A (R1). Penerima: Role D (R4), untuk lapisan batas di peta D-P6-004.

> **Berkas ini TIDAK di-commit ke git.** Berdasarkan balasan resmi BIG (2026-12-14, HD-08), data batas wilayah BIG bersifat publik untuk tujuan nonkomersial/penelitian akademik dan pengolahan (*dissolve* + visualisasi) diperbolehkan **sepanjang hasil olahan tidak didistribusikan ulang sebagai data batas wilayah resmi**. Karena repo ini publik, berkas tetap dibangun lokal dari snapshot BIG di `data/` (§5) dan diabaikan oleh [`.gitignore`](.gitignore) agar tidak terdistribusi ulang sebagai berkas batas resmi. Yang di-commit hanya kode, test, dan README ini.

## 1. Isi berkas

| Hal | Nilai | Label |
|---|---|---|
| Format | GeoJSON (RFC 7946), `FeatureCollection` satu baris, UTF-8, koordinat `[lon, lat]` WGS 84, 3 desimal | `VERIFIED` (skrip cek) |
| Fitur | **38**, satu per provinsi, urut kode. Geometri `MultiPolygon`, ring luar berlawanan arah jarum jam, lubang searah jarum jam | `VERIFIED` (skrip cek) |
| Properti fitur | `province_code` (kode `KDPPUM`, sama dengan `ProvinceCode` di `openapi.yaml`), `province_name` (nama BIG `WADMPR` apa adanya) | `VERIFIED` |
| Anggota tingkat koleksi | `boundary_version` = `BIG-2026-06-g0.001-0382eeeeb559` (CE-06, sama dengan `boundary_version` di API), `attribution`, `simplification` (parameter di §3) | `VERIFIED` |
| Ukuran | **476.220 byte** mentah, **105.849 byte** gzip -9; 3.156 poligon, 3.212 ring, 29.396 posisi | `VERIFIED` (output `check_province_boundaries.py` pada build lokal, 2026-12-09) |
| SHA-256 berkas | `1b390682a523c94d6dd98437f695b61cd68c7364b66c1e7f945330bc8a0edec2`. Build dari snapshot yang sama dengan parameter bawaan harus menghasilkan nilai ini | `VERIFIED` (`sha256sum`, dua build identik) |

## 2. Sumber, lisensi, dan atribusi

- Sumber: snapshot BIG `BATAS_KABKOTA_AR` edisi Juni 2026, generalisasi 0,001°, 541 fitur kab/kota, SHA-256 `0382eeeeb559991a41dbb9ba84d593740c4cea7614703f4c2a93d10495f3e478` ([05-boundary-sources](../../../docs/01-dataset/05-boundary-sources.md) §4–5). Snapshot itu sendiri **tidak** di-commit (tetap di `DATA_DIR/boundaries/`).
- Lisensi BIG: **`VERIFIED`** (balasan email resmi BIG, 2026-12-14, HD-08): data publik, dapat dimanfaatkan di NKRI untuk nonkomersial/penelitian akademik tanpa izin khusus; *dissolve* dan visualisasi diizinkan sepanjang hasil olahan tidak didistribusikan ulang sebagai data batas wilayah resmi; wajib mencantumkan sumber (`geoservices.big.go.id`) dan keterangan pengolahan. Aman untuk hosting publik (NFR-27 terpenuhi).
- **Tetap tidak di-commit:** agar mematuhi poin 2 balasan BIG (tidak mendistribusikan ulang berkas hasil olahan sebagai data batas resmi di repo publik), `provinces-simplified.geojson` tetap dibangun lokal/di server deploy dari snapshot BIG dan hanya dipakai sebagai layer visualisasi peta.
- Teks atribusi wajib (balasan resmi BIG 2026-12-14; FR-G5), juga ada di anggota `attribution`:

  > Sumber batas wilayah: Basis Data Batas Wilayah Nasional Tahun 2026, Badan Informasi Geospasial (BIG) — diunduh melalui geoservices.big.go.id, dengan pengolahan lanjutan berupa dissolve dan penyederhanaan geometri untuk visualisasi

## 3. Cara dibuat

Skrip [`pipeline/scripts/build_province_boundaries.py`](../../scripts/build_province_boundaries.py), logika di [`sigapi_pipeline/web_boundaries.py`](../../src/sigapi_pipeline/web_boundaries.py), hanya pustaka standar.

Batas kab/kota di snapshot digeneralisasi per fitur, sehingga dua kab/kota bertetangga tidak berbagi titik sudut yang sama. Uji 2026-12-09: setelah sisi yang identik dibatalkan, masih tersisa 240.750 dari 345.123 sisi, dan pembulatan koordinat tidak mengubahnya. Akibatnya union poligon butuh pustaka geometri. Sebagai gantinya dipakai tiga langkah:

1. **Raster.** Grid **0,005°** (±550 m). Setiap sel diberi provinsi titik tengahnya dengan aturan yang sama seperti `region.BoundaryIndex.locate` (even-odd, poligon pertama menurut urutan BIG menang). Diperiksa pada grid akhir 0,005°: **31.508.460 sel, 0 berbeda** dari `locate`; juga pada grid 0,01°: 7.884.288 sel, 0 berbeda (`VERIFIED`, skrip uji sementara, 2026-12-09).
2. **Busur.** Batas antarsel berlabel beda dipotong menjadi busur di titik pertemuan ≥ 3 label. Setiap busur memisahkan tepat dua label (provinsi atau laut).
3. **Penyederhanaan per busur.** Douglas–Peucker dengan toleransi **2 sel (0,01°, ±1,1 km)**, ujung busur tetap. Dua provinsi bertetangga memakai garis yang sama: di berkas ini 4.696 segmen batas antarprovinsi muncul tepat dua kali dengan arah berlawanan, dan tidak ada segmen yang muncul dua kali searah (`VERIFIED`). Tidak ada celah atau tumpang tindih antarprovinsi.

Lubang ≤ 2 sel dibuang karena di peta hanya berupa bintik. Banyak di antaranya celah antar-kab/kota di sumber.

Parameter dipilih agar berkas muat di bawah batas hook `check-added-large-files` (500 KB), supaya bisa langsung di-commit bila BIG mengizinkan. Dengan toleransi 1,5 sel ukurannya 579.233 byte, sehingga akan ditolak.

## 4. Batasan (wajib dibaca sebelum dipakai)

- **Hanya untuk tampilan.** Provinsi sebuah deteksi selalu ditentukan ETL dari snapshot lengkap (`region.py`), bukan dari berkas ini. Garis di peta bisa bergeser hingga ±1,1 km dari batas yang dipakai ETL (setengah diagonal sel + toleransi), sehingga titik di dekat batas bisa tampak di sisi yang "salah". `ASSUMPTION`: hal ini dapat diterima untuk peta tingkat provinsi.
- Pulau yang lebih kecil dari satu sel (±0,3 km²) bisa hilang, dan pulau kecil lain bisa menjadi segitiga.
- Teluk atau tanjung selebar ±1 sel bisa menyempit menjadi garis tanpa luas. Di berkas ini ada 247 pasang segmen bolak-balik dalam provinsi yang sama (494 segmen berarah). Ini tidak memengaruhi isian (fill) poligon.
- Validitas topologi menurut OGC (ring tanpa perpotongan diri) **tidak** diperiksa (`UNKNOWN`). Leaflet tetap menggambarnya.

## 5. Membuat ulang dan memverifikasi

Dari root repo. Butuh snapshot BIG di `<DATA_DIR>/boundaries/big_kabkota_2026_06_off0.001/` (unduhan Fase 1); checksum-nya diperiksa dulu.

```bash
# 1. Membuat berkas (±12 detik). Hasilnya identik byte demi byte dengan SHA-256 di §1.
uv run --project pipeline python pipeline/scripts/build_province_boundaries.py --data-dir <DATA_DIR>

# 2. Memverifikasi berkas: 38 provinsi, winding, atribusi, ukuran.
uv run --project pipeline python pipeline/scripts/check_province_boundaries.py
```

Di CI berkas ini tidak ada, sehingga dua test berkas nyata di `pipeline/tests/test_web_boundaries.py` di-skip. Test metode dengan snapshot sintetis tetap berjalan, sama seperti test snapshot asli A-P5-004.

Bila snapshot batas diganti (ETL-09), berkas ini wajib dibuat ulang dengan versi yang sama, dan `boundary_version` di berkas harus sama dengan yang ada di data.

## 6. Serah-terima ke Role D (D-P6-004)

- Berkas tidak ada di git. Untuk pengembangan dan demo lokal, R1 mengirim berkasnya langsung ke R4 (di dalam tim), atau R4 membangunnya sendiri bila punya snapshot `data/` (§5). Di `web/` berkas ini juga tidak boleh di-commit; cara menyimpannya (mis. diabaikan git) diputuskan Role D.
- Muat sebagai aset statis GeoJSON. Tidak ada endpoint API untuk batas.
- Gabungkan dengan data API lewat `province_code`. Tampilkan teks `attribution` (FR-G5, AC-G5.1).
- Tampilkan catatan bahwa garis batas hanya perkiraan (§4) bila titik dekat batas bisa membingungkan pengguna.
