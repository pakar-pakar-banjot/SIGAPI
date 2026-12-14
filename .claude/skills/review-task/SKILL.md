---
name: review-task
description: "Review independen satu PR tugas SIGAPI memakai checklist A–K dari prompt Codex reviewer. Isinya kepemilikan file, kriteria penerimaan dan bukti, kontrak, aturan Cassandra, data, keamanan, test, integritas ilmiah, progres tracker, dan format git. Hasilnya verdict dan ringkasan yang mudah dipahami. Hanya membaca. Tidak approve, tidak merge, tidak mengisi disetujui:."
argument-hint: "<PR# | branch | TASK-ID> [--comment]"
---

# /review-task: review PR tugas (hanya membaca)

Argumen: `$ARGUMENTS` = nomor PR, nama branch, atau task ID; tambah `--comment` bila hasil review juga ingin diposting sebagai komentar PR.

Nama skill ini `review-task`, bukan `review`, karena `/review` sudah dipakai perintah bawaan Claude Code.

Sumber checklist (satu sumber kebenaran): `docs/10-execution-plan/11-role-prompts/codex-independent-reviewer.md`, bagian **LANGKAH**, **PERIKSA (A–K)**, dan **FORMAT LAPORAN**. Baca file itu dulu dan ikuti. Langkah di bawah menyesuaikannya untuk Claude Code.

## Batasan
- Tidak mengubah file di branch PR, tidak commit/push ke branch itu.
- Tidak `gh pr review --approve`, tidak merge, tidak mengisi `disetujui:`. Review agen hanya masukan. Persetujuan = keputusan manusia (DoD 5).
- Tidak memanggil API FIRMS, tidak membaca/mencetak `.env`, tidak menjalankan operasi destruktif (mis. `docker compose down -v`).

## Langkah

`T` = `python -I docs/10-execution-plan/tools/task.py`. `ROOT` = `dirname "$(git rev-parse --path-format=absolute --git-common-dir)"`.

1. **Temukan PR.** Nomor → `gh pr view <N> --json number,title,headRefName,baseRefName,state,url,isDraft,mergedAt,author`. Task ID → `gh pr list --state open --search "<ID> in:title" --json number,title,headRefName,url`. Lebih dari satu kandidat → tanya.
2. **Worktree review sementara (detached, hanya baca):**
   ```bash
   git fetch origin pull/<N>/head
   git -C "$ROOT" worktree add --detach .claude/worktrees/review-<N> FETCH_HEAD
   ```
   Masuk ke sana (`EnterWorktree path`, atau `cd`). Semua perintah di langkah 3–5 dijalankan dari situ.
3. **Kartu & lingkup.**
   - `T check <ID>`. Di konteks review, exit 2 "MENUNGGU PERSETUJUAN" atau exit 1 "SUDAH ADA BRANCH" adalah **normal** (branch PR itu sendiri). Pakai kartunya: kriteria penerimaan, File tugas, Verifikasi, Bukti wajib.
   - `T scope <ID> --base origin/main`: setiap ERROR = temuan **BLOCKER** (poin A).
   - `python -I docs/10-execution-plan/tools/build_plan.py`: harus `ISSUES: 0`. Catat bila tidak (generator bisa mengubah file; jangan di-commit, worktree ini dibuang).
4. **Baca diff.** `git diff origin/main...HEAD --stat`, lalu seluruh diff. File besar: baca per bagian. Baca kontrak terkait di `06-interface-contracts.md` (bagian peran) bila ada perubahan bentuk data/API.
5. **Verifikasi.** Jalankan perintah **Verifikasi** kartu (lint/test) bila aman dan alatnya tersedia. Bandingkan dengan output yang ditempel di deskripsi PR (`gh pr view <N> --json body`). Juga `gh pr checks <N>`. Bukti di PR yang tidak bisa direproduksi = temuan.
6. **Periksa A–K** dari prompt reviewer, termasuk:
   - **J (progres):** baris `<ID>` dicentang dengan `bukti:`, `disetujui:` masih kosong (kecuali persetujuan manusia yang tercatat lengkap: siapa, kapan, di mana), tidak ada baris tugas lain yang berubah.
   - **K (git):** base `main`, branch `<peran>/<ID>-<slug>`, judul `<type>(<ID>): <ringkasan>`, `pr-meta` hijau.
   - PR sudah di-merge sebelum `disetujui:` terisi → catat sebagai temuan proses (MAJOR) agar tim memperbaikinya lewat `/approve-and-update`.
7. **Bersihkan.** Keluar dari worktree, lalu `git -C "$ROOT" worktree remove --force .claude/worktrees/review-<N>`. Worktree ini detached dan hanya berisi checkout PR serta file hasil generator lokal.

## Format laporan
```
## Review PR #<N> — <ID> <judul>
Verdict: APPROVE / REQUEST CHANGES / BLOCKED (input kurang)

### Intinya (bahasa sederhana, 2–4 kalimat)
Apa yang diubah PR ini, apakah sudah memenuhi tugasnya, dan apa yang perlu diperbaiki.

### Temuan (paling parah dulu)
- [BLOCKER|MAJOR|MINOR|NIT] file:baris — masalah; skenario gagal konkret; saran perbaikan

### Kriteria penerimaan
| Kriteria | Bukti di PR | Diverifikasi ulang? | Status |

### Perintah yang dijalankan
Perintah + hasil persis (lulus/gagal). Yang tidak bisa dijalankan: sebutkan alasannya.

### Tidak diperiksa
…

### Langkah berikutnya
- REQUEST CHANGES → implementer memperbaiki di branch yang sama, lalu `/submit-pr`.
- APPROVE → seorang manusia yang setuju mencatatnya: `/approve-and-update <ID> <siapa> <kapan> <di mana>`, lalu PR di-merge (Merge commit).
```

Bila argumen memuat `--comment` **dan** manusia memintanya, posting laporan sebagai komentar: `gh pr review <N> --comment --body-file <file>`. Tanpa itu, tampilkan di terminal saja.
