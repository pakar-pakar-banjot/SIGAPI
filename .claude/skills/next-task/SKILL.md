---
name: next-task
description: "Memulai sesi kerja SIGAPI. Menjalankan orientasi protokol AGENTS.md (langkah 1–3) untuk satu peran, menjelaskan tugas yang siap, berjalan, menunggu persetujuan, dan terblokir dengan bahasa sederhana, lalu mengusulkan SATU tugas dan menunggu konfirmasi. Hanya membaca. Pakai saat anggota tim bertanya \"aku harus ngerjain apa?\" atau mengetik /next-task."
argument-hint: "<A|B|C|D>  (peran; kosong = ditanya)"
allowed-tools: Read, Bash(python -I docs/10-execution-plan/tools/task.py:*), Bash(git status:*), Bash(git branch:*), Bash(git fetch:*), Bash(git worktree list:*), Bash(gh pr list:*)
---

# /next-task: tugas apa yang sebaiknya dikerjakan sekarang?

Argumen: `$ARGUMENTS` (huruf peran `A`/`B`/`C`/`D`; boleh juga nama anggota). Hanya membaca, tanpa mengubah file.

## Langkah

`T` = `python -I docs/10-execution-plan/tools/task.py`

1. **Orientasi (AGENTS.md §1 langkah 1).** Baca `docs/STATUS.md`. Jalankan `git fetch -q origin`, `git status --short`, `git branch --show-current`, `git worktree list`.
   - Ada perubahan asing di working tree → sebutkan (jangan diubah). Perubahan yang hanya line ending (cek `git diff --ignore-cr-at-eol --stat` kosong) cukup disebut sebagai catatan.
   - Worktree di luar `.claude/worktrees/` → laporkan (AGENTS.md §3 aturan 7).
2. **Peran.** Ambil dari argumen. Nama dipetakan lewat baris "Tim" di `docs/STATUS.md` §1. Bila kosong, tanya dengan pilihan A/B/C/D beserta nama pemegangnya.
3. **Brief.** Jalankan `T brief --role <peran>`. Untuk tugas ⏳ dan 🔧 milik peran ini, cek PR-nya: `gh pr list --state open --search "<ID> in:title" --json number,title,url,isDraft`.
4. **Jelaskan dengan bahasa sederhana** (jangan menempel output mentah):
   - Posisi tim: fase aktif dan gerbang berikutnya menunggu apa.
   - **Menunggu persetujuan (⏳)**: tugasmu yang tinggal butuh persetujuan manusia. Ingatkan: minta teman menyetujui, lalu catat dengan `/approve-and-update <ID> …`. Prioritaskan ini karena biasanya membuka blokir tugas orang lain.
   - **Berjalan (🔧)**: lanjutkan yang ini dulu sebelum mengambil tugas baru.
   - **Siap (▶)**: 1 baris per tugas: judul dengan kata-kata biasa + target tanggal.
   - **Terblokir terdekat (⛔)**: menunggu tugas apa, milik siapa.
5. **Usulkan SATU tugas** (AGENTS.md §1 langkah 3) dengan alasan singkat. Urutan prioritas: lanjutkan 🔧 milikmu → selesaikan ⏳ (kejar persetujuan) → ▶ di rantai kritis / tanggal target paling awal / yang paling banyak membuka blokir orang lain. Bila `brief` sudah menandai `USULAN`, pakai itu.
6. **STOP dan tunggu konfirmasi.** DILARANG mulai mengerjakan. Tutup dengan:
   - `/task-explain <ID>` untuk memahami tugasnya dulu, atau
   - `/implement <ID>` bila sudah paham dan siap mulai.
