#!/bin/bash
# Jalankan BTC Whale Alert
cd "$(dirname "$0")"
python3 whale_alert.py "$@"
