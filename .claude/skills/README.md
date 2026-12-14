# Alur kerja tim SIGAPI (skill Claude Code)

Panduan seragam untuk mengerjakan tugas WBS dari awal sampai Done. Setiap skill menjalankan protokol [AGENTS.md §1](../../AGENTS.md#1-protokol-sesi-wajib-berurutan-tidak-boleh-dilompati). Skill tidak menggantikan aturannya. Kalau skill dan AGENTS.md berbeda, **AGENTS.md yang berlaku**.

## Ringkasnya

```
 /next-task A          ①  "Aku ngerjain apa?"  → usul 1 tugas, tunggu konfirmasi
 /task-explain A-P4-001 ②  "Tugas ini apa?"     → penjelasan bahasa sederhana
 /implement A-P4-001    ③  kerjakan di worktree (belum centang, belum commit)
 /explain-implementation A-P4-001
                        ④  "Tadi agennya ngerjain apa?" → hasil, keputusan, titik review
 /update-tracker A-P4-001
                        ⑤  centang [x] + bukti (setelah kamu puas dengan hasilnya)
 /submit-pr             ⑥  commit, push, buka PR ke main. TIDAK merge
 /review-task 38        ⑦  teman (atau agen) me-review PR → masukan, bukan persetujuan
     ↓ seorang manusia menyatakan setuju (GitHub / WA / offline / rapat)
 /approve-and-update A-P4-001 "Zita, Abi Funn" hari ini offline [--merge]
                        ⑧  catat disetujui: di PR → tugas ✅ → merge (Merge commit)
```

| Skill | Siapa memakai | Mengubah repo? | Hasil |
|---|---|---|---|
| `/next-task [A\|B\|C\|D]` | semua | tidak | Ringkasan tugas siap/berjalan/⏳/terblokir + 1 usulan |
| `/task-explain <ID>` | semua | tidak | Penjelasan tugas: konteks sistem, masalah yang ada, yang sudah ada, yang harus dibuat, file, cara tahu selesai |
| `/implement <ID>` | implementer | ya, di worktree tugas | Pekerjaan + verifikasi + `scope` + laporan 8 bagian (tracker belum disentuh) |
| `/explain-implementation [ID]` | implementer (atau siapa pun yang ingin paham PR-nya) | tidak | Apa yang dibuat dan kenapa, cara kerjanya (walkthrough mengikuti alur eksekusi: siapa memanggil siapa, satu contoh konkret, `file:baris`), status tiap kriteria, **keputusan yang perlu diambil**, **titik yang perlu di-review**, asumsi, sisa pekerjaan, siap dicentang atau belum |
| `/update-tracker <ID> [catatan]` | implementer | ya, baris tugasnya saja | `[x]`/`[ ]` + `bukti:`; `build_plan.py` → `ISSUES: 0`. Dipakai juga untuk koreksi bukti atau membuka kembali tugas |
| `/submit-pr [ID] [--draft]` | implementer | commit + push + PR | PR ke `main` dengan bukti nyata; `pr-meta` hijau; **tanpa merge** |
| `/review-task <PR#\|ID> [--comment]` | reviewer (bukan implementer) | tidak | Verdict + temuan A–K + ringkasan bahasa sederhana |
| `/approve-and-update <ID> <siapa> [kapan] [kanal] [--merge]` | anggota tim yang menerima persetujuan | commit + push ke PR | `disetujui:` format baku; merge hanya dengan `--merge` |

## Aturan yang paling sering terlewat

1. **Jangan merge PR tugas sebelum `disetujui:` terisi di PR itu** ([AGENTS.md §5a](../../AGENTS.md#5a-branch-pr-dan-milestone-wajib) alur 3). Urutan yang benar: buka PR → review → manusia setuju → `/approve-and-update` (commit di PR yang sama) → merge. Merge dulu baru minta persetujuan membuat PR `*-approval` tambahan dan dependensi tampak terblokir lebih lama.
2. **Merge pakai "Create a merge commit"**, bukan squash/rebase. Jangan rebase atau force push branch yang sudah punya PR. Sinkronkan dengan `git merge origin/main`.
3. **Satu tugas = satu branch = satu worktree** di `.claude/worktrees/<ID>`. Nama branch `<peran>/<ID>-<slug>`, judul PR `<type>(<ID>): <ringkasan>`. Pekerjaan di luar WBS memakai `chore/p<N>-<slug>` dan `<type>(P<N>): …`.
4. **Centang `[x]` = implementer; `disetujui:` = manusia.** Agen hanya *mencatat* persetujuan yang dinyatakan manusia, lengkap dengan siapa, kapan, dan di mana.
5. **Bukti = output perintah yang benar-benar dijalankan.** Tempel apa adanya di PR, jangan diringkas dari ingatan.

## Format baku `disetujui:`

```
disetujui: <Nama> (<Rn>)[ & <Nama> (<Rn>)], <YYYY-MM-DD>, <kanal>; dicatat <Pencatat> (<Rn>)
```
Kanal: `offline`, `grup WA tim`, `rapat`, `approve PR #N di GitHub`, `sesi Claude Code`.
Contoh: `disetujui: Zita (R3) & Abi Funn (R2), 2026-12-01, offline; dicatat Lanang (R1)`.

## Memakai tanpa Claude Code

Agen lain (mis. Codex) atau manusia bisa membaca `.claude/skills/<nama>/SKILL.md` sebagai *playbook* dan menjalankan langkahnya secara manual. Isinya hanya perintah `task.py`, `build_plan.py`, `git`, dan `gh`.

## Mengubah skill

Skill adalah bagian dari aturan kerja tim. Ubah lewat PR (`chore/p<N>-…` atau tugas WBS terkait) yang disetujui seorang manusia, sama seperti `AGENTS.md`/`CLAUDE.md`.
