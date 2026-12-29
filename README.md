# Quentra

Platform sinyal dan trading kuantitatif untuk **BTCUSDT** dan **ETHUSDT**: katalog algo dengan trade log sejak 2020, chart live, Signal Radar, dashboard Altseason, serta trading manual dan otomatis di **Hyperliquid** lewat login wallet. Pengunjung juga bisa daftar dan login dengan email.

Satu proses FastAPI melayani semuanya: API, WebSocket, dan frontend. Database memakai SQLite lokal yang dibuat otomatis. Tidak perlu API key, database server, atau file `.env`.

**Isi:** [Install di VM](#install-di-vm) · [Akses dari internet](#akses-dari-internet) · [Setelah install](#setelah-install) · [Konfigurasi](#konfigurasi) · [Update dan backup](#update-dan-backup) · [Troubleshooting](#troubleshooting) · [Fitur](#fitur) · [Pengembangan](#pengembangan) · [API](#api)

---

## Install di VM

### Yang dibutuhkan

| | |
|---|---|
| OS | Ubuntu 24.04 (Python 3.12). Panduan ini diuji di versi ini |
| RAM | 2 GB; tambahkan swap jika VM juga menjalankan aplikasi lain |
| Disk | 3 GB kosong |
| User | User biasa dengan akses `sudo`, jangan `root` |
| Jaringan | VM harus bisa membuka `api.binance.com`. Binance memblokir beberapa negara, termasuk AS, jadi pilih region lain (misalnya Singapura) |

Node.js **tidak diperlukan**, karena hasil build frontend sudah ada di repo.

Cek akses Binance dulu. Hasilnya harus `200`; `451` atau `403` berarti region VM diblokir:

```bash
curl -s -o /dev/null -w '%{http_code}\n' https://api.binance.com/api/v3/ping
```

### 1. Ambil kode dan pasang dependensi

```bash
sudo apt update && sudo apt install -y git curl python3-venv
git clone https://github.com/klapauciusalgo/quentra-v2.git ~/quentra
cd ~/quentra
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
```

### 2. Jalankan sebagai service

Perintah ini membuat service systemd dengan user dan folder Anda, lalu menyalakannya. Service otomatis hidup lagi setelah crash atau reboot.

```bash
cd ~/quentra
sudo tee /etc/systemd/system/quentra-local.service > /dev/null <<UNIT
[Unit]
Description=Quentra (FastAPI backend + frontend on 127.0.0.1:8090)
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$PWD/backend
Environment=PYTHONUNBUFFERED=1
ExecStart=$PWD/.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8090
Restart=always
RestartSec=5s
KillMode=mixed
TimeoutStopSec=15

[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload
sudo systemctl enable --now quentra-local
```

### 3. Cek hasilnya

Start pertama mengunduh candle yang terlewat dari Binance, lalu memproses sinyal semua algo sejak snapshot di repo dibuat. Perkiraannya 30 detik ditambah sekitar 1 menit untuk setiap bulan sejak snapshot (tanggalnya ada di `backend/data/engine_snapshot.json`). Start berikutnya cepat.

```bash
curl -s http://127.0.0.1:8090/api/status
```

Instalasi berhasil jika muncul `"status":"ONLINE"` dan `"binance_ws_connected":true`. Jika tidak, lihat log: `journalctl -u quentra-local -n 50`.

### Data yang langsung tersedia

| Data | Isi |
|---|---|
| Candle BTC dan ETH | 30m, 1h, 4h, 1D, dan 1W sejak 2020 atau lebih awal, dilengkapi otomatis sampai sekarang |
| Riwayat trade algo | Semua trade sejak 2020, termasuk posisi algo yang masih terbuka |
| Altseason | Sampai tanggal snapshot. Pasang [refresh harian](#refresh-harian-altseason-opsional) agar terus terbarui |

Akun, paket Pro, setting Automation, dan key tidak pernah ada di repo. Setiap instalasi mulai kosong.

---

## Akses dari internet

Aplikasi sengaja hanya mendengarkan di `127.0.0.1`. Jangan buka port 8090 ke publik; pilih salah satu cara berikut.

### Opsi A: hanya untuk Anda (SSH tunnel)

Jalankan di laptop Anda, lalu buka <http://localhost:8090>:

```bash
ssh -L 8090:127.0.0.1:8090 USER@IP_VM
```

### Opsi B: domain sendiri dengan HTTPS (disarankan untuk publik)

1. Arahkan DNS A record domain ke IP VM.
2. Buka port 80 dan 443 di firewall VM dan di panel cloud.
3. Pasang Caddy, yang mengurus sertifikat HTTPS otomatis. Ganti `quentra.example.com` dengan domain Anda. Perintah ini menimpa `/etc/caddy/Caddyfile`, jadi jika Caddy sudah dipakai, tambahkan bloknya secara manual.

```bash
sudo apt install -y caddy
sudo tee /etc/caddy/Caddyfile > /dev/null <<'CADDY'
quentra.example.com {
    reverse_proxy 127.0.0.1:8090 {
        header_up CF-Connecting-IP {remote_host}
    }
}
CADDY
sudo systemctl reload caddy
```

Baris `header_up` meneruskan IP asli pengunjung, yang dipakai untuk membatasi percobaan login.

### Opsi C: link publik sementara tanpa domain

Cloudflare quick tunnel memberi URL `https://….trycloudflare.com`. URL berubah setiap kali tunnel dimulai ulang.

```bash
curl -L -o /tmp/cloudflared.deb https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-$(dpkg --print-architecture).deb
sudo dpkg -i /tmp/cloudflared.deb
cloudflared tunnel --url http://127.0.0.1:8090
```

Agar tunnel tetap hidup, pakai template [`ops/quentra-local-tunnel.service`](ops/quentra-local-tunnel.service) dan sesuaikan user serta path di dalamnya.

---

## Setelah install

### Login dan paket Pro

Pengunjung login dengan menandatangani pesan dari wallet browser (misalnya MetaMask atau Rabby), atau dengan [kode lewat email](#login-dengan-email) jika diaktifkan. Semua akun mulai sebagai Regular. Paket Pro, yang membuka tesis strategi dan parameter eksekusi, diberikan dari server dan langsung berlaku:

```bash
cd ~/quentra/backend
../.venv/bin/python manage_plans.py pro 0xALAMAT_WALLET
../.venv/bin/python manage_plans.py pro orang@example.com        # akun email, setelah login pertama
../.venv/bin/python manage_plans.py regular 0xALAMAT_WALLET   # cabut Pro
../.venv/bin/python manage_plans.py list
```

### Login dengan email

Mati sampai mail server diatur; sebelum itu hanya login wallet yang tampil. Yang dibutuhkan adalah satu akun SMTP:

- **Gmail:** buat akun khusus untuk Quentra (jangan akun pribadi), nyalakan verifikasi 2 langkah, lalu buat *app password* di `myaccount.google.com/apppasswords`. Host `smtp.gmail.com`, port `587`. Gmail membatasi jumlah email per hari.
- **Domain sendiri (disarankan untuk banyak pengguna):** pakai layanan email transaksional, verifikasi domainnya (SPF dan DKIM), lalu pakai host, user, dan key SMTP dari layanan itu.

```bash
cd ~/quentra/backend
../.venv/bin/python manage_email.py setup              # password diketik tanpa tampil di layar
../.venv/bin/python manage_email.py test anda@example.com
../.venv/bin/python manage_email.py status             # atau: off, untuk mematikan
```

Berlaku langsung tanpa restart. Jalankan sebagai user yang sama dengan service.

**Agar tidak masuk spam:** alamat `@gmail.com` yang mengirim email otomatis mudah dianggap spam, dan reputasinya tidak bisa diatur dari server. Solusi yang tahan lama adalah mengirim dari domain sendiri dengan SPF, DKIM, dan DMARC yang lolos. Cek di Gmail lewat **Show original**: ketiganya harus `PASS`.

Yang perlu diketahui:

- Kode 6 digit berlaku 10 menit, sekali pakai, maksimal 5 percobaan, dan hanya di browser yang memintanya. Database hanya menyimpan hash-nya.
- **Login email hanya untuk melihat** dan mengatur notifikasi. Trading, automation, dan aksi admin selalu butuh login wallet, jadi email yang dibobol tidak bisa membuka order.
- Pengguna email bisa menyambungkan wallet lewat menu akun, dan pengguna wallet bisa menambah atau melepas email dari menu yang sama. Setelah tersambung, login email menampilkan portfolio wallet itu.
- Batas pengiriman: 1 kode per menit, 5 per jam, dan 15 per hari untuk tiap alamat; 20 per jam untuk tiap IP; serta batas harian seluruh server (`QUENTRA_EMAIL_DAILY_LIMIT`).

### Refresh harian Altseason (opsional)

Tanpa langkah ini, menu Altseason tetap tampil, tetapi datanya berhenti di snapshot yang ada di repo.

Unduh data lengkap satu kali, sekitar 1-2 jam. Proses berjalan di background:

```bash
cd ~/quentra/backend
nohup ../.venv/bin/python altseason/refresh.py --bootstrap > runtime/altseason_refresh.log 2>&1 &
tail -f runtime/altseason_refresh.log    # Ctrl+C hanya menutup tampilan log
```

Setelah selesai, pasang jadwal harian pada 00:20 UTC, sesudah candle harian Binance tutup. Cron memakai timezone server, jadi perintah ini menghitung jam lokalnya:

```bash
cd ~/quentra/backend
JADWAL=$(date -d '00:20 UTC' +'%-M %-H')
(crontab -l 2>/dev/null; echo "$JADWAL * * * cd $PWD && ../.venv/bin/python altseason/refresh.py >> runtime/altseason_refresh.log 2>&1") | crontab -
crontab -l
```

Jalankan sekali saja agar jadwalnya tidak dobel. Detail pipeline ada di [`backend/altseason/README.md`](backend/altseason/README.md).

### Trading di Hyperliquid

Default-nya **testnet**, tanpa uang sungguhan. Order di mainnet ditolak sampai Anda mengaktifkannya di server:

```bash
sudo mkdir -p /etc/systemd/system/quentra-local.service.d
sudo cp ~/quentra/ops/quentra-local-mainnet.conf.example /etc/systemd/system/quentra-local.service.d/mainnet.conf
sudo systemctl daemon-reload && sudo systemctl restart quentra-local
```

> **Peringatan:** setelah mainnet aktif, wallet yang memilih mainnet dan menyalakan Automation akan membuka posisi dengan uang sungguhan. Coba dulu di testnet. Hapus file `mainnet.conf`, lalu ulangi baris terakhir, untuk mematikannya. Posisi yang sudah terbuka tidak ikut ditutup.

Order dikirim lewat *agent wallet* yang disetujui pengguna. Agent hanya bisa trading, tidak bisa menarik dana, dan key-nya disimpan terenkripsi di server.

### Aplikasi HP dan notifikasi

Quentra bisa dipasang sebagai aplikasi (PWA) dan mengirim push notification, juga saat aplikasinya ditutup. Tidak perlu akun atau layanan tambahan: key push dibuat otomatis di `runtime/secrets/vapid.key`. Syaratnya alamat **HTTPS** (Opsi B atau C) dan server yang boleh mengakses internet keluar.

1. Di komputer yang sudah login: klik lonceng, ikon gerigi, lalu **Link a phone**.
2. **Android:** scan QR, tap **Link this phone**, lalu nyalakan notifikasi dari ikon gerigi yang sama. Pasang aplikasinya lewat **Install Quentra app** (opsional).
3. **iPhone/iPad (iOS 16.4+):** scan QR, tap Share lalu **Add to Home Screen**. Buka Quentra dari Home Screen, masukkan kodenya, lalu nyalakan notifikasi. Apple hanya mengizinkan notifikasi untuk aplikasi di Home Screen.

HP yang ditautkan **hanya bisa melihat** dan mengatur notifikasi. Trading, automation, dan ganti network ditolak server. Kode berlaku 10 menit dan sekali pakai; sesinya 90 hari. **Sign out on all devices** memutus semua HP.

| Notifikasi | Contoh |
|---|---|
| Sinyal algo | `BUY ETH · Aurelis` |
| Order automation di testnet (simulasi) | `TESTNET · Opened long ETH` |
| Order automation di mainnet (uang sungguhan) | `LIVE · Closed long ETH +5.53%` |
| Order dilewati atau gagal | `LIVE · ETH has no stop-loss` |
| Altseason | `Altseason: WATCH` |

Langganan notifikasi terikat pada alamat web. Jika domain atau URL tunnel berubah, pasang dan tautkan ulang HP di alamat baru. Automation tidak bergantung pada notifikasi.

### Widget iPhone

Widget untuk Home Screen (sedang dan besar) dan Lock Screen: equity, hasil 14 hari, status Altseason, dan status empat algo (BTC: B48 Runner dan Aurelis V2; ETH: Aurelis dan B48 Runner). Daftar algonya diatur di `WATCHLIST` pada `backend/widget_api.py`. Berjalan di [Scriptable](https://apps.apple.com/app/scriptable/id1405459188), aplikasi gratis (iOS 17+).

1. Di iPhone, buka `https://DOMAIN-ANDA/widget` dan ikuti langkahnya: pasang Scriptable, salin script, tempel sebagai script baru bernama `Quentra`.
2. Di komputer yang sudah login: klik lonceng, ikon gerigi, lalu **iPhone widget** untuk mendapat kode.
3. Jalankan script di Scriptable, masukkan kodenya, lalu tambahkan widget Scriptable dan pilih script `Quentra`.

Widget memakai token sendiri yang hanya bisa membaca ringkasan ini. Hapus kapan saja dari menu yang sama. iOS yang menentukan kapan widget diperbarui; jam di widget menunjukkan umur datanya. Jika alamat server berubah atau ada versi baru, salin ulang script dari halaman `/widget`; kode baru tidak diperlukan.

---

## Konfigurasi

Semua opsional. Tambahkan sebagai baris `Environment=NAMA=nilai` lewat `sudo systemctl edit quentra-local` (di bawah `[Service]`), lalu restart.

| Variabel | Default | Fungsi |
|---|---|---|
| `QUENTRA_EXECUTION` | `on` | `off` mematikan semua eksekusi order |
| `QUENTRA_EXECUTION_MAINNET` | kosong | `1` mengizinkan order di mainnet |
| `QUENTRA_HL_NETWORK` | `testnet` | Network awal untuk wallet yang belum memilih (`testnet` / `mainnet`) |
| `QUENTRA_AGENT_MASTER_KEY` | dibuat otomatis | Key Fernet untuk mengenkripsi agent wallet, pengganti file di `runtime/secrets/` |
| `QUENTRA_VAPID_PRIVATE_KEY` | dibuat otomatis | Key push notification, pengganti file di `runtime/secrets/`. Jika berubah, semua perangkat harus menyalakan notifikasi lagi |
| `QUENTRA_PUSH_CONTACT` | alamat situs | Kontak untuk layanan push (`mailto:` atau `https://`) |
| `QUENTRA_SMTP_HOST`, `QUENTRA_SMTP_PORT`, `QUENTRA_SMTP_USER`, `QUENTRA_SMTP_PASSWORD`, `QUENTRA_EMAIL_FROM` | dari `manage_email.py setup` | Mail server untuk [login email](#login-dengan-email), pengganti `runtime/secrets/email.json`. Port 465 memakai TLS langsung, port lain wajib STARTTLS |
| `QUENTRA_EMAIL_DAILY_LIMIT` | `300` | Jumlah kode login yang boleh dikirim dalam 24 jam |
| `QUENTRA_LOCAL_ADMIN` | `0` | `1` mematikan login dan menganggap semua pengunjung admin. **Jangan dipakai di server publik** |
| `QUENTRA_ALLOWED_HOSTS` | kosong (semua) | Domain yang boleh dipakai login dan trading, dipisah koma. **Disarankan** jika memakai domain sendiri, misalnya `quentra.example.com` |
| `QUENTRA_ADMIN_WALLETS` | kosong (tidak ada) | Alamat wallet operator, dipisah koma. Hanya wallet ini yang boleh menutup sinyal algo lewat API. Paket Pro tidak memberi akses ini |
| `QUENTRA_CORS_ORIGINS` | kosong | Situs lain yang boleh membaca API publik dari browser |
| `QUENTRA_API_DOCS` | kosong | `1` menyalakan dokumentasi interaktif di `/docs` |
| `ALTSEASON_DATA_DIR` | `backend/runtime/altseason_data/` | Lokasi data pipeline Altseason. Pasang di baris cron, bukan di service |

---

## Update dan backup

**Update ke versi terbaru:**

```bash
cd ~/quentra
git pull
.venv/bin/pip install -r backend/requirements.txt
sudo systemctl restart quentra-local
```

Update tidak mengubah riwayat trade di server yang sudah berjalan. Instalasi sebelum 26 Des 2026 menyimpan riwayat versi lama; untuk menggantinya dengan snapshot di repo, matikan dulu Automation dan tutup posisinya, lalu:

```bash
cd ~/quentra/backend/runtime
sudo systemctl stop quentra-local
mv catalogs catalogs.old-$(date +%F)
sudo systemctl start quentra-local
```

**Backup.** Semua data milik server ada di `backend/runtime/` dan tidak ikut ke git. Yang wajib disimpan adalah `wallet.db` (akun, paket, setting automation) dan `secrets/` (key enkripsi, password mail server). Keduanya harus disimpan bersama: tanpa key, agent wallet di database tidak bisa dibuka.

```bash
cd ~/quentra/backend/runtime
sudo systemctl stop quentra-local
(umask 077; tar czf ~/quentra-backup-$(date +%F).tar.gz wallet.db $(ls -d secrets 2>/dev/null))
sudo systemctl start quentra-local
```

File backup ini rahasia. Folder `secrets/` baru muncul setelah ada agent wallet pertama atau mail server diatur. Saat service berhenti, automation juga berhenti sebentar.

**Uninstall.** Tutup dulu posisi automation yang masih terbuka, simpan backup, lalu:

```bash
sudo systemctl disable --now quentra-local
sudo rm -r /etc/systemd/system/quentra-local.service /etc/systemd/system/quentra-local.service.d
sudo systemctl daemon-reload
```

Hapus juga baris Altseason lewat `crontab -e` dan folder `~/quentra`.

---

## Troubleshooting

| Gejala | Solusi |
|---|---|
| `error: externally-managed-environment` | Pakai `.venv/bin/pip`, bukan `pip` sistem |
| `ModuleNotFoundError` di log | Ulangi `.venv/bin/pip install -r backend/requirements.txt`, lalu restart |
| `binance_ws_connected` tetap `false` | Region VM kemungkinan diblokir Binance. Ulangi cek `curl` di bagian [Yang dibutuhkan](#yang-dibutuhkan) |
| Service mati berulang, log berisi `Killed` atau `oom` | RAM kurang. Tambah swap: `sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile` |
| `address already in use` | Port 8090 terpakai. Cek dengan `sudo ss -ltnp \| grep 8090` |
| Login wallet gagal dengan `Cross-origin request rejected` | Reverse proxy tidak meneruskan header `Host` asli. Caddy melakukannya otomatis; di Nginx tambahkan `proxy_set_header Host $host;` |
| Notifikasi HP tidak muncul | Ikon gerigi di lonceng, lalu **Send a test**. Jika tes gagal, matikan dan nyalakan lagi. Di Android, cek juga izin notifikasi Chrome dan mode hemat baterai |
| Widget iPhone menampilkan jam oranye `From ...` | Server tidak terjangkau saat pembaruan terakhir. Cek alamat di baris `SERVER` pada script |
| "Data as of" di Altseason tertinggal | Cek `backend/runtime/altseason_refresh.log` dan jam di `crontab -l` |

---

## Fitur

1. **Pixel Trading Floor (16-Bit Living Office)**:
   - Ruang kantor isometrik retro dengan 5 agen AI kuantitatif yang aktif bekerja:
     - **Researcher**: Memindai likuiditas makro, metriks on-chain, dan sentimen derivatif.
     - **Quant**: Menjalankan indikator teknikal, breakout internal SMC, dan Moving Average.
     - **Trader**: Workstation berdiri dengan headset dan pita ticker, mengeksekusi panggilan arah (Long/Short/Wait).
     - **Informan**: Berada di dekat jendela dengan papan outlook makro (siklus Weekly MA55).
     - **Risk Officer**: Menjaga batas leverage, buffer likuidasi (-96%), dan alokasi margin 20%.
   - **Central Floor Screen / Arcade Terminal Ticket**: Menampilkan sinyal live yang aktif lengkap dengan confidence meter bar tersegmentasi, target entry, stop loss, dan breakeven lock.
   - **Interaktif**: Klik setiap meja agent untuk membuka **Reasoning Log** analisis lengkap dalam teks transparan.

2. **Interactive Candlestick Chart BTCUSDT (TradingView Lightweight Charts)**:
   - Timeframe lengkap: **`30m`**, **`1h`**, **`4h`**, **`1D`**, **`1W`**.
   - Indikator moving average bawaan: **MA8**, **MA25**, **MA50**, **MA55 (Macro Weekly Anchor)**, dan **MA111 (Pi Cycle)**.
   - **Strategy Execution Markers**: Visualisasi panah hijau (Buy/Long) dan panah merah (Sell/Exit/Short) historis langsung di atas chart candlestick saat strategi dipilih!
   - Tooltip OHLCV presisi tinggi dengan pelacakan kursor crosshair.

3. **Koneksi Live WebSocket Binance**:
   - Backend terhubung otomatis ke WebSocket publik Binance (`wss://stream.binance.com:9443/ws/btcusdt@ticker` dan `kline_30m`).
   - Menyediakan streaming harga live BTCUSDT secara real-time, statistik 24 jam (High, Low, Volume, % Change).
   - Data historis lokal di `backend/data/*.parquet` (BTC & ETH, 30m–1w), otomatis dilengkapi candle yang terlewat dari Binance saat start.
   - Reconnect otomatis jika koneksi terputus.

4. **Katalog algo (14 untuk BTCUSDT, 9 untuk ETHUSDT)**:
   - **Long Strategies**:
     1. **Aurelis (`pippo-30m-alpha`)**: Breakout 30M 36-bar dengan filter 4H SMA 111 & 1H EMA 50; stop dikunci ke breakeven (+0.2%) setelah +3%, exit saat structural floor 96-bar (48 jam) jebol, hard stop 5%, target +75%.
     2. **Novera (`pippo-30m-new-gen`)**: MA-squeeze 30M (MA25/MA50 spread < 0.15%, ATR < 1%) dengan regime 1H dan 4H MA111; force close 0.5% di bawah kedua MA, stop 2%, target +20%.
     3. **Kairon (`pippo-30m-grd`)**: Varian MA-squeeze Novera tanpa filter 4H (hanya regime 1H).
     4. **Elaris (`pippo-1h-enhanced`)**: SMC 1H, breakout 16-bar dengan filter 4H SMA 111, exit structural floor 48-bar, hard stop 8%, breakeven lock di +5%, target +75%.
     5. **Tessara (`pippo-30m-scalp`)**: Aturan entry Aurelis; ambil 30% posisi di +4% lalu kunci stop ke breakeven, 70% sisanya jalan sampai +75% atau structural exit.
     6. **Mavora (`pure-macro-weekly-ma55`)**: Regime siklus mingguan. BTC: LONG saat weekly close >= MA55, SHORT di bawahnya. ETH: long-only (cash di bawah MA55).
     7. **Orvane (`pippo-4h-original`)**: SMC klasik Pine Script v5 di 4H, entry 5-bar BOS di atas SMA 111, exit bearish CHoCH, hard stop 15%, target +75%.
     8. **Orvane VT (`pippo-4h-original-vt`)**: Sinyal identik Orvane; ukuran posisi saat entry = min(1, 40% / volatilitas tahunan 30 hari) untuk drawdown lebih dangkal.
     9. **B48 Runner (`b48-1h-breakout-runner`)**: Close 1H menembus high tertinggi 48 jam sebelumnya (Donchian, crossing) dengan regime 4H SMA 111 & 1H EMA 50 dan filter momentum 30 hari ≥ −10%. Ukuran posisi = min(1, 55% / volatilitas 30 hari), tanpa leverage. Normal: stop 5%, breakeven di +2,5%, exit saat close 1H menembus low 168 jam. Strong (daily ≥ SMA200 & return 90 hari > 20%): stop 15%, exit saat daily close < SMA50. Tanpa take profit. Versi ETH memakai target volatilitas 45% dan tanpa mode Strong.
     10. **Aurelis V2 (`pippo-30m-alpha-v2`, BTC saja)**: Aurelis dengan filter momentum: tidak entry jika harga turun lebih dari 10% dalam 30 hari. Breakeven dikunci lebih awal di +2,5%, dan ada mode Strong untuk bull market kuat.
   - **Short Strategies** (BTC saja, aktif hanya saat weekly close < MA55):
     1. **Noxara (`pippo-30m-short-v2-a`)**: Breakdown 32-bar + filter 4H < SMA 111, fast breakeven 1.5%, TP 12%, hard stop 5%.
     2. **Velora (`pippo-30m-short-v2-b`)**: Entry 28-bar lebih cepat, fast breakeven 2.5%, TP 20%, hard stop 5%.
     3. **Sorevia (`pippo-30m-short-v2-c`)**: Exit struktural cepat 16-bar + filter 4H, fast breakeven 2.5%, TP 50%, hard stop 6%.
     4. **Aurelis Short (`pippo-30m-alpha-short`, eksperimental)**: Breakdown 48-bar di awal bear market, hard stop 5%, breakeven di -3%, trailing stop 10%.
   - **Metrik performa** (return, CAGR, win rate, profit factor, drawdown, YoY) dihitung otomatis dari trade log dan selalu terbaru di aplikasi/API. Seluruh trade log sejak 2020 dihasilkan oleh engine live yang sama di atas candle Binance terverifikasi, dengan fee 0.09% per sisi (0.18% round-trip).

5. **Signal Radar (near entry / near exit)**:
   - Menilai setiap algo dengan aturan engine yang sama: **ARMED** (semua filter lolos, tinggal harga close melewati level), **BLOCKED** (harga dekat tapi filter belum lolos, disebutkan filter mana), atau **WATCHING** (jauh / level sudah terlewati).
   - Jarak ditampilkan dalam % dan kelipatan ATR timeframe algo; countdown ke candle close berikutnya; algo yang menunggu level sama digabung jadi satu baris.
   - Radar exit untuk posisi terbuka: stop / breakeven, exit struktural, MA force close, flip MA55 mingguan, dan target.
   - Peluang historis per tingkat kedekatan (replay 2020-sekarang, `research/quant-2026-12/radar_calibration.py`), alert in-app satu kali per setup dengan sensitivitas Early / Normal / Tight dan pilihan algo yang dipantau.
   - Endpoint publik: `GET /api/signals/radar`.

6. **Algo Explorer & Preference Matcher**:
   - Filter cepat berdasarkan arah (Long / Short / All), timeframe (30m, 1h, 4h, 1W), dan gaya risiko.
   - Pilihan tampilan: **Card Grid View** atau **Comparison Matrix Table**.
   - Modal deep-dive per strategi dengan metrik lengkap, parameter aturan, breakdown YoY (2020–2026), dan tabel riwayat trade lengkap dengan fitur pencarian.

7. **Kalkulator Risiko & Likuidasi Leverage**:
   - Perhitungan matematis keamanan margin 20% dengan leverage 5x (Effective leverage 1.0x).
   - Menghitung jarak likuidasi riil Bitcoin (-96%) dan proyeksi compounding modal awal.

8. **Audio FX Retro 8-Bit Synthesizer**:
   - Efek suara chiptune arcade yang disintesis langsung via Web Audio API browser (klik tombol, select algo, dan dispatch sinyal baru), lengkap dengan tombol mute di header.

9. **Portfolio dan trading Hyperliquid**:
   - Login dengan wallet (atau email, hanya untuk melihat), pilih testnet atau mainnet, lihat equity, posisi, order, dan kalender PnL harian.
   - Order manual (market/limit), TP/SL, dan tutup posisi.
   - Automation per algo dengan budget USDC tetap atau persentase dari equity yang tersedia, plus leverage.

10. **Dashboard Altseason**:
    - Peringatan dini rotasi BTC ke altcoin dengan status OFF / WATCH / CONFIRM / HOLD, kondisi hari ini, dan riwayat sinyal sejak 2017.

11. **Aplikasi HP dan notifikasi**:
    - Bisa dipasang di Android, iPhone, dan desktop, dengan push notification untuk sinyal algo, order testnet dan live, serta perubahan Altseason.
    - Tiap wallet memilih jenis notifikasi dan algo yang dipantau.
    - Widget iPhone untuk Home Screen dan Lock Screen lewat Scriptable.

12. **Markets dan Screener**:
    - Markets: chart semua pair crypto USDT spot Binance, tanpa stablecoin dan saham ter-tokenisasi (candle, volume, RSI, MA; 30M sampai 1W) dengan pencarian, favorit, dan harga live.
    - Alat gambar di chart Markets: trend line, ray, garis horizontal/vertikal, kotak, Fibonacci retracement, dan ukur; dengan magnet ke OHLC, undo/redo, kunci, sembunyikan, serta pilihan warna dan jenis garis. Di HP, buka lewat tombol **Draw**. Gambar tersimpan per akun dan per coin (maksimal 100 per coin, 2.000 per akun) di `wallet.db`, jadi sama di semua perangkat.
    - Algo di chart Markets: tombol **Algo** menempelkan satu algo ke chart coin apa pun (entry, exit, alasan exit, hasil per trade, dan level posisi yang terbuka). BTC dan ETH menampilkan trade resmi algo live; coin lain dihitung saat diminta dari candle Binance dengan aturan yang sama, diberi label "Preview, not tested", dan tidak disimpan. Chart diperbarui sendiri setiap candle algo selesai, selama halamannya terbuka. Pilihan algo tersimpan di akun dan berlaku untuk semua coin. Hanya tampilan: tidak memicu notifikasi, Automation, atau order.
    - Arahkan kursor ke candle (di HP: tekan dan tahan) untuk melihat perubahannya dalam persen dibanding penutupan candle sebelumnya.
    - Screener: tabel coin yang sama dengan perubahan hari ini (sejak 07.00 WIB / 00.00 UTC, sama dengan candle harian), volume, return 7 hari dibanding BTC, posisi harga terhadap EMA di lima timeframe (kolom Trend), dan RSI 14, plus filter gainers, losers, oversold, dan overbought. Klik coin untuk membuka chart-nya.
    - Filter Screener bisa disusun sendiri dan digabung dengan All (semua cocok) atau Any (salah satu cocok): harga di atas, di bawah, atau baru menembus EMA 25/50/111, RSI 14 di atas atau di bawah angka yang diketik, urutan EMA, dan return dibanding BTC. EMA dan RSI tersedia di 30M, 1H, 4H, 1D, dan 1W. Kombinasi filter bisa disimpan.
    - Favorit dan filter Screener yang disimpan menempel di akun (wallet atau email), jadi sama di semua perangkat. Syarat yang sedang disusun tetap di perangkat itu.
    - Market breadth: persentase coin di atas EMA per timeframe.
    - Setelah server start, data EMA terisi bertahap dalam beberapa menit; halaman menampilkan persentasenya.
    - Data publik Binance tanpa API key, hanya disimpan di memori. Algo dan trading tetap untuk BTC dan ETH saja.

---

## Pengembangan

Butuh Node.js 20.19+ atau 22.12+ (lihat `.nvmrc`). Jalankan backend di port 8080, lalu Vite di terminal lain:

```bash
source .venv/bin/activate && ./run.sh      # backend, http://localhost:8080
cd frontend && npm ci && npm run dev       # frontend dengan hot reload, http://localhost:5173
```

Keduanya hanya bisa dibuka dari komputer yang sama. `HOST=0.0.0.0 ./run.sh` membukanya ke jaringan tanpa HTTPS, jadi jangan dipakai di server publik.

Test dan build:

```bash
.venv/bin/pip install pytest
(cd backend && ../.venv/bin/python -m pytest -q)
(cd frontend && npm test && npm run build)
```

Commit juga isi `frontend/dist/` setelah build, karena server menyajikan folder itu langsung.

### Memperbarui snapshot data

Instalasi baru melanjutkan dari snapshot di `backend/data/`. Perbarui sesekali dari server yang berjalan terus, supaya start pertama tetap cepat:

```bash
cd backend && ../.venv/bin/python export_snapshot.py
```

Lalu commit `backend/data/`. Skrip ini hanya menyalin candle dan riwayat algo, tidak ada data wallet. Jangan mengubah `strategies*.json` secara manual: checksum-nya tidak akan cocok lagi, dan posisi terbuka di dalamnya diabaikan.

### Struktur

```
backend/
├── main.py                  # Aplikasi FastAPI: API, WebSocket, frontend statis
├── live_signal_engine.py    # Aturan semua algo dan sinyal live
├── signal_radar.py          # Signal Radar
├── binance_ws.py            # Harga dan candle live dari Binance
├── wallet_api.py            # Login wallet dan agent wallet
├── security.py              # Rate limit, batas ukuran request, akses admin, CSP
├── executor.py              # Automation: sinyal menjadi order Hyperliquid
├── order_api.py, position_api.py   # Trading manual
├── export_snapshot.py       # Perbarui data bawaan repo dari server
├── email_login.py           # Login dengan kode lewat email
├── mailer.py                # Kirim email (SMTP)
├── market_prefs.py          # Favorit dan filter Screener per akun
├── market_drawings.py       # Gambar di chart Markets per akun dan coin
├── algo_preview.py          # Algo di chart coin apa pun (dihitung saat diminta, tidak disimpan)
├── manage_email.py          # Atur mail server
├── manage_plans.py          # Atur paket Pro
├── altseason/               # Pipeline data Altseason
├── data/                    # Candle, katalog algo, dan snapshot bawaan
└── runtime/                 # Data milik server (tidak ikut git)
frontend/
├── src/                     # React + Tailwind
└── dist/                    # Hasil build yang disajikan backend
ops/                         # Template systemd dan cron
research/                    # Skrip dan hasil riset
```

---

## API

| Endpoint | Keterangan |
|---|---|
| `GET /api/status` | Status sistem, koneksi Binance, harga terkini |
| `GET /api/ticker` | Ticker 24 jam |
| `GET /api/klines?timeframe=4h&limit=1000` | Candle OHLCV dan moving average (`30m`, `1h`, `4h`, `1d`, `1w`) |
| `GET /api/strategies` | Daftar algo |
| `GET /api/strategies/{id}` | Detail algo, statistik, dan trade log |
| `GET /api/signals/live` | Sinyal aktif |
| `GET /api/signals/radar` | Jarak tiap algo ke entry dan exit |
| `GET /api/altseason` | Data dashboard Altseason |
| `GET /api/landing/summary` | Rekam jejak algo dibanding buy & hold untuk landing page |
| `GET /api/landing/now` | Kondisi pasar ringkas untuk landing page (setup dekat entry, posisi, coin di atas EMA 50, status Altseason) |
| `/api/wallet/*` | Login, portfolio, order, posisi, automation, dan notifikasi (perlu sesi wallet) |
| `WS /ws` | Harga, candle, dan sinyal real-time |

Daftar lengkap ada di `/docs` jika server dijalankan dengan `QUENTRA_API_DOCS=1`. Tiap IP dibatasi 600 permintaan baca dan 120 permintaan tulis per menit.
