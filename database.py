import sqlite3
import threading
import time
from datetime import datetime, timedelta

DB_NAME = "monitor.db"

# =========================================
# PENGATURAN RETENSI DATA HISTORI
# =========================================
RETENTION_DAYS = 30            # simpan data log maksimal 30 hari
CLEANUP_INTERVAL = 24 * 60 * 60  # jalankan pengecekan cleanup tiap 24 jam

def init_db():
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()

    cur.execute("""
        CREATE TABLE IF NOT EXISTS log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            time TEXT,
            region TEXT,
            camera TEXT,
            connect_time REAL,
            fps REAL,
            status TEXT,
            reconnect INTEGER
        )
    """)

    conn.commit()
    conn.close()

def save(row):
    """
    row format:
    (time, region, camera, connect_time, fps, status, reconnect)
    """
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()

    cur.execute("""
        INSERT INTO log (time, region, camera, connect_time, fps, status, reconnect)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, row)

    conn.commit()
    conn.close()


def cleanup_old_logs(retention_days=RETENTION_DAYS):
    """
    Hapus baris log yang lebih tua dari `retention_days` hari.
    Dipanggil otomatis secara berkala oleh _cleanup_worker(),
    tapi bisa juga dipanggil manual kapan saja.
    """
    conn = sqlite3.connect(DB_NAME)
    cur = conn.cursor()

    cutoff = (datetime.now() - timedelta(days=retention_days)).strftime("%Y-%m-%d %H:%M:%S")

    try:
        cur.execute("DELETE FROM log WHERE time < ?", (cutoff,))
        deleted = cur.rowcount
        conn.commit()

        if deleted > 0:
            print(f"[CLEANUP] Menghapus {deleted} baris histori lebih lama dari {retention_days} hari (sebelum {cutoff})")

        return deleted
    except Exception as e:
        print(f"[CLEANUP ERROR] {e}")
        return 0
    finally:
        conn.close()


def _cleanup_worker():
    """
    Loop background: jalankan cleanup langsung sekali saat start,
    lalu ulangi setiap CLEANUP_INTERVAL detik (default 24 jam).
    """
    while True:
        cleanup_old_logs()
        time.sleep(CLEANUP_INTERVAL)


# otomatis buat tabel saat file diimport
init_db()

# otomatis jalankan cleanup histori (>30 hari) di background,
# aktif selama proses yang meng-import file ini (monitor.py / dashboard.py) berjalan
_cleanup_thread = threading.Thread(target=_cleanup_worker, daemon=True)
_cleanup_thread.start()