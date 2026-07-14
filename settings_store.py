"""
settings_store.py
==================
Modul terpisah untuk menyimpan pengaturan aplikasi (saat ini baru
"interval auto-refresh halaman") ke settings.json, supaya pilihan
pengguna tetap tersimpan walau aplikasi di-restart.
"""

import json
import os
import threading

SETTINGS_FILE = "settings.json"
_lock = threading.Lock()

DEFAULT_SETTINGS = {
    "refresh_interval_minutes": 5
}

# beberapa pilihan cepat yang ditampilkan sebagai saran di halaman
# (bukan batasan lagi -- pengguna tetap bisa memasukkan angka bebas)
SUGGESTED_INTERVALS = [1, 5, 15, 30, 60]

# batas bawah & atas interval auto-refresh yang boleh disimpan (dalam menit)
MIN_INTERVAL_MINUTES = 1
MAX_INTERVAL_MINUTES = 1440  # 24 jam


def load_settings():
    if not os.path.exists(SETTINGS_FILE):
        return dict(DEFAULT_SETTINGS)

    try:
        with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        merged = dict(DEFAULT_SETTINGS)
        merged.update(data)
        return merged
    except Exception:
        return dict(DEFAULT_SETTINGS)


def save_settings(settings):
    with _lock:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(settings, f, indent=2, ensure_ascii=False)


def get_refresh_interval_minutes():
    settings = load_settings()
    value = settings.get("refresh_interval_minutes", 5)
    try:
        value = float(value)
    except (TypeError, ValueError):
        return 5
    if MIN_INTERVAL_MINUTES <= value <= MAX_INTERVAL_MINUTES:
        return value
    return 5


def set_refresh_interval_minutes(minutes):
    """
    Ubah interval refresh ke nilai bebas (dalam menit, boleh desimal
    misalnya 0.5 untuk 30 detik). Mengembalikan (sukses: bool, pesan: str).
    """
    try:
        minutes = float(minutes)
    except (TypeError, ValueError):
        return False, "Interval harus berupa angka."

    if not (MIN_INTERVAL_MINUTES <= minutes <= MAX_INTERVAL_MINUTES):
        return False, f"Interval harus antara {MIN_INTERVAL_MINUTES} dan {MAX_INTERVAL_MINUTES} menit."

    settings = load_settings()
    # simpan sebagai int kalau bulat, supaya rapi di JSON
    settings["refresh_interval_minutes"] = int(minutes) if minutes == int(minutes) else minutes
    save_settings(settings)
    return True, f"Interval refresh berhasil diubah menjadi {settings['refresh_interval_minutes']} menit."