from flask import Flask, send_from_directory, Response, request, redirect
import sqlite3
import pandas as pd
import cv2
import threading
import time
import numpy as np
import os
from collections import defaultdict

# import database.py supaya init_db() dan cleanup histori otomatis (>30 hari)
# ikut aktif walau dashboard.py dijalankan sendiri tanpa monitor.py
import database  # noqa: F401

# modul terpisah (dipecah supaya dashboard.py tidak terlalu besar):
import config_manager      # type: ignore # baca/tulis config.json (dipakai fitur tambah kamera dari web)
import settings_store      # simpan pengaturan interval auto-refresh
import monitor              # type: ignore # loop monitoring CCTV, sekarang dijalankan sebagai thread di sini
from camera_routes import camera_bp        # type: ignore # halaman "Kelola Kamera"
from analytics_routes import analytics_bp  # type: ignore # halaman "Traffic Analytics"

app = Flask(__name__)
app.register_blueprint(camera_bp)
app.register_blueprint(analytics_bp)

# =========================================
# CONFIG KAMERA
# =========================================
# Catatan: config.json TIDAK di-load sekali di awal lagi, tapi dibaca
# ulang tiap kali dibutuhkan (lewat config_manager.load_config()).
# Ini penting supaya kamera yang baru ditambah/dihapus lewat halaman
# "Kelola Kamera" langsung terpakai tanpa perlu restart aplikasi.
print(f"[INFO] Total kamera saat start: {len(config_manager.load_config())}")


def get_camera_url_map():
    """
    Bangun ulang mapping {nama_kamera: url} dari config.json terbaru.
    Dipanggil tiap kali ada request live-stream, supaya kamera baru
    langsung bisa di-live-view tanpa restart.
    """
    return {cam["name"]: cam["url"] for cam in config_manager.load_config()}


# folder snapshot
SNAPSHOT_DIR = "snapshots"
os.makedirs(SNAPSHOT_DIR, exist_ok=True)

# cache waktu snapshot terakhir
last_snapshot_time = {}

# interval update snapshot (5 menit)
SNAPSHOT_INTERVAL = 300  # 300 detik = 5 menit

# batasi jumlah stream live yang boleh dibuka bersamaan
MAX_CONCURRENT_STREAMS = 6
active_streams_lock = threading.Lock()
active_streams_count = 0


# =========================================
# DATABASE HELPER
# =========================================
def get_latest_status_map():
    """
    Ambil status terbaru tiap kamera dari monitor.db
    """
    conn = sqlite3.connect("monitor.db")
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()

    query = """
    SELECT l1.*
    FROM log l1
    INNER JOIN (
        SELECT camera, MAX(time) AS max_time
        FROM log
        GROUP BY camera
    ) l2
    ON l1.camera = l2.camera AND l1.time = l2.max_time
    """

    try:
        rows = cur.execute(query).fetchall()
        result = {}
        for row in rows:
            result[row["camera"]] = dict(row)
        return result
    except Exception as e:
        print("DB read error:", e)
        return {}
    finally:
        conn.close()


def get_history_df(limit=300):
    conn = sqlite3.connect("monitor.db")
    try:
        df = pd.read_sql(f"""
            SELECT time, region, camera, connect_time, fps, status, reconnect
            FROM log
            ORDER BY time DESC
            LIMIT {limit}
        """, conn)
    except Exception:
        df = pd.DataFrame(columns=["time", "region", "camera", "connect_time", "fps", "status", "reconnect"])
    finally:
        conn.close()
    return df


# =========================================
# PLACEHOLDER SNAPSHOT
# =========================================
def build_placeholder(camera_name, status="OFFLINE"):
    """
    Buat gambar placeholder jika snapshot / stream tidak tersedia.
    """
    blank = np.zeros((270, 480, 3), dtype=np.uint8)

    if status == "ONLINE":
        text = f"{camera_name} - NO SNAPSHOT"
        color = (0, 255, 255)   # kuning
    elif status == "UNSTABLE":
        text = f"{camera_name} - UNSTABLE"
        color = (0, 255, 255)
    elif status == "ERROR":
        text = f"{camera_name} - ERROR"
        color = (0, 0, 255)
    else:
        text = f"{camera_name} - OFFLINE"
        color = (0, 0, 255)

    cv2.putText(blank, text, (20, 135),
                cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)

    return blank


# =========================================
# SIMPAN SNAPSHOT KAMERA
# =========================================
def save_snapshot(camera_name, frame, status="ONLINE"):
    """
    Simpan frame ke folder snapshots/
    """
    path = os.path.join(SNAPSHOT_DIR, f"{camera_name}.jpg")

    if frame is None:
        frame = build_placeholder(camera_name, status)

    cv2.imwrite(path, frame)


# =========================================
# AMBIL 1 FRAME DARI STREAM
# =========================================
def capture_snapshot(camera_name, cam_url):
    """
    Ambil 1 frame dari stream RTMP lalu simpan sebagai JPG.
    """
    latest_status_map = get_latest_status_map()
    cam_status = latest_status_map.get(camera_name, {}).get("status", "OFFLINE")

    cap = None
    try:
        print(f"[SNAPSHOT] Ambil snapshot: {camera_name}")
        cap = cv2.VideoCapture(cam_url)

        if not cap.isOpened():
            print(f"[SNAPSHOT] Gagal buka stream {camera_name}")
            save_snapshot(camera_name, None, cam_status)
            return

        ret, frame = cap.read()

        if not ret or frame is None:
            print(f"[SNAPSHOT] Gagal baca frame {camera_name}")
            save_snapshot(camera_name, None, cam_status)
            return

        # resize biar ringan
        frame = cv2.resize(frame, (480, 270))
        save_snapshot(camera_name, frame, cam_status)
        print(f"[SNAPSHOT] OK: {camera_name}")

    except Exception as e:
        print(f"[SNAPSHOT ERROR] {camera_name}: {e}")
        save_snapshot(camera_name, None, "ERROR")

    finally:
        if cap is not None:
            cap.release()


# =========================================
# WORKER SNAPSHOT BACKGROUND
# =========================================
def snapshot_worker():
    """
    Loop background untuk update snapshot semua kamera tiap 5 menit.
    Daftar kamera dibaca ulang tiap putaran (config_manager.load_config())
    supaya kamera yang baru ditambah dari halaman web otomatis ikut disnapshot.
    """
    global last_snapshot_time

    while True:
        # hanya kamera aktif (enabled) yang di-snapshot
        current_config = config_manager.load_enabled_config()

        print("=" * 60)
        print(f"[SNAPSHOT WORKER] Mulai update snapshot {len(current_config)} kamera aktif...")
        print("=" * 60)

        for cam in current_config:
            name = cam["name"]
            url = cam["url"]

            try:
                capture_snapshot(name, url)
                last_snapshot_time[name] = time.time()
            except Exception as e:
                print(f"[WORKER ERROR] {name}: {e}")

            # jeda kecil antar kamera biar tidak terlalu berat
            time.sleep(1)

        print(f"[SNAPSHOT WORKER] Selesai. Tunggu {SNAPSHOT_INTERVAL} detik...\n")
        time.sleep(SNAPSHOT_INTERVAL)


# =========================================
# START SNAPSHOT WORKER
# =========================================
snapshot_thread = threading.Thread(target=snapshot_worker, daemon=True)
snapshot_thread.start()

# =========================================
# START MONITORING WORKER (dulu dijalankan terpisah lewat "python monitor.py",
# sekarang jalan otomatis di dalam dashboard.py sebagai background thread,
# supaya cukup jalankan satu perintah saja: "python dashboard.py")
# =========================================
monitor_thread = threading.Thread(target=monitor.main, daemon=True)
monitor_thread.start()


# =========================================
# ROUTE SNAPSHOT IMAGE
# =========================================
@app.route("/snapshot/<camera_name>")
def snapshot_image(camera_name):
    filename = f"{camera_name}.jpg"
    return send_from_directory(SNAPSHOT_DIR, filename)


# =========================================
# LIVE STREAMING (MJPEG) SAAT KAMERA DIKLIK
# =========================================
def encode_placeholder_jpeg(camera_name, status):
    frame = build_placeholder(camera_name, status)
    ok, buffer = cv2.imencode(".jpg", frame)
    return buffer.tobytes() if ok else b""


def generate_mjpeg(camera_name, cam_url):
    """
    Generator MJPEG: buka stream RTMP, baca frame terus-menerus,
    encode ke JPEG, dan kirim sebagai multipart stream ke browser.
    Otomatis berhenti & release kamera saat browser menutup modal
    (koneksi HTTP terputus -> GeneratorExit).
    """
    global active_streams_count

    with active_streams_lock:
        if active_streams_count >= MAX_CONCURRENT_STREAMS:
            placeholder = encode_placeholder_jpeg(camera_name, "OFFLINE")
            yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + placeholder + b"\r\n")
            return
        active_streams_count += 1

    cap = None
    try:
        cap = cv2.VideoCapture(cam_url)

        if not cap.isOpened():
            placeholder = encode_placeholder_jpeg(camera_name, "OFFLINE")
            yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + placeholder + b"\r\n")
            return

        fail_count = 0
        while True:
            ret, frame = cap.read()

            if not ret or frame is None:
                fail_count += 1
                if fail_count > 30:
                    break
                time.sleep(0.05)
                continue

            fail_count = 0
            frame = cv2.resize(frame, (720, 405))
            ok, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
            if not ok:
                continue

            jpg_bytes = buffer.tobytes()
            yield (b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + jpg_bytes + b"\r\n")

    except GeneratorExit:
        raise
    except Exception as e:
        print(f"[STREAM ERROR] {camera_name}: {e}")
    finally:
        if cap is not None:
            cap.release()
        with active_streams_lock:
            active_streams_count -= 1
        print(f"[STREAM] Ditutup: {camera_name}")


@app.route("/stream/<camera_name>")
def stream_video(camera_name):
    all_cameras = {cam["name"]: cam for cam in config_manager.load_config()}
    cam = all_cameras.get(camera_name)

    if cam is None:
        return "Kamera tidak ditemukan", 404

    if not cam.get("enabled", True):
        return "Kamera sedang dinonaktifkan", 403

    return Response(
        generate_mjpeg(camera_name, cam["url"]),
        mimetype="multipart/x-mixed-replace; boundary=frame",
    )


@app.route("/settings/refresh-interval", methods=["POST"])
def update_refresh_interval():
    """
    Simpan interval auto-refresh halaman (bebas, dalam menit, boleh
    desimal) yang dimasukkan pengguna lewat input di dashboard.
    """
    minutes_raw = request.form.get("minutes", "5")
    success, message = settings_store.set_refresh_interval_minutes(minutes_raw)
    msg_type = "success" if success else "error"
    return redirect(f"/?msg={message}&type={msg_type}")


# =========================================
# DASHBOARD
# =========================================
@app.route("/")
def home():
    # Ambil daftar kamera terbaru (bukan cache lama) supaya kamera baru
    # yang ditambah dari halaman "Kelola Kamera" langsung muncul
    CONFIG = config_manager.load_config()

    # Ambil pengaturan interval auto-refresh yang tersimpan
    refresh_minutes = settings_store.get_refresh_interval_minutes()

    # Pesan hasil aksi (mis. ganti interval, toggle kamera) lewat query string
    msg = request.args.get("msg", "")
    msg_type = request.args.get("type", "success")
    alert_html = ""
    if msg:
        alert_class = "alert-success" if msg_type == "success" else "alert-error"
        alert_html = f'<div class="alert {alert_class}">{msg}</div>'

    # Ambil status terbaru dari DB
    latest_status_map = get_latest_status_map()

    # Ambil histori monitoring
    df = get_history_df(limit=300)

    # Kelompokkan kamera per wilayah
    region_groups = defaultdict(list)
    for cam in CONFIG:
        region = cam.get("region", "Lainnya")
        region_groups[region].append(cam)

    # Urutan wilayah
    preferred_order = [
        "Bantul",
        "Kulon Progo",
        "Gunungkidul",
        "Sleman",
        "Yogyakarta",
        "Public",
        "Lainnya"
    ]

    ordered_region_groups = {}
    for region in preferred_order:
        if region in region_groups:
            ordered_region_groups[region] = region_groups[region]

    for region, cams in region_groups.items():
        if region not in ordered_region_groups:
            ordered_region_groups[region] = cams

    # Hitung summary berdasarkan status terbaru
    total_cam = len(CONFIG)
    online_count = 0
    offline_count = 0
    unstable_count = 0
    error_count = 0
    disabled_count = 0

    for cam in CONFIG:
        name = cam["name"]

        if not cam.get("enabled", True):
            disabled_count += 1
            continue

        status = latest_status_map.get(name, {}).get("status", "OFFLINE")

        if status == "ONLINE":
            online_count += 1
        elif status == "UNSTABLE":
            unstable_count += 1
        elif status == "ERROR":
            error_count += 1
        else:
            offline_count += 1

    # =========================================
    # CCTV SECTION PER WILAYAH
    # =========================================
    cctv_sections = ""

    for region, cams in ordered_region_groups.items():
        cctv_sections += f'''
        <div class="region-block">
            <h2><span class="region-dot"></span>{region}<span class="region-count">{len(cams)} kamera</span></h2>
            <div class="camera-grid">'''

        for cam in cams:
            name = cam["name"]
            enabled = cam.get("enabled", True)
            latest = latest_status_map.get(name, {})
            status = latest.get("status", "OFFLINE")
            fps = latest.get("fps", 0)
            connect_time = latest.get("connect_time", 0)
            last_time = latest.get("time", "-")

            snapshot_path = os.path.join(SNAPSHOT_DIR, f"{name}.jpg")
            snapshot_exists = os.path.exists(snapshot_path)

            # kelas badge status
            if not enabled:
                badge_class = "badge-disabled"
                display_status = "NONAKTIF"
            elif status == "ONLINE":
                badge_class = "badge-online"
                display_status = status
            elif status == "UNSTABLE":
                badge_class = "badge-unstable"
                display_status = status
            elif status == "ERROR":
                badge_class = "badge-error"
                display_status = status
            else:
                badge_class = "badge-offline"
                display_status = status

            # tambahkan cache busting supaya browser ambil gambar terbaru
            snapshot_url = f"/snapshot/{name}?t={int(os.path.getmtime(snapshot_path))}" if snapshot_exists else ""

            if snapshot_exists:
                img_html = f'<img src="{snapshot_url}" alt="{name}" loading="lazy">'
            else:
                img_html = '<div class="no-image">📷<br>Snapshot belum tersedia</div>'

            safe_name = name.replace("'", "\\'")
            safe_region = region.replace("'", "\\'")

            card_class = "camera-card" if enabled else "camera-card is-disabled"
            click_attr = f' onclick="openStream(\'{safe_name}\', \'{safe_region}\')"' if enabled else ""
            play_overlay_html = """
                    <div class="play-overlay">
                        <div class="play-btn">&#9658;</div>
                        <div class="play-label">Lihat Langsung</div>
                    </div>""" if enabled else ""

            cctv_sections += f"""
            <div class="{card_class}" data-status="{display_status}"{click_attr}>
                <div class="thumb-wrap">
                    {img_html}
                    {play_overlay_html}
                    <span class="status-badge {badge_class}">{display_status}</span>
                </div>
                <div class="card-body">
                    <h3>{name}</h3>
                    <div class="meta-row">
                        <span>FPS {fps}</span>
                        <span>Connect {connect_time}s</span>
                    </div>
                    <div class="meta-time">Update terakhir: {last_time}</div>
                    <a class="analytics-link" href="/analytics/camera/{name}" onclick="event.stopPropagation();">Lihat analitik kamera ini &rarr;</a>
                </div>
            </div>
            """

        cctv_sections += "</div></div>"

    # =========================================
    # HISTORY TABLE
    # =========================================
    if df.empty:
        history_html = "<p class='empty-note'>Belum ada data histori monitoring.</p>"
    else:
        history_html = df.to_html(index=False, classes="history-table", border=0)

    # =========================================
    # HTML PAGE
    # =========================================
    html = f"""
    <!DOCTYPE html>
    <html lang="id">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Dashboard Monitoring CCTV</title>
        <style>
            :root {{
                --panel: #ffffff;
                --page-bg: #eef1f6;
                --primary: #2563eb;
                --primary-dark: #1e40af;
                --green: #16a34a;
                --amber: #f59e0b;
                --red: #dc2626;
                --purple: #7c3aed;
                --text-dark: #0f172a;
                --text-muted: #64748b;
            }}

            * {{ box-sizing: border-box; }}

            body {{
                font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
                margin: 0;
                background: var(--page-bg);
                color: var(--text-dark);
            }}

            .header {{
                background: linear-gradient(120deg, #0f172a 0%, #1e3a8a 55%, #2563eb 100%);
                color: white;
                padding: 28px 34px;
                box-shadow: 0 4px 18px rgba(0,0,0,0.15);
                position: sticky;
                top: 0;
                z-index: 20;
            }}
            .header h1 {{
                margin: 0;
                font-size: 26px;
                letter-spacing: 0.3px;
            }}
            .header p {{
                margin: 6px 0 0 0;
                color: #cbd5e1;
                font-size: 13px;
            }}
            .navbar {{
                display: flex;
                gap: 10px;
                margin-top: 14px;
                flex-wrap: wrap;
                align-items: center;
            }}
            .navbar a {{
                color: #e2e8f0;
                background: rgba(255,255,255,0.1);
                padding: 7px 14px;
                border-radius: 8px;
                text-decoration: none;
                font-size: 13px;
                font-weight: 600;
                transition: background 0.15s ease;
            }}
            .navbar a:hover {{ background: rgba(255,255,255,0.22); }}
            .navbar a.active {{ background: white; color: var(--primary-dark); }}
            .refresh-form {{
                margin-left: auto;
                display: flex;
                align-items: center;
                gap: 8px;
                color: #cbd5e1;
                font-size: 13px;
            }}
            .refresh-form select {{
                padding: 6px 10px;
                border-radius: 8px;
                border: none;
                font-size: 13px;
                font-weight: 600;
                cursor: pointer;
            }}

            .container {{
                padding: 24px 34px 50px 34px;
                max-width: 1500px;
                margin: 0 auto;
            }}

            .alert {{
                padding: 12px 16px;
                border-radius: 10px;
                margin-bottom: 20px;
                font-size: 14px;
                font-weight: 500;
            }}
            .alert-success {{ background: #dcfce7; color: #166534; border: 1px solid #86efac; }}
            .alert-error {{ background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; }}

            .summary {{
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(160px, 1fr));
                gap: 16px;
                margin-bottom: 32px;
            }}
            .summary-card {{
                background: var(--panel);
                padding: 20px;
                border-radius: 14px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.06);
                border-left: 5px solid #cbd5e1;
                transition: transform 0.15s ease, box-shadow 0.15s ease;
                cursor: pointer;
                user-select: none;
            }}
            .summary-card:hover {{
                transform: translateY(-2px);
                box-shadow: 0 6px 16px rgba(0,0,0,0.12);
            }}
            .summary-card.active-filter {{
                box-shadow: 0 0 0 2px var(--primary), 0 6px 16px rgba(0,0,0,0.12);
            }}
            .summary-card.total {{ border-left-color: var(--primary); }}
            .summary-card.online {{ border-left-color: var(--green); }}
            .summary-card.unstable {{ border-left-color: var(--amber); }}
            .summary-card.offline {{ border-left-color: var(--red); }}
            .summary-card.error {{ border-left-color: var(--purple); }}
            .summary-card.disabled {{ border-left-color: #64748b; }}
            .summary-card h3 {{
                margin: 0 0 8px 0;
                font-size: 13px;
                font-weight: 600;
                text-transform: uppercase;
                letter-spacing: 0.5px;
                color: var(--text-muted);
            }}
            .summary-card p {{
                margin: 0;
                font-size: 30px;
                font-weight: 700;
            }}
            .filter-hint {{
                margin: -20px 0 28px 0;
                font-size: 12.5px;
                color: var(--text-muted);
            }}

            .section-title {{
                margin: 44px 0 18px 0;
                font-size: 22px;
                color: var(--text-dark);
                font-weight: 700;
            }}

            .region-block {{ margin-bottom: 38px; }}
            .region-block h2 {{
                display: flex;
                align-items: center;
                gap: 10px;
                margin-bottom: 16px;
                color: #0f172a;
                font-size: 18px;
                font-weight: 700;
            }}
            .region-dot {{
                width: 10px;
                height: 10px;
                border-radius: 50%;
                background: var(--primary);
                display: inline-block;
            }}
            .region-count {{
                margin-left: 8px;
                font-size: 12px;
                font-weight: 500;
                color: var(--text-muted);
                background: #e2e8f0;
                padding: 3px 10px;
                border-radius: 999px;
            }}

            .camera-grid {{
                display: grid;
                grid-template-columns: repeat(auto-fill, minmax(280px, 1fr));
                gap: 20px;
            }}

            .camera-card {{
                background: var(--panel);
                border-radius: 14px;
                overflow: hidden;
                box-shadow: 0 2px 10px rgba(0,0,0,0.08);
                cursor: pointer;
                transition: transform 0.18s ease, box-shadow 0.18s ease;
            }}
            .camera-card:hover {{
                transform: translateY(-4px);
                box-shadow: 0 10px 24px rgba(0,0,0,0.15);
            }}

            .thumb-wrap {{
                position: relative;
                background: #000;
                aspect-ratio: 16 / 9;
                overflow: hidden;
            }}
            .thumb-wrap img {{
                width: 100%;
                height: 100%;
                object-fit: cover;
                display: block;
            }}
            .no-image {{
                width: 100%;
                height: 100%;
                background: #111827;
                color: #94a3b8;
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                font-size: 13px;
                gap: 6px;
                text-align: center;
            }}

            .play-overlay {{
                position: absolute;
                inset: 0;
                background: rgba(15, 23, 42, 0);
                display: flex;
                flex-direction: column;
                align-items: center;
                justify-content: center;
                gap: 8px;
                opacity: 0;
                transition: all 0.2s ease;
            }}
            .camera-card:hover .play-overlay {{
                opacity: 1;
                background: rgba(15, 23, 42, 0.45);
            }}
            .play-btn {{
                width: 52px;
                height: 52px;
                border-radius: 50%;
                background: rgba(255,255,255,0.92);
                color: var(--primary-dark);
                display: flex;
                align-items: center;
                justify-content: center;
                font-size: 18px;
                padding-left: 4px;
                transform: scale(0.85);
                transition: transform 0.2s ease;
            }}
            .camera-card:hover .play-btn {{ transform: scale(1); }}
            .play-label {{
                color: white;
                font-size: 12px;
                font-weight: 600;
                letter-spacing: 0.3px;
                text-shadow: 0 1px 3px rgba(0,0,0,0.6);
            }}

            .status-badge {{
                position: absolute;
                top: 10px;
                right: 10px;
                color: white;
                padding: 4px 11px;
                border-radius: 999px;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 0.4px;
                box-shadow: 0 2px 6px rgba(0,0,0,0.3);
            }}
            .badge-online {{ background: var(--green); }}
            .badge-unstable {{ background: var(--amber); }}
            .badge-offline {{ background: var(--red); }}
            .badge-error {{ background: var(--purple); }}
            .badge-disabled {{ background: #64748b; }}

            .camera-card.is-disabled {{
                cursor: default;
                opacity: 0.65;
            }}
            .camera-card.is-disabled:hover {{
                transform: none;
                box-shadow: 0 2px 10px rgba(0,0,0,0.08);
            }}
            .camera-card.is-disabled .thumb-wrap {{ filter: grayscale(1); }}

            .card-body {{ padding: 13px 15px 15px 15px; }}
            .card-body h3 {{
                margin: 0 0 6px 0;
                font-size: 15px;
                font-weight: 700;
                color: var(--text-dark);
            }}
            .meta-row {{
                display: flex;
                gap: 14px;
                font-size: 12px;
                color: var(--text-muted);
                margin-bottom: 4px;
            }}
            .meta-time {{
                font-size: 11px;
                color: #94a3b8;
            }}
            .analytics-link {{
                display: inline-block;
                margin-top: 6px;
                font-size: 11px;
                font-weight: 600;
                color: var(--primary);
                text-decoration: none;
            }}
            .analytics-link:hover {{ text-decoration: underline; }}

            .refresh-form input[type="number"] {{
                width: 92px;
                padding: 7px 10px;
                border-radius: 8px;
                border: none;
                font-size: 14px;
                font-weight: 600;
                line-height: 1.4;
            }}
            .refresh-form button {{
                background: rgba(255,255,255,0.15);
                border: none;
                color: white;
                padding: 7px 14px;
                border-radius: 8px;
                font-size: 13px;
                font-weight: 600;
                cursor: pointer;
                white-space: nowrap;
            }}
            .refresh-form button:hover {{ background: rgba(255,255,255,0.28); }}

            /* ============ MODAL LIVE VIEW ============ */
            .modal-overlay {{
                display: none;
                position: fixed;
                inset: 0;
                background: rgba(2, 6, 23, 0.82);
                z-index: 100;
                align-items: center;
                justify-content: center;
                padding: 20px;
            }}
            .modal-overlay.active {{
                display: flex;
            }}
            .modal-content {{
                background: #0b1220;
                border-radius: 16px;
                width: 100%;
                max-width: 900px;
                overflow: hidden;
                box-shadow: 0 20px 60px rgba(0,0,0,0.5);
                animation: modalPop 0.18s ease;
            }}
            @keyframes modalPop {{
                from {{ transform: scale(0.96); opacity: 0; }}
                to {{ transform: scale(1); opacity: 1; }}
            }}
            .modal-header {{
                display: flex;
                justify-content: space-between;
                align-items: center;
                padding: 16px 20px;
                background: #111827;
                border-bottom: 1px solid #1f2937;
            }}
            .modal-header h3 {{
                margin: 0;
                color: white;
                font-size: 16px;
            }}
            .modal-region {{
                font-size: 12px;
                color: #94a3b8;
            }}
            .modal-close {{
                background: rgba(255,255,255,0.08);
                border: none;
                color: white;
                width: 34px;
                height: 34px;
                border-radius: 50%;
                font-size: 20px;
                cursor: pointer;
                display: flex;
                align-items: center;
                justify-content: center;
                transition: background 0.15s ease;
            }}
            .modal-close:hover {{ background: rgba(255,255,255,0.2); }}

            .modal-body {{
                position: relative;
                background: #000;
                aspect-ratio: 16 / 9;
                display: flex;
                align-items: center;
                justify-content: center;
            }}
            .modal-body img {{
                width: 100%;
                height: 100%;
                object-fit: contain;
                display: block;
            }}
            .live-badge {{
                position: absolute;
                top: 14px;
                left: 14px;
                background: rgba(220, 38, 38, 0.92);
                color: white;
                font-size: 11px;
                font-weight: 700;
                letter-spacing: 0.6px;
                padding: 5px 11px;
                border-radius: 999px;
                display: flex;
                align-items: center;
                gap: 6px;
                z-index: 2;
            }}
            .live-dot {{
                width: 7px;
                height: 7px;
                border-radius: 50%;
                background: white;
                animation: blink 1.1s infinite;
            }}
            @keyframes blink {{
                0%, 100% {{ opacity: 1; }}
                50% {{ opacity: 0.25; }}
            }}
            .modal-hint {{
                text-align: center;
                color: #64748b;
                font-size: 11px;
                padding: 10px;
                background: #111827;
            }}

            .history-wrapper {{
                background: var(--panel);
                padding: 20px;
                border-radius: 14px;
                box-shadow: 0 2px 10px rgba(0,0,0,0.08);
                overflow-x: auto;
            }}
            .empty-note {{ color: var(--text-muted); }}
            table.history-table {{
                width: 100%;
                border-collapse: collapse;
                font-size: 13px;
            }}
            table.history-table th, table.history-table td {{
                border: 1px solid #eef0f3;
                padding: 8px 10px;
                text-align: center;
            }}
            table.history-table th {{
                background: #111827;
                color: white;
                position: sticky;
                top: 0;
            }}
            table.history-table tr:nth-child(even) {{
                background: #f8fafc;
            }}
        </style>
    </head>
    <body>
        <div class="header">
            <h1>📹 Dashboard Monitoring CCTV per Wilayah</h1>
            <p>Klik salah satu kamera untuk melihat siaran langsung</p>
            <div class="navbar">
                <a href="/" class="active">Dashboard</a>
                <a href="/kamera">Kelola Kamera</a>
                <a href="/analytics">Traffic Analytics</a>
                <form class="refresh-form" method="POST" action="/settings/refresh-interval">
                    <label for="refreshInput">Auto-refresh (menit):</label>
                    <input type="number" id="refreshInput" name="minutes" min="1" max="1440"
                           step="0.1" value="{refresh_minutes}" list="refreshSuggestions" required>
                    <datalist id="refreshSuggestions">
                        <option value="1">
                        <option value="5">
                        <option value="15">
                        <option value="30">
                        <option value="60">
                    </datalist>
                    <button type="submit">Simpan</button>
                </form>
            </div>
        </div>

        <div class="container">
            {alert_html}
            <div class="summary" id="summaryCards">
                <div class="summary-card total active-filter" data-filter="ALL" onclick="filterByStatus('ALL', this)">
                    <h3>Total Kamera</h3>
                    <p>{total_cam}</p>
                </div>
                <div class="summary-card online" data-filter="ONLINE" onclick="filterByStatus('ONLINE', this)">
                    <h3>Online</h3>
                    <p style="color:var(--green);">{online_count}</p>
                </div>
                <div class="summary-card unstable" data-filter="UNSTABLE" onclick="filterByStatus('UNSTABLE', this)">
                    <h3>Unstable</h3>
                    <p style="color:var(--amber);">{unstable_count}</p>
                </div>
                <div class="summary-card offline" data-filter="OFFLINE" onclick="filterByStatus('OFFLINE', this)">
                    <h3>Offline</h3>
                    <p style="color:var(--red);">{offline_count}</p>
                </div>
                <div class="summary-card error" data-filter="ERROR" onclick="filterByStatus('ERROR', this)">
                    <h3>Error</h3>
                    <p style="color:var(--purple);">{error_count}</p>
                </div>
                <div class="summary-card disabled" data-filter="NONAKTIF" onclick="filterByStatus('NONAKTIF', this)">
                    <h3>Nonaktif</h3>
                    <p style="color:#64748b;">{disabled_count}</p>
                </div>
            </div>
            <p class="filter-hint" id="filterHint">Menampilkan semua kamera. Klik salah satu kartu di atas untuk memfilter.</p>

            <h2 class="section-title">CCTV per Wilayah</h2>
            {cctv_sections}

            <h2 class="section-title">Histori Monitoring</h2>
            <div class="history-wrapper">
                {history_html}
            </div>
        </div>

        <!-- MODAL LIVE VIEW -->
        <div class="modal-overlay" id="videoModal" onclick="closeModalOnOverlay(event)">
            <div class="modal-content">
                <div class="modal-header">
                    <div>
                        <h3 id="modalTitle">-</h3>
                        <span class="modal-region" id="modalRegion">-</span>
                    </div>
                    <button class="modal-close" onclick="closeModal()">&times;</button>
                </div>
                <div class="modal-body">
                    <span class="live-badge"><span class="live-dot"></span>LIVE</span>
                    <img id="modalStream" src="" alt="Live stream">
                </div>
                <div class="modal-hint">Tekan ESC atau klik di luar video untuk menutup</div>
            </div>
        </div>

        <script>
            const FILTER_LABELS = {{
                ALL: 'semua kamera',
                ONLINE: 'kamera berstatus ONLINE',
                UNSTABLE: 'kamera berstatus UNSTABLE',
                OFFLINE: 'kamera berstatus OFFLINE',
                ERROR: 'kamera berstatus ERROR',
                NONAKTIF: 'kamera yang NONAKTIF'
            }};

            function filterByStatus(status, clickedEl) {{
                // highlight kartu summary yang lagi aktif
                document.querySelectorAll('.summary-card').forEach(c => c.classList.remove('active-filter'));
                clickedEl.classList.add('active-filter');

                // tampilkan/sembunyikan kartu kamera sesuai status
                let visibleCount = 0;
                document.querySelectorAll('.camera-card').forEach(card => {{
                    const match = (status === 'ALL' || card.dataset.status === status);
                    card.style.display = match ? '' : 'none';
                    if (match) visibleCount++;
                }});

                // sembunyikan blok wilayah yang jadi kosong setelah difilter
                document.querySelectorAll('.region-block').forEach(block => {{
                    const anyVisible = Array.from(block.querySelectorAll('.camera-card'))
                        .some(c => c.style.display !== 'none');
                    block.style.display = anyVisible ? '' : 'none';
                }});

                document.getElementById('filterHint').innerText =
                    `Menampilkan ${{visibleCount}} ${{FILTER_LABELS[status] || 'kamera'}}. Klik "Total Kamera" untuk melihat semua lagi.`;
            }}

            function openStream(name, region) {{
                document.getElementById('modalTitle').innerText = name;
                document.getElementById('modalRegion').innerText = region;
                document.getElementById('modalStream').src = '/stream/' + encodeURIComponent(name) + '?t=' + Date.now();
                document.getElementById('videoModal').classList.add('active');
                document.body.style.overflow = 'hidden';
            }}

            function closeModal() {{
                document.getElementById('modalStream').src = '';
                document.getElementById('videoModal').classList.remove('active');
                document.body.style.overflow = '';
            }}

            function closeModalOnOverlay(e) {{
                if (e.target.id === 'videoModal') closeModal();
            }}

            document.addEventListener('keydown', function(e) {{
                if (e.key === 'Escape') closeModal();
            }});

            // auto refresh halaman sesuai interval bebas pilihan pengguna,
            // tapi tidak saat modal live sedang dibuka
            setInterval(function() {{
                if (!document.getElementById('videoModal').classList.contains('active')) {{
                    location.reload();
                }}
            }}, {int(refresh_minutes * 60 * 1000)});
        </script>
    </body>
    </html>
    """
    return html


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, threaded=True)