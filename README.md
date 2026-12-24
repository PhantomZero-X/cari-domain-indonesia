# CariDomain — Cek Domain Indonesia Otomatis

**Live: https://cari-domain-indonesia.vercel.app**

Website + script CLI untuk mencari dan mengecek ketersediaan domain Indonesia
(`.id`, `.co.id`, `.my.id`, `.web.id`, `.biz.id`, `.ai.id`, `.or.id`, `.ac.id`,
`.sch.id`, `.ponpes.id`, `.net.id`, `.desa.id`, `.go.id`, `.mil.id`) langsung
ke **RDAP resmi PANDI** (`https://rdap.pandi.id/rdap/domain/<domain>`).

Tanpa backend, tanpa API key, tanpa database. Browser/script bertanya langsung
ke registry.

## Isi paket

| File | Fungsi |
|---|---|
| `index.html` | Website lengkap satu file (HTML+CSS+JS, nol dependensi) |
| `check_domain.py` | Script automation CLI (Python 3, standard library saja) |
| `test_check_domain.py` | Test offline untuk logika CLI |
| `README.md` | Dokumen ini |

## Website (`index.html`)

Buka langsung di browser, atau host di mana saja (GitHub Pages, Vercel, Netlify,
shared hosting — file statis biasa).

Fitur:

- **Satu nama** — ketik nama/URL/domain lengkap, dicek ke semua ekstensi terpilih sekaligus.
- **Bulk / massal** — tempel daftar nama (maks 200 pengecekan per jalan, antrean 4 paralel).
- **Generator nama** — kata kunci + kategori (toko, tech, kuliner, jasa, personal)
  digabung awalan/akhiran khas Indonesia, lalu langsung dicek.
- **Scan Domain** — masukkan domain lengkap (mis. `dpr.go.id`), otomatis muncul:
  data registrasi RDAP, semua record DNS (A/AAAA/CNAME/MX/TXT/NS/SOA/CAA/DS + www),
  IP publik + negara/ISP/ASN/reverse DNS, MX/SPF/DMARC, dan subdomain dari log
  sertifikat (CertSpotter/crt.sh), lengkap dengan peringatan domain expired/SERVFAIL.
  Juga bisa via URL: `?scan=dpr.go.id`. IP di belakang CDN dilabeli **IP edge CDN** —
  alat ini hanya membaca data publik, tidak memburu IP origin di belakang CDN.
- Hasil per domain: status tersedia/terdaftar/belum pasti, registrar, tanggal
  daftar & kedaluwarsa (+ sisa hari), nameserver, status code, flag premium,
  peringatan dokumen untuk ekstensi terbatas.
- Filter, urutkan (tersedia dulu / nama / kedaluwarsa terdekat), statistik.
- **Watchlist** + cek ulang, riwayat pencarian, cache hasil 10 menit —
  semuanya di `localStorage` browser pengguna.
- Export **CSV/JSON**, salin daftar yang tersedia.
- Tombol daftar ke registrar resmi (Qwords, Niagahoster) + link RDAP/WHOIS PANDI.
- UI dwibahasa Indonesia/Inggris, responsif, `Ctrl+K` untuk fokus pencarian.
- **Otomasi via URL**: `?q=tokonusantara`, `?q=nama&ext=id,co.id,ai.id`,
  `?names=a,b,c&ext=id,my.id` langsung menjalankan pengecekan saat halaman dibuka.

Kalau RDAP tidak terjangkau dari browser (mis. CORS/jaringan), website otomatis
jatuh ke cek DNS-over-HTTPS dan hasilnya **dilabeli jelas** sebagai belum
terkonfirmasi registry — bukan disamarkan sebagai kepastian.

## Script CLI (`check_domain.py`)

```bash
# Cek satu nama ke ekstensi populer
python3 check_domain.py tokonusantara

# Pilih ekstensi sendiri / semua ekstensi .id
python3 check_domain.py --ext id,co.id,ai.id tokonusantara warungkopi
python3 check_domain.py --ext all tokonusantara

# Bulk dari file, hasil ke CSV
python3 check_domain.py --file names.txt --csv hasil.csv

# Generator nama + hanya tampilkan yang tersedia
python3 check_domain.py --generate kopi --category shop --only-available

# Scan satu domain lengkap (RDAP + DNS + IP/ASN + mail + subdomain)
python3 check_domain.py --scan dpr.go.id
python3 check_domain.py --scan dpr.co.id --json scan-dpr.json

# JSON untuk diproses script lain / cron
python3 check_domain.py --file names.txt --json hasil.json --workers 4
```

Format `names.txt`: satu nama atau domain lengkap per baris, baris diawali `#`
dianggap komentar.

Contoh otomasi terjadwal (cek watchlist tiap pagi, simpan CSV):

```cron
0 8 * * * cd /path/cari-domain-indonesia && python3 check_domain.py --file watchlist.txt --csv hasil-$(date +\%F).csv
```

## Arti status (penting, jangan dibalik)

- **available / tersedia** — tidak ada record di RDAP PANDI. Ini saringan pertama
  yang akurat, **bukan jaminan** bisa didaftarkan: nama premium (sangat pendek),
  reserved, konflik merek, atau ekstensi terbatas tanpa dokumen tetap bisa
  ditolak registrar.
- **taken / terdaftar** — record registry ada; registrar & tanggal kedaluwarsa
  ditampilkan bila diterbitkan registry.
- **unknown / belum pasti** — jaringan/rate-limit/response bermasalah. Cek ulang,
  atau verifikasi manual di <https://pandi.id/whois>.

Harga sengaja **tidak** ditampilkan: harga ditentukan registrar dan berubah
karena promo, jadi angka di sini hanya akan basi dan menyesatkan.

## Syarat ekstensi (ringkasan)

- Terbuka tanpa dokumen khusus: `.id`, `.my.id`, `.web.id`, `.biz.id`, `.ai.id`
- Perlu dokumen: `.co.id` (NIB + identitas), `.or.id` (akta/surat organisasi + KTP),
  `.ac.id` / `.sch.id` / `.ponpes.id` (dokumen lembaga pendidikan)
- Jalur registrar khusus: `.net.id` (telekomunikasi), `.desa.id`, `.go.id`, `.mil.id`

Selalu verifikasi syarat terbaru di PANDI/registrar sebelum membayar.

## Test

```bash
python3 test_check_domain.py
```

## Catatan etika otomasi

Jaga `--workers` tetap kecil (default 4) dan jangan membombardir RDAP registry.
Alat ini untuk mencari nama domain sendiri, bukan untuk memanen data registrant.
