# 🕹️ Quentra — Algorithmic Crypto Trade Platform & Pixel Trading Floor

Platform trading kuantitatif dan visualisasi sinyal Bitcoin (**BTCUSDT**) yang menggabungkan estetika **Pixel-Art 16-Bit Isometric Trading Floor** (sesuai spesifikasi [`Design.md`](file:///home/ubuntu/QuietAlgo/Design.md)) dengan arsitektur algoritma trading Smart Money Concepts (SMC), Multi-Timeframe (MTF) momentum, dan tren makro siklus Bitcoin dari data historis Binance 2020–2026.

---

## 🌟 Fitur Utama Platform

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

4. **Katalog 11 Algoritma Trading (Long & Short, BTCUSDT & ETHUSDT)**:
   - **Long Strategies**:
     1. **Aurelis (`pippo-30m-alpha`)**: Breakout 30M 36-bar dengan filter 4H SMA 111 & 1H EMA 50; stop dikunci ke breakeven (+0.2%) setelah +3%, exit saat structural floor 96-bar (48 jam) jebol, hard stop 5%, target +75%.
     2. **Novera (`pippo-30m-new-gen`)**: MA-squeeze 30M (MA25/MA50 spread < 0.15%, ATR < 1%) dengan regime 1H dan 4H MA111; force close 0.5% di bawah kedua MA, stop 2%, target +20%.
     3. **Kairon (`pippo-30m-grd`)**: Varian MA-squeeze Novera tanpa filter 4H (hanya regime 1H).
     4. **Elaris (`pippo-1h-enhanced`)**: SMC 1H, breakout 16-bar dengan filter 4H SMA 111, exit structural floor 48-bar, hard stop 8%, breakeven lock di +5%, target +75%.
     5. **Tessara (`pippo-30m-scalp`)**: Aturan entry Aurelis; ambil 30% posisi di +4% lalu kunci stop ke breakeven, 70% sisanya jalan sampai +75% atau structural exit.
     6. **Mavora (`pure-macro-weekly-ma55`)**: Regime siklus mingguan. BTC: LONG saat weekly close >= MA55, SHORT di bawahnya. ETH: long-only (cash di bawah MA55).
     7. **Orvane (`pippo-4h-original`)**: SMC klasik Pine Script v5 di 4H, entry 5-bar BOS di atas SMA 111, exit bearish CHoCH, hard stop 15%, target +75%.
     8. **Orvane VT (`pippo-4h-original-vt`)**: Sinyal identik Orvane; ukuran posisi saat entry = min(1, 40% / volatilitas tahunan 30 hari) untuk drawdown lebih dangkal.
     9. **B48 Runner (`b48-1h-breakout-runner`, BTC saja)**: Close 1H menembus high tertinggi 48 jam sebelumnya (Donchian, crossing) dengan regime 4H SMA 111 & 1H EMA 50 dan filter momentum 30 hari ≥ −10%. Ukuran posisi = min(1, 55% / volatilitas 30 hari), tanpa leverage. Normal: stop 5%, breakeven di +2,5%, exit saat close 1H menembus low 168 jam. Strong (daily ≥ SMA200 & return 90 hari > 20%): stop 15%, exit saat daily close < SMA50. Tanpa take profit. Aturan lengkap: `cursor-btc/docs/b48_rules.md`.
   - **Short Strategies** (aktif hanya saat weekly close < MA55):
     1. **Noxara (`pippo-30m-short-v2-a`)**: Breakdown 32-bar + filter 4H < SMA 111, fast breakeven 1.5%, TP 12%, hard stop 5%.
     2. **Velora (`pippo-30m-short-v2-b`)**: Entry 28-bar lebih cepat, fast breakeven 2.5%, TP 20%, hard stop 5%.
     3. **Sorevia (`pippo-30m-short-v2-c`)**: Exit struktural cepat 16-bar + filter 4H, fast breakeven 2.5%, TP 50%, hard stop 6%.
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

---

## 📁 Struktur Proyek

```
/home/ubuntu/QuietAlgo/
├── backend/
│   ├── main.py              # FastAPI app (REST APIs + WebSocket /ws + Static frontend hosting)
│   ├── binance_ws.py        # Klien Binance WebSocket dengan auto-reconnect & broadcast
│   ├── pixel_floor.py       # Engine state Pixel Trading Floor (agen, dialog, tiket sinyal)
│   ├── generate_data.py     # Script ekstraksi data dari /home/ubuntu/BTC-analysis
│   └── data/
│       ├── klines_cache.json    # Candlestick 30m, 1h, 4h, 1d, 1w teroptimasi
│       ├── strategies.json      # Katalog lengkap 8 strategi, metrik, parameter & trade log
│       └── BTCUSDT_1d.parquet   # Dataset harian hasil resample
├── frontend/
│   ├── index.html           # Font pixel Press Start 2P & JetBrains Mono
│   ├── package.json
│   ├── vite.config.js       # Proxy API & WebSocket ke backend
│   ├── tailwind.config.js   # Konfigurasi palet warna Design.md & border pixel
│   └── src/
│       ├── App.jsx          # Komponen utama platform
│       ├── index.css        # Efek pixelated, CRT scanlines & styling arcade
│       ├── components/
│       │   ├── Header.jsx             # Ticker BTC live, Binance WS status, session
│       │   ├── PixelTradingFloor.jsx  # Ruang kantor 16-bit dengan animasi agen
│       │   ├── SignalTicket.jsx       # Kartu tiket sinyal retro arcade
│       │   ├── TradingChart.jsx       # Chart TradingView (30m/1h/4h/1D/1W) + Trade Markers
│       │   ├── AlgoExplorer.jsx       # Explorer strategi, filter preferensi & tabel matrix
│       │   ├── StrategyDetail.jsx     # Modal parameter, YoY stats, dan trade log
│       │   ├── AgentDrawer.jsx        # Drawer log analisis agent
│       │   └── RiskCalculator.jsx     # Kalkulator leverage & jarak likuidasi
│       └── utils/
│           └── formatters.js          # Format mata uang & Web Audio API synthesizer 8-bit
├── run.sh                   # Script peluncur satu pintu
├── Design.md                # Spesifikasi acuan desain pixel trading floor
└── README.md                # Dokumentasi platform
```

---

## 🚀 Cara Menjalankan Platform

### 1. Menjalankan Satu Pintu (Produksi / Dev Langsung)
Cukup jalankan script peluncur utama:
```bash
cd /home/ubuntu/QuietAlgo
./run.sh
```
Platform akan aktif pada **`http://localhost:8080`** (atau port server Anda), menyajikan frontend React, koneksi Binance WebSocket live, dan API endpoint sekaligus!

### 2. Mode Pengembangan Frontend (Vite HMR)
Jika Anda ingin mengembangkan UI frontend dengan Hot Module Reloading:
```bash
cd /home/ubuntu/QuietAlgo/frontend
npm run dev
```
Aplikasi frontend akan aktif di `http://localhost:5173` dengan proxy otomatis ke backend di port 8080.

---

## 📡 REST & WebSocket Endpoints

| Endpoint | Tipe | Keterangan |
|---|---|---|
| `/` | `GET` | Antarmuka web frontend Quentra |
| `/api/status` | `GET` | Status sistem, status Binance WS, harga BTC terkini |
| `/api/ticker` | `GET` | Data ticker BTCUSDT (harga, high 24h, low 24h, volume, % change) |
| `/api/klines?timeframe=30m\|1h\|4h\|1d\|1w&limit=1000` | `GET` | Candlestick OHLCV dengan Moving Averages (MA8, 25, 50, 55, 111) |
| `/api/strategies` | `GET` | Daftar ringkas 8 strategi trading |
| `/api/strategies/{id}` | `GET` | Detail lengkap strategi, parameter, statistik YoY, dan riwayat trade |
| `/api/floor` | `GET` | State ruang Pixel Trading Floor (agen, status, sesi pasar) |
| `/api/floor/select-agent?agent_id=...` | `POST` | Memilih agent aktif & menyalakan lampu meja cyan |
| `/api/floor/simulate-signal?strategy_id=...` | `POST` | Memicu simulasi broadcast sinyal baru ke seluruh klien |
| `/ws` | `WebSocket` | WebSocket stream real-time untuk tick harga, kline, dan alert sinyal |
