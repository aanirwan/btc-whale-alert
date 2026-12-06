# 🐋 BTC Whale Alert

Pantau transaksi besar Bitcoin (whale alert) dari terminal dan browser — ala Whale Alert, tapi gratis dan tanpa API key.

Alat ini memeriksa mempool Bitcoin setiap 30 detik. Kalau ada transaksi di atas ambang batas (default **100 BTC**), alat ini akan:

- 📣 Menampilkan alert di terminal
- 💾 Menyimpannya ke `alerts.jsonl`
- 🖥️ Memperbarui `dashboard.html` (buka di browser, refresh otomatis)
- ✈️ Mengirim ke Telegram (opsional, kalau bot sudah diatur)

## Dashboard publik (tanpa install apa pun)

Buka langsung di browser, data live dari API publik:

**https://aanirwan.github.io/btc-whale-alert/**

Dashboard ini file HTML murni — datanya diambil langsung dari browser kamu ke blockchain.info / mempool.space setiap 15 detik, jadi tidak butuh server. Bisa ganti ambang tampilannya (10 / 50 / 100 / 500 BTC).

## Yang dipantau

| Hal | Sumber |
| --- | --- |
| Transaksi besar (whale) | mempool.space / blockchain.info |
| Harga BTC (USD) | mempool.space / blockchain.info |
| Tinggi blok terbaru | mempool.space / blockchain.info |
| Jumlah transaksi di mempool | mempool.space / blockchain.info |
| Perkiraan fee (sat/vB) | mempool.space |

Dua sumber data dipakai dengan sistem fallback otomatis. Transaksi diambil dari `blockchain.info` dulu (100 transaksi per cek, paling banyak peluang ketemu whale), fallback ke `mempool.space` (10 transaksi per cek). Harga dan fee diambil dari `mempool.space` dulu, fallback ke `blockchain.info`. Keduanya gratis dan tidak butuh API key.

## Cara pakai

Butuh **Python 3.9+** saja, tanpa install apa pun.

```bash
# Jalan terus, cek tiap 30 detik
python3 whale_alert.py

# Cek sekali saja lalu berhenti (buat ngetes)
python3 whale_alert.py --once

# Cek sekali, ambang 10 BTC (biar gampang lihat alert)
python3 whale_alert.py --once --threshold 10

# Paksa pakai sumber data tertentu
python3 whale_alert.py --source blockchaininfo
```

Di Windows, klik dua kali `run.bat`. Di Linux/Mac, jalankan `./run.sh`.

Selagi alat jalan, buka file `dashboard.html` di browser untuk melihat dashboard.

## Pengaturan

Edit `config.json`:

| Pengaturan | Arti | Default |
| --- | --- | --- |
| `threshold_btc` | Alert kalau transaksi ≥ sekian BTC | `100` |
| `poll_interval_sec` | Jeda antar pengecekan (detik) | `30` |
| `max_alerts` | Jumlah alert di dashboard | `50` |

## Label alamat (exchange)

Secara default semua alamat tampil sebagai **Unknown Wallet**. Supaya alamat exchange ketahuan (misalnya "Binance Hot Wallet"), tambahkan alamatnya ke `known_addresses.json`:

```json
{
  "bc1q...alamat-asli...": "Binance Hot Wallet"
}
```

Alamat exchange bisa dicari di cuitan [Whale Alert](https://x.com/whale_alert) atau [Arkham](https://platform.arkhamintelligence.com/). Jangan asal tebak alamat — alamat yang salah bikin labelnya salah.

## Notifikasi Telegram (opsional)

1. Buat bot lewat [@BotFather](https://t.me/BotFather) di Telegram, simpan tokennya.
2. Kirim satu pesan ke bot itu, lalu buka `https://api.telegram.org/bot<TOKEN>/getUpdates` untuk melihat `chat_id` kamu.
3. Jalankan alatnya dengan:

```bash
export TELEGRAM_BOT_TOKEN="123456:ABC..."
export TELEGRAM_CHAT_ID="123456789"
python3 whale_alert.py
```

Jangan pernah menulis token di file atau di-commit ke GitHub.

## File-file

| File | Fungsi |
| --- | --- |
| `whale_alert.py` | Program utama |
| `config.json` | Pengaturan ambang, interval, dll |
| `known_addresses.json` | Daftar alamat berlabel |
| `dashboard.html` | Dashboard (dibuat otomatis saat program jalan) |
| `alerts.jsonl` | Log semua alert (satu alert per baris) |
| `seen_txids.json` | Daftar transaksi yang sudah pernah di-alert |

## Catatan jujur

- Alat ini mendeteksi **transaksi besar dari sampel transaksi terbaru** di API publik (100 transaksi per cek), bukan semua transaksi di jaringan. Whale bisa saja lolos kalau tidak masuk sampel — Whale Alert asli memakai full node + infrastruktur sendiri, alat gratis ini tidak.
- Transaksi besar bisa jadi pindah antar wallet sendiri, bukan aksi jual.
- Label exchange hanya sebagus daftar di `known_addresses.json`. Whale Alert asli punya database label sendiri yang tidak gratis.
- Bukan saran investasi. Jangan ambil keputusan trading hanya dari satu alert.

## Lisensi

MIT — bebas dipakai, diubah, dan dibagikan.
