---
name: task-explain
description: "Menjelaskan satu tugas WBS SIGAPI dengan bahasa sederhana. Isinya tujuan, konteks sistem dan masalah yang sudah ada, apa yang sudah tersedia, apa yang harus dikerjakan, file yang dibuat atau diubah, cara tahu tugas selesai, dan kesiapan mulai. Hanya membaca. Pakai saat anggota tim bertanya \"tugas X itu apa?\" atau mengetik /task-explain <ID>."
argument-hint: "<TASK-ID>  (mis. A-P4-001)"
allowed-tools: Read, Grep, Glob, Bash(python -I docs/10-execution-plan/tools/task.py:*), Bash(git status:*), Bash(git branch:*), Bash(git fetch:*), Bash(git ls-tree:*), Bash(git log:*), Bash(git worktree list:*), Bash(gh pr list:*), Bash(gh pr view:*)
---

# /task-explain: jelaskan tugas dengan bahasa manusia

Argumen: `$ARGUMENTS` (task ID, mis. `A-P4-001`). Bila kosong, tanya ID-nya lalu berhenti. Bila belum tahu harus mengerjakan apa, sarankan `/next-task <peran>`.

Skill ini **hanya membaca**. DILARANG mengubah file, membuat branch/worktree, commit, atau memanggil API FIRMS. Tetap patuhi anggaran baca AGENTS.md §2: jangan membaca utuh file WBS/dependency matrix/graf/jadwal, isi `data/`, atau `.env`.

## Langkah

`T` = `python -I docs/10-execution-plan/tools/task.py`

1. **Orientasi singkat.** Baca `docs/STATUS.md` (bila belum dibaca di sesi ini) dan jalankan `git fetch -q origin`.
2. **Kartu tugas.** Jalankan `T check <ID>`. Catat juga exit code-nya. Exit code ≠ 0 **tidak** menghentikan penjelasan; itu bahan bagian "Bisa mulai sekarang?". Exit 3 (tidak sinkron/ID salah) → laporkan dan berhenti.
3. **Konteks peran.** Dari prompt peran di `docs/10-execution-plan/11-role-prompts/` (`role-a-…`, `role-b-…`, `role-c-…`, `role-d-…`; tugas `X-` = koordinator, pakai STATUS + `10-phase-gates.md`), baca hanya bagian TUJUAN PERAN, STANDAR TEKNIS, dan SERAH-TERIMA yang relevan.
4. **Bahan tugas.** Baca file di kolom **Input** dan **Spesifikasi** kartu, hanya bagian yang relevan (Grep judul/ID dulu, lalu Read dengan `offset`/`limit`). ID seperti `OQ-xx`, `A-xx`, `R-xx`, `HD-xx`, `CR-xx`, `FR-xx`, `Q-xx` dicari dengan Grep, lalu baca bagian itu saja. Kontrak antarmuka: bagian peran terkait di `06-interface-contracts.md`.
5. **Apa yang sudah ada.**
   - Path di **Output**/**File tugas**: cek di `origin/main` dengan `git ls-tree -r --name-only origin/main -- <path>` (jangan membaca isi besar; cukup daftar file dan, bila perlu, kepala file).
   - Dependensi yang sudah ✅: apa hasilnya (file/dokumen) yang bisa langsung dipakai.
   - Pekerjaan berjalan: `gh pr list --state all --search "<ID> in:title" --json number,title,state,headRefName,url` dan baris "Branch lain" di kartu.
6. **Masalah/risiko yang sudah diketahui.** Dari kartu (Spesifikasi, Catatan), dokumen spesifikasi yang dibaca, dan register (cari ID risiko/OQ yang disebut, jangan membaca register utuh). Tulis hanya yang benar-benar ditemukan. Jangan mengarang.

## Format jawaban (WAJIB, bahasa Indonesia, mudah dipahami)

Tulis untuk teman satu tim yang **bukan spesialis** di area tugas ini. Aturan gaya:
- Kalimat pendek. Mulai dengan bahasa sehari-hari, lalu baru detail teknis.
- Setiap istilah teknis (mis. *partition key*, *idempoten*, *fixture*, *NRT/SP*) dijelaskan satu kalimat saat pertama muncul, atau dikumpulkan di bagian Kamus.
- Analogi boleh, maksimal satu atau dua, dan harus tepat.
- Jangan menyalin kartu mentah-mentah. Terjemahkan maksudnya. Tetap sebut path file dan perintah apa adanya (dalam `backtick`).
- Bila sesuatu tidak diketahui, tulis "belum jelas" dan sebut siapa yang bisa ditanya (pemilik dependensi / koordinator).

Gunakan judul bagian berikut, berurutan:

```
## <ID> — <judul tugas>
Pemilik: <peran> (<nama dari STATUS.md>) · Fase P<N> · Prioritas · Target tanggal

### Intinya (1 paragraf)
Apa tugas ini dan kenapa penting, tanpa jargon.

### Gambaran sistem yang perlu dipahami
Bagian sistem SIGAPI mana yang disentuh, bagaimana alurnya (sumber data → pipeline → Cassandra → API → web),
dan posisi tugas ini di alur itu. 3–6 poin.

### Masalah / hal yang sudah diketahui
Batasan, risiko, keputusan yang sudah diambil (sebut ID-nya: HD-xx, OQ-xx, …) yang memengaruhi cara mengerjakan.

### Yang sudah ada
- Hasil tugas sebelumnya yang bisa dipakai (dependensi ✅ + file-nya)
- File/folder yang sudah ada di repo untuk tugas ini
- PR/branch yang sudah berjalan (bila ada)

### Yang perlu dikerjakan
Langkah berurutan (dari kolom Langkah kartu, diterjemahkan jadi tindakan konkret).

### Deliverables: file yang dibuat / diubah
| File / folder | Baru atau ubah | Isinya apa |
Tambahkan baris `docs/10-execution-plan/13-progress-tracker.md` (baris <ID> saja: centang + bukti).

### Cara tahu tugas ini selesai
Kriteria penerimaan diterjemahkan jadi daftar periksa, plus perintah verifikasi persis dari kartu
dan bukti yang wajib ditempel di PR.

### Bisa mulai sekarang?
Status dari `task.py check` (✅/⏳/🔧/▶/⛔) dengan bahasa biasa:
- exit 0 → siap; sebut perintah worktree yang dicetak `check`.
- exit 1 → terblokir oleh apa (sebut tugas & pemiliknya) atau sudah ada branch milik siapa.
- exit 2 → sudah selesai / menunggu persetujuan / tugas manusia saja.

### Siapa yang terdampak (serah-terima)
Tugas yang menunggu tugas ini (Dependen) dan apa yang harus diserahkan ke siapa.

### Kamus singkat
Istilah teknis yang muncul di atas, masing-masing 1 kalimat.

### Langkah berikutnya
`/implement <ID>` untuk mulai mengerjakan (atau tindakan lain yang sesuai status).
```

Panjang ideal: cukup untuk dibaca 3–5 menit. Jangan menambahkan saran desain yang mengubah keputusan yang sudah disetujui; bila melihat celah, tulis sebagai pertanyaan terbuka.
