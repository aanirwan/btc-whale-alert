#!/usr/bin/env python3
"""
BTC Whale Alert — pantau transaksi besar Bitcoin, ala Whale Alert.

Cara kerja:
  1. Ambil transaksi yang belum dikonfirmasi (mempool) dari API publik gratis.
  2. Saring yang nilainya di atas ambang batas (default 100 BTC).
  3. Tampilkan sebagai alert di terminal, simpan ke alerts.jsonl,
     dan buat dashboard HTML (dashboard.html) yang bisa dibuka di browser.
  4. Opsional: kirim alert ke Telegram (isi TELEGRAM_BOT_TOKEN dan
     TELEGRAM_CHAT_ID di environment, jangan pernah tulis token di file).

Sumber data (otomatis fallback kalau yang satu gagal):
  - mempool.space  (utama, data paling lengkap)
  - blockchain.info (cadangan)
  Keduanya gratis dan TIDAK butuh API key.

Pakai:
  python3 whale_alert.py                 # jalan terus, cek tiap 30 detik
  python3 whale_alert.py --once          # cek sekali saja lalu berhenti
  python3 whale_alert.py --once --threshold 10   # cek sekali, ambang 10 BTC
  python3 whale_alert.py --source blockchaininfo # paksa pakai blockchain.info

Butuh: Python 3.9+ saja, tanpa install apa pun (hanya standard library).
"""

import argparse
import html
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

VERSION = "1.0.0"
WIB = timezone(timedelta(hours=7))  # zona waktu Indonesia Barat
MEMPOOL_API = "https://mempool.space/api"
BLOCKCHAIN_API = "https://blockchain.info"
SATOSHI = 100_000_000

# ---------------------------------------------------------------------------
# Konfigurasi
# ---------------------------------------------------------------------------
DEFAULT_CONFIG = {
    "threshold_btc": 100,          # alert kalau transaksi >= sekian BTC
    "poll_interval_sec": 30,       # jeda antar pengecekan (detik)
    "max_alerts": 50,              # jumlah alert yang disimpan di dashboard
    "alerts_file": "alerts.jsonl", # file log alert (satu alert per baris)
    "seen_file": "seen_txids.json",# file txid yang sudah pernah di-alert
    "dashboard_file": "dashboard.html",
    "known_addresses_file": "known_addresses.json",
}


def load_config():
    """Baca config.json kalau ada, kalau tidak pakai default."""
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists("config.json"):
        try:
            with open("config.json", "r", encoding="utf-8") as f:
                cfg.update(json.load(f))
        except Exception as e:  # noqa: BLE001 - config rusak = pakai default
            print(f"[!] config.json tidak bisa dibaca ({e}), pakai default.")
    return cfg


def load_known_addresses(path):
    """Baca daftar alamat yang dikenal (exchange dkk). Kunci '_' diabaikan."""
    known = {}
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            known = {k: v for k, v in data.items() if not k.startswith("_")}
        except Exception as e:  # noqa: BLE001
            print(f"[!] {path} tidak bisa dibaca ({e}), label dimatikan.")
    return known


def label_address(addr, known):
    """Beri label pada alamat, kalau tidak dikenal ya 'Unknown Wallet'."""
    if not addr:
        return "Unknown Wallet"
    return known.get(addr, "Unknown Wallet")


# ---------------------------------------------------------------------------
# HTTP helper
# ---------------------------------------------------------------------------
def http_get_json(url, timeout=15):
    """GET sebuah URL dan kembalikan JSON-nya. Error -> raise."""
    req = urllib.request.Request(url, headers={"User-Agent": f"btc-whale-alert/{VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_get_text(url, timeout=15):
    """GET sebuah URL dan kembalikan teks mentahnya."""
    req = urllib.request.Request(url, headers={"User-Agent": f"btc-whale-alert/{VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8").strip()


# ---------------------------------------------------------------------------
# Sumber data: mempool.space
# ---------------------------------------------------------------------------
def mempool_recent_txs():
    """Transaksi terbaru di mempool. Return: list dict {txid, btc, fee_btc}."""
    data = http_get_json(f"{MEMPOOL_API}/mempool/recent")
    out = []
    for tx in data:
        value_sat = tx.get("value", 0) or 0
        out.append({
            "txid": tx.get("txid", ""),
            "btc": value_sat / SATOSHI,
            "fee_btc": (tx.get("fee", 0) or 0) / SATOSHI,
        })
    return out


def mempool_tx_detail(txid):
    """Detail satu transaksi: alamat pengirim & penerima + nilai tiap output."""
    tx = http_get_json(f"{MEMPOOL_API}/tx/{txid}")
    from_addr = ""
    for vin in tx.get("vin", []):
        prev = vin.get("prevout") or {}
        if prev.get("scriptpubkey_address"):
            from_addr = prev["scriptpubkey_address"]
            break
    outs = []
    for vout in tx.get("vout", []):
        addr = vout.get("scriptpubkey_address", "")
        outs.append({"addr": addr, "btc": (vout.get("value", 0) or 0) / SATOSHI})
    total_btc = sum(o["btc"] for o in outs)
    return {"from": from_addr, "outs": outs, "total_btc": total_btc}


def mempool_price_usd():
    """Harga BTC dalam USD."""
    data = http_get_json(f"{MEMPOOL_API}/v1/prices")
    return float(data.get("USD", 0) or 0)


def mempool_stats():
    """Statistik jaringan: tinggi blok, jumlah tx di mempool, fee rekomendasi."""
    stats = {}
    try:
        height = http_get_text(f"{MEMPOOL_API}/blocks/tip/height")
        stats["block_height"] = int(height)
    except Exception:  # noqa: BLE001
        stats["block_height"] = None
    try:
        mp = http_get_json(f"{MEMPOOL_API}/mempool")
        stats["mempool_tx_count"] = mp.get("count")
        stats["mempool_vsize_mb"] = round((mp.get("vsize", 0) or 0) / 1_000_000, 2)
    except Exception:  # noqa: BLE001
        stats["mempool_tx_count"] = None
        stats["mempool_vsize_mb"] = None
    try:
        fees = http_get_json(f"{MEMPOOL_API}/v1/fees/recommended")
        stats["fee_fast_sat_vb"] = fees.get("fastestFee")
        stats["fee_hour_sat_vb"] = fees.get("hourFee")
    except Exception:  # noqa: BLE001
        stats["fee_fast_sat_vb"] = None
        stats["fee_hour_sat_vb"] = None
    return stats


# ---------------------------------------------------------------------------
# Sumber data: blockchain.info (cadangan)
# ---------------------------------------------------------------------------
def blockchain_unconfirmed_txs():
    """Transaksi yang belum dikonfirmasi. Return: list dict lengkap."""
    data = http_get_json(f"{BLOCKCHAIN_API}/unconfirmed-transactions?format=json")
    out = []
    for tx in data.get("txs", []):
        ins = tx.get("inputs", [])
        from_addr = ""
        if ins:
            prev = (ins[0] or {}).get("prev_out") or {}
            from_addr = prev.get("addr", "")
        outs = []
        for o in tx.get("out", []):
            outs.append({"addr": o.get("addr", ""), "btc": (o.get("value", 0) or 0) / SATOSHI})
        total_btc = sum(o["btc"] for o in outs)
        out.append({
            "txid": tx.get("hash", ""),
            "btc": total_btc,
            "fee_btc": (tx.get("fee", 0) or 0) / SATOSHI,
            "from": from_addr,
            "outs": outs,
            "total_btc": total_btc,
        })
    return out


def blockchain_price_usd():
    """Harga BTC dalam USD."""
    data = http_get_json(f"{BLOCKCHAIN_API}/ticker")
    return float((data.get("USD") or {}).get("last", 0) or 0)


def blockchain_stats():
    """Statistik jaringan versi blockchain.info."""
    stats = {"block_height": None, "mempool_tx_count": None,
             "mempool_vsize_mb": None, "fee_fast_sat_vb": None,
             "fee_hour_sat_vb": None}
    try:
        stats["block_height"] = int(http_get_text(f"{BLOCKCHAIN_API}/q/getblockcount"))
    except Exception:  # noqa: BLE001
        pass
    try:
        stats["mempool_tx_count"] = int(http_get_text(f"{BLOCKCHAIN_API}/q/unconfirmedcount"))
    except Exception:  # noqa: BLE001
        pass
    return stats


# ---------------------------------------------------------------------------
# Telegram (opsional)
# ---------------------------------------------------------------------------
def send_telegram(text):
    """Kirim pesan ke Telegram kalau token & chat id diisi di environment.

    Cara isi (jangan tulis token di file!):
      export TELEGRAM_BOT_TOKEN="123456:ABC..."
      export TELEGRAM_CHAT_ID="123456789"
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        return
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = json.dumps({"chat_id": chat_id, "text": text}).encode("utf-8")
    req = urllib.request.Request(url, data=payload,
                                 headers={"Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=10)
    except Exception as e:  # noqa: BLE001 - gagal kirim = lanjut saja
        print(f"[!] Gagal kirim Telegram: {e}")


# ---------------------------------------------------------------------------
# Penyimpanan alert & dashboard
# ---------------------------------------------------------------------------
def load_seen(path):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return set(json.load(f))
        except Exception:  # noqa: BLE001
            return set()
    return set()


def save_seen(path, seen):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(sorted(seen)[-5000:], f)
    except Exception as e:  # noqa: BLE001
        print(f"[!] Gagal simpan {path}: {e}")


def append_alert(path, alert):
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(alert, ensure_ascii=False) + "\n")
    except Exception as e:  # noqa: BLE001
        print(f"[!] Gagal simpan alert: {e}")


def load_recent_alerts(path, limit):
    alerts = []
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line:
                        alerts.append(json.loads(line))
        except Exception:  # noqa: BLE001
            alerts = []
    return alerts[-limit:]


def fmt_btc(btc):
    return f"{btc:,.2f}".rstrip("0").rstrip(".")


def fmt_usd(usd):
    return f"${usd:,.0f}"


def fmt_fee_btc(fee_btc):
    """Format fee: kecil tampil dalam satoshi, besar dalam BTC."""
    if fee_btc >= 0.001:
        return f"{fee_btc:.8f}".rstrip("0").rstrip(".") + " BTC"
    return f"{fee_btc * SATOSHI:,.0f} sat"


def fmt_time(ts):
    dt = datetime.fromtimestamp(ts, tz=WIB)
    return dt.strftime("%d %b %Y %H:%M:%S WIB")


def write_dashboard(path, price_usd, stats, alerts, threshold, source):
    """Buat ulang dashboard.html dari alert terakhir + statistik jaringan."""
    rows = ""
    for a in reversed(alerts):
        rows += (
            f"<tr><td>{html.escape(a.get('time_str', ''))}</td>"
            f"<td><b>{html.escape(fmt_btc(a.get('btc', 0)))} BTC</b><br>"
            f"<span class='usd'>{html.escape(fmt_usd(a.get('usd', 0)))}</span></td>"
            f"<td>{html.escape(a.get('from_label', ''))}<br>"
            f"<code>{html.escape((a.get('from_addr') or '')[:18])}...</code></td>"
            f"<td>{html.escape(a.get('to_label', ''))}<br>"
            f"<code>{html.escape((a.get('to_addr') or '')[:18])}...</code></td>"
            f"<td><a href='https://mempool.space/tx/{html.escape(a.get('txid', ''))}' "
            f"target='_blank'>{html.escape((a.get('txid') or '')[:12])}...</a></td></tr>"
        )
    if not rows:
        rows = ("<tr><td colspan='5' style='text-align:center'>"
                "Belum ada whale terdeteksi. Biarkan alat ini jalan, "
                "alert akan muncul di sini.</td></tr>")

    def stat_row(label, value):
        return f"<div class='card'><div class='lbl'>{label}</div><div class='val'>{value}</div></div>"

    block_height = stats.get("block_height")
    mp_count = stats.get("mempool_tx_count")
    fee_fast = stats.get("fee_fast_sat_vb")
    price_str = fmt_usd(price_usd) if price_usd else "?"
    updated = datetime.now(tz=WIB).strftime("%d %b %Y %H:%M:%S WIB")

    page = f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta http-equiv="refresh" content="30">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>BTC Whale Alert</title>
<style>
  body {{ background:#0d1117; color:#e6edf3; font-family:Arial, sans-serif; margin:0; padding:20px; }}
  h1 {{ font-size:22px; }} h1 span {{ color:#f7931a; }}
  .grid {{ display:flex; flex-wrap:wrap; gap:10px; margin:16px 0; }}
  .card {{ background:#161b22; border:1px solid #30363d; border-radius:8px; padding:12px 16px; min-width:150px; }}
  .lbl {{ color:#8b949e; font-size:12px; }} .val {{ font-size:20px; font-weight:bold; margin-top:4px; }}
  table {{ width:100%; border-collapse:collapse; background:#161b22; }}
  th, td {{ border-bottom:1px solid #30363d; padding:10px; text-align:left; font-size:14px; vertical-align:top; }}
  th {{ color:#8b949e; }} a {{ color:#58a6ff; text-decoration:none; }}
  .usd {{ color:#8b949e; font-size:12px; }} code {{ color:#ffa657; }}
  .foot {{ color:#8b949e; font-size:12px; margin-top:16px; }}
</style>
</head>
<body>
<h1>🐋 <span>BTC</span> Whale Alert</h1>
<p>Transaksi besar Bitcoin (≥ {threshold} BTC) — sumber: {html.escape(source)} — update otomatis tiap 30 detik.</p>
<div class="grid">
  {stat_row("Harga BTC", price_str)}
  {stat_row("Tinggi Blok", block_height if block_height else "?")}
  {stat_row("Tx di Mempool", f"{mp_count:,}" if isinstance(mp_count, int) else "?")}
  {stat_row("Fee Cepat (sat/vB)", fee_fast if fee_fast is not None else "?")}
  {stat_row("Jumlah Whale", len(alerts))}
</div>
<table>
<tr><th>Waktu</th><th>Jumlah</th><th>Dari</th><th>Ke</th><th>TxID</th></tr>
{rows}
</table>
<p class="foot">Terakhir diperbarui: {updated} · Data: mempool.space / blockchain.info · Bukan saran investasi.</p>
</body>
</html>"""
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(page)
    except Exception as e:  # noqa: BLE001
        print(f"[!] Gagal tulis dashboard: {e}")


# ---------------------------------------------------------------------------
# Satu putaran pengecekan
# ---------------------------------------------------------------------------
def scan_once(cfg, known, seen, source_pref):
    """Satu kali cek mempool. Return (alerts_baru, price_usd, stats, source).

    Transaksi diambil dari blockchain.info dulu (100 tx per cek, paling
    banyak peluang ketemu whale), fallback ke mempool.space (10 tx per cek).
    Harga & statistik diambil dari mempool.space dulu, fallback blockchain.info.
    """
    # 1. Transaksi: blockchain.info dulu, fallback mempool.space.
    tx_order = ["blockchaininfo", "mempool"]
    if source_pref in tx_order:
        tx_order = [source_pref] + [s for s in tx_order if s != source_pref]
    txs = None
    used = None
    last_err = None
    for src in tx_order:
        try:
            txs = blockchain_unconfirmed_txs() if src == "blockchaininfo" else mempool_recent_txs()
            used = src
            break
        except Exception as e:  # noqa: BLE001 - coba sumber berikutnya
            last_err = e
            continue
    if txs is None:
        raise RuntimeError(f"Semua sumber transaksi gagal. Error terakhir: {last_err}")

    # 2. Harga: mempool.space dulu, fallback blockchain.info.
    price_usd = 0
    for fn in (mempool_price_usd, blockchain_price_usd):
        try:
            price_usd = fn()
            if price_usd:
                break
        except Exception:  # noqa: BLE001
            continue

    # 3. Statistik: mempool.space dulu, fallback blockchain.info.
    stats = {}
    for fn in (mempool_stats, blockchain_stats):
        try:
            stats = fn()
            if stats.get("block_height"):
                break
        except Exception:  # noqa: BLE001
            continue

    threshold = cfg["threshold_btc"]
    new_alerts = []
    for tx in txs:
        btc = tx.get("btc", 0) or 0
        if btc < threshold:
            continue
        txid = tx.get("txid", "")
        if not txid or txid in seen:
            continue
        seen.add(txid)

        # Lengkapi detail alamat (untuk mempool.space perlu request tambahan).
        from_addr = tx.get("from", "")
        outs = tx.get("outs") or []
        total_btc = tx.get("total_btc", btc) or btc
        if used == "mempool":
            try:
                detail = mempool_tx_detail(txid)
                from_addr = detail.get("from", "") or from_addr
                outs = detail.get("outs") or outs
                total_btc = detail.get("total_btc", total_btc) or total_btc
            except Exception as e:  # noqa: BLE001 - detail gagal, pakai data ringkas
                print(f"[!] Gagal ambil detail {txid[:12]}...: {e}")

        outs_sorted = sorted(outs, key=lambda o: o.get("btc", 0), reverse=True)
        to_addr = outs_sorted[0].get("addr", "") if outs_sorted else ""
        usd = total_btc * price_usd if price_usd else 0
        now = time.time()
        alert = {
            "txid": txid,
            "btc": round(total_btc, 4),
            "usd": round(usd, 2),
            "from_addr": from_addr,
            "from_label": label_address(from_addr, known),
            "to_addr": to_addr,
            "to_label": label_address(to_addr, known),
            "fee_btc": round(tx.get("fee_btc", 0) or 0, 8),
            "time": int(now),
            "time_str": fmt_time(now),
            "source": used,
        }
        new_alerts.append(alert)
    return new_alerts, price_usd, stats, used


def print_alert(alert):
    """Cetak satu alert ala Whale Alert ke terminal."""
    print("\n" + "=" * 64)
    print(f"🐋 WHALE ALERT — {fmt_btc(alert['btc'])} BTC ({fmt_usd(alert['usd'])})")
    print(f"   Dari : {alert['from_label']}  ({(alert['from_addr'] or '?')[:20]}...)")
    print(f"   Ke   : {alert['to_label']}  ({(alert['to_addr'] or '?')[:20]}...)")
    print(f"   Fee  : {fmt_fee_btc(alert['fee_btc'])}")
    print(f"   Waktu: {alert['time_str']}")
    print(f"   Tx   : https://mempool.space/tx/{alert['txid']}")
    print("=" * 64)


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    parser = argparse.ArgumentParser(description="BTC Whale Alert — pantau transaksi besar Bitcoin.")
    parser.add_argument("--once", action="store_true", help="cek sekali saja lalu berhenti")
    parser.add_argument("--threshold", type=float, default=None, help="ambang BTC (timpa config.json)")
    parser.add_argument("--interval", type=int, default=None, help="jeda antar cek dalam detik (timpa config.json)")
    parser.add_argument("--source", choices=["auto", "mempool", "blockchaininfo"], default="auto",
                        help="sumber data (default: auto = mempool dulu, fallback blockchain.info)")
    args = parser.parse_args()

    cfg = load_config()
    if args.threshold is not None:
        cfg["threshold_btc"] = args.threshold
    if args.interval is not None:
        cfg["poll_interval_sec"] = args.interval
    known = load_known_addresses(cfg["known_addresses_file"])
    seen = load_seen(cfg["seen_file"])
    source_pref = None if args.source == "auto" else args.source

    print(f"🐋 BTC Whale Alert v{VERSION}")
    print(f"   Ambang : >= {cfg['threshold_btc']} BTC")
    print(f"   Interval: {cfg['poll_interval_sec']} detik | Sumber: {args.source}")
    print(f"   Log     : {cfg['alerts_file']} | Dashboard: {cfg['dashboard_file']}")
    print("   Tekan Ctrl+C untuk berhenti.\n")

    try:
        while True:
            try:
                new_alerts, price_usd, stats, used = scan_once(cfg, known, seen, source_pref)
                now_str = datetime.now(tz=WIB).strftime("%H:%M:%S")
                if price_usd:
                    print(f"[{now_str}] Harga BTC {fmt_usd(price_usd)} | "
                          f"Blok {stats.get('block_height') or '?'} | "
                          f"Mempool {stats.get('mempool_tx_count') or '?'} tx | "
                          f"cek {len(new_alerts)} whale baru (sumber: {used})")
                for alert in new_alerts:
                    print_alert(alert)
                    append_alert(cfg["alerts_file"], alert)
                    send_telegram(
                        f"🐋 WHALE ALERT\n{fmt_btc(alert['btc'])} BTC ({fmt_usd(alert['usd'])})\n"
                        f"Dari: {alert['from_label']}\nKe: {alert['to_label']}\n"
                        f"https://mempool.space/tx/{alert['txid']}"
                    )
                save_seen(cfg["seen_file"], seen)
                recent = load_recent_alerts(cfg["alerts_file"], cfg["max_alerts"])
                write_dashboard(cfg["dashboard_file"], price_usd, stats, recent,
                                cfg["threshold_btc"], used)
            except Exception as e:  # noqa: BLE001 - jangan mati kalau satu putaran gagal
                print(f"[!] Putaran gagal: {e}")
            if args.once:
                break
            time.sleep(cfg["poll_interval_sec"])
    except KeyboardInterrupt:
        print("\nBerhenti. Sampai jumpa!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
