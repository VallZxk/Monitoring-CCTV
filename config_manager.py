"""
config_manager.py
==================
Modul terpisah untuk mengelola daftar kamera di config.json:
- baca daftar kamera
- tambah kamera baru
- hapus kamera

File ini TIDAK bergantung ke Flask, supaya bisa dipakai baik oleh
dashboard.py, camera_routes.py, maupun monitor.py.

Penting: load_config() SELALU membaca ulang file dari disk (bukan
di-cache di memori) supaya begitu ada kamera baru ditambah lewat
halaman web, dashboard & monitor otomatis melihat perubahan itu
tanpa perlu di-restart.
"""

import json
import os
import threading

CONFIG_FILE = "config.json"
_lock = threading.RLock()  # RLock supaya aman saat dikunci berulang oleh thread yang sama


def load_config():
    """
    Baca ulang config.json dari disk. Mengembalikan list kamera.

    Setiap kamera dijamin punya key "enabled" (default True) supaya
    kamera lama (dari config.json sebelum fitur enable/disable ada)
    tetap dianggap aktif tanpa perlu migrasi manual.
    """
    if not os.path.exists(CONFIG_FILE):
        return []

    with open(CONFIG_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    cameras = data["camera"] if isinstance(data, dict) and "camera" in data else data

    for cam in cameras:
        if "enabled" not in cam:
            cam["enabled"] = True

    return cameras


def load_enabled_config():
    """
    Sama seperti load_config(), tapi hanya mengembalikan kamera yang
    berstatus aktif (enabled). Dipakai oleh monitor.py & snapshot worker
    supaya kamera yang di-nonaktifkan tidak ikut dicek/di-snapshot.
    """
    return [c for c in load_config() if c.get("enabled", True)]


def save_config(camera_list):
    """
    Simpan ulang seluruh daftar kamera ke config.json.
    """
    with _lock:
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump({"camera": camera_list}, f, indent=2, ensure_ascii=False)


def list_regions():
    """
    Ambil daftar wilayah unik yang sudah ada (untuk dropdown/autocomplete
    di form tambah kamera).
    """
    cameras = load_config()
    return sorted(set(c.get("region", "Lainnya") for c in cameras))


def add_camera(name, region, url):
    """
    Tambah kamera baru. Mengembalikan (sukses: bool, pesan: str).
    """
    name = (name or "").strip()
    region = (region or "").strip() or "Lainnya"
    url = (url or "").strip()

    if not name or not url:
        return False, "Nama kamera dan URL wajib diisi."

    with _lock:
        cameras = load_config()

        if any(c["name"].lower() == name.lower() for c in cameras):
            return False, f"Kamera dengan nama '{name}' sudah ada, gunakan nama lain."

        cameras.append({"name": name, "region": region, "url": url, "enabled": True})
        save_config(cameras)

    return True, f"Kamera '{name}' berhasil ditambahkan ke wilayah '{region}'."


def delete_camera(name):
    """
    Hapus kamera berdasarkan nama. Mengembalikan (sukses: bool, pesan: str).
    """
    with _lock:
        cameras = load_config()
        new_cameras = [c for c in cameras if c["name"] != name]

        if len(new_cameras) == len(cameras):
            return False, f"Kamera '{name}' tidak ditemukan."

        save_config(new_cameras)

    return True, f"Kamera '{name}' berhasil dihapus."


def set_camera_enabled(name, enabled):
    """
    Aktifkan / nonaktifkan kamera tanpa menghapusnya dari config.
    Kamera yang dinonaktifkan tidak akan dicek oleh monitor.py maupun
    di-snapshot oleh dashboard.py, tapi tetap muncul di halaman
    "Kelola Kamera" dan Dashboard (ditandai NONAKTIF).

    Mengembalikan (sukses: bool, pesan: str).
    """
    with _lock:
        cameras = load_config()
        found = False

        for cam in cameras:
            if cam["name"] == name:
                cam["enabled"] = bool(enabled)
                found = True
                break

        if not found:
            return False, f"Kamera '{name}' tidak ditemukan."

        save_config(cameras)

    status_text = "diaktifkan" if enabled else "dinonaktifkan"
    return True, f"Kamera '{name}' berhasil {status_text}."


def toggle_camera(name):
    """
    Balik status enabled/disabled kamera saat ini. Mengembalikan
    (sukses: bool, pesan: str).
    """
    cameras = load_config()
    cam = next((c for c in cameras if c["name"] == name), None)

    if cam is None:
        return False, f"Kamera '{name}' tidak ditemukan."

    return set_camera_enabled(name, not cam.get("enabled", True))