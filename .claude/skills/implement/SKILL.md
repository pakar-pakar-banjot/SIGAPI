---
name: implement
description: "Mengerjakan satu tugas WBS SIGAPI mengikuti protokol AGENTS.md §1 langkah 1–9. Isinya cek kesiapan, worktree dan branch standar, kerja hanya di File tugas, verifikasi, cek lingkup, dan laporan. Belum mencentang tracker dan tidak commit, push, atau merge. Lanjutkan dengan /explain-implementation, /update-tracker, lalu /submit-pr."
argument-hint: "<TASK-ID>  (mis. A-P4-001)"
disable-model-invocation: true
---

# /implement: kerjakan satu tugas sesuai protokol

Argumen: `$ARGUMENTS` = task ID. Mengetik `/implement <ID>` dihitung sebagai **konfirmasi manusia atas task ID** (AGENTS.md §1 langkah 3). Bila argumen kosong, jalankan alur `/next-task` dan berhenti.

`T` = `python -I docs/10-execution-plan/tools/task.py`. `ROOT` = root checkout utama:
`ROOT="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")"`.

## 1. Orientasi
- Baca `docs/STATUS.md`. Jalankan `git fetch -q origin`, `git status --short`, `git branch --show-current`, `git worktree list`.
- Peran = huruf pertama ID (`A`/`B`/`C`/`D`; `X` = koordinator R2). Cocokkan dengan baris "Tim" di STATUS.md. Bila manusia di sesi ini jelas bukan pemegang peran itu (lihat `git config user.name` atau tanya), minta konfirmasi bahwa pemilik tugas setuju. Satu tugas = satu implementer (AGENTS.md §3 aturan 4).

## 2. Cek kesiapan: `T check <ID>`
| Exit | Arti | Tindakan |
|---|---|---|
| 0 | SIAP | Lanjut ke langkah 3 |
| 1, VERDIKT "TERBLOKIR" | Dependensi Hard/Interface/Human approval belum ✅ | **STOP.** Jelaskan blokirnya (tugas apa, milik siapa). Boleh lanjut hanya bila manusia mengizinkan eksplisit. Kutip izinnya (siapa, kapan) dan simpan untuk deskripsi PR |
| 1, VERDIKT "SUDAH ADA BRANCH" | Ada branch untuk tugas ini | Tanya: "Apakah branch `<nama>` milikmu dan ingin dilanjutkan?" Ya → langkah 3b. Tidak/ragu → **STOP** |
| 2 | Selesai / menunggu persetujuan / manusia saja | **STOP.** Jelaskan. Menunggu persetujuan → sarankan `/approve-and-update`. Perbaikan atas permintaan manusia → lanjut seperti 3b di branch PR yang masih terbuka |
| 3 | Rencana tidak sinkron | Jalankan `python -I docs/10-execution-plan/tools/build_plan.py`, lalu ulangi `check` |

## 3. Isolasi (worktree WAJIB di `$ROOT/.claude/worktrees/`)
**3a. Tugas baru.** Usulkan `<slug>`: bahasa Inggris, kebab-case, 2–5 kata dari judul (mis. `pipeline-skeleton`). Lalu:
```bash
git -C "$ROOT" worktree add .claude/worktrees/<ID> -b <peran-kecil>/<ID>-<slug> origin/main
```
(`<peran-kecil>` = `a`/`b`/`c`/`d`/`x`. Perintah dasarnya juga dicetak oleh `check`.)

**3b. Melanjutkan branch yang ada.** Cari di `git worktree list`.
- Sudah ada worktree di `$ROOT/.claude/worktrees/…` → pakai itu. Bila ada perubahan yang belum di-commit dan bukan dari sesi ini → STOP, tanya.
- Worktree di luar `.claude/worktrees/` → jangan dipakai. Laporkan, dan buat worktree baru dari branch yang sama hanya bila manusia setuju dan worktree lama tidak memegang branch itu.
- Belum ada worktree → `git -C "$ROOT" worktree add .claude/worktrees/<ID> <branch>` (branch remote otomatis dilacak).
- Branch punya PR terbuka dan `main` sudah bergerak → `git merge origin/main` (DILARANG rebase/force push, AGENTS.md §5a alur 4).

**Masuk worktree.** Claude Code: `EnterWorktree` dengan `path` = path absolut worktree. Agen lain: `cd` ke sana. Ulangi `T check <ID>` dari dalam worktree. Hasil yang diharapkan: exit 0, atau "MENUNGGU PERSETUJUAN" bila sedang memperbaiki PR.

## 4. Pahami tugas (anggaran baca AGENTS.md §2)
- Baca prompt perannya **sekali**: `docs/10-execution-plan/11-role-prompts/role-<a|b|c|d>-*.md`.
- Baca file di kolom **Input** dan **Spesifikasi** kartu, serta bagian kontrak peran terkait di `06-interface-contracts.md`. Cari ID (OQ/HD/R/A/CR/FR/Q) dengan Grep, jangan membaca register utuh.
- Tunjukkan **rencana singkat** ke manusia: langkah, file yang akan dibuat/diubah (harus di "File tugas"), cara verifikasi. Bila tugas butuh keputusan di daftar STATUS §2 butir 4 (lingkup, skema, partisi, kebijakan data, arsitektur, keamanan, …), susun opsi → rekomendasi → bukti, lalu **STOP dan tunggu keputusan**.

## 5. Kerjakan
- Ubah hanya **File tugas** di kartu. File lain di area peran hanya bila perlu, dengan alasan yang dicatat untuk PR. File di luar area → **DILARANG**. Tulis usulan CR atau minta pemiliknya.
- Kriteria penerimaan **tidak boleh dilonggarkan**.
- Data/angka hanya dari perintah yang benar-benar dijalankan, dengan label `VERIFIED`/`ASSUMPTION`/`UNKNOWN`/… Jangan mengarang hasil test.
- DILARANG: membaca/mencetak `.env`, memuat `data/` ke konteks, memanggil API FIRMS tanpa izin eksplisit, operasi destruktif tanpa izin.
- Dokumen dalam bahasa Indonesia; identifier kode dalam bahasa Inggris.

## 6. Verifikasi
- Jalankan perintah di baris **Verifikasi** kartu (dan `pre-commit run --all-files` bila repo sudah punya konfigurasinya dan alatnya terpasang). Simpan **output persis** untuk PR.
- Gagal → perbaiki dan ulangi. Jangan melapor lulus bila tidak lulus.

## 7. Cek lingkup: `T scope <ID>` → harus exit 0
Exit ≠ 0 → perbaiki file yang keluar area. Bila tidak bisa diperbaiki di area sendiri → STOP dan laporkan.

## 8. Jangan sentuh tracker dulu
Baris tracker **belum** diubah di skill ini. Manusia perlu memahami dan memeriksa hasilnya dulu lewat `/explain-implementation <ID>`. Setelah itu baru `/update-tracker <ID>` (protokol langkah 8). Pengecualian: manusia meminta eksplisit untuk langsung mencentang. Dalam hal itu ikuti `.claude/skills/update-tracker/SKILL.md`.

## 9. Lapor dan STOP
Format laporan dari prompt peran (8 bagian):
1. Task ID & ringkasan · 2. File yang diubah · 3. Kriteria penerimaan → bukti (output perintah) · 4. Test + hasil persis · 5. Dampak kontrak (CR bila ya) · 6. Asumsi berlabel · 7. Blocker/pertanyaan terbuka · 8. Serah-terima yang siap.

Tambahkan bagian **"Penjelasan singkat"** (3–5 kalimat tanpa jargon: apa yang dibuat dan kenapa) untuk teman satu tim.

Jangan menyatakan "Done". Tugas Done hanya saat manusia mengisi `disetujui:`. **Jangan commit/push/PR/merge** kecuali diminta. Tutup dengan langkah berikutnya, berurutan:
1. `/explain-implementation <ID>`: penjelasan hasil kerja, keputusan yang perlu diambil, dan hal yang perlu di-review.
2. `/update-tracker <ID>`: centang + `bukti:` setelah manusia puas dengan hasilnya.
3. `/submit-pr`: commit, push, dan buka PR ke `main`.
4. Setelah ada persetujuan manusia: `/approve-and-update <ID> <siapa> <kapan> <di mana>`.
