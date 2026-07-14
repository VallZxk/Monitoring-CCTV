"""
analytics_routes.py
====================
Blueprint Flask terpisah untuk halaman "Traffic Analytics":
- ringkasan uptime keseluruhan
- reliabilitas per kamera (uptime %, rata-rata fps)
- ringkasan per wilayah
- tren traffic, dengan pilihan rentang waktu: 24 jam terakhir,
  7 hari terakhir, atau 30 hari terakhir
- halaman analitik khusus per kamera (klik salah satu kamera di
  tabel reliabilitas, atau lewat link "Lihat analitik" di Dashboard)

Semua perhitungan diambil dari monitor.db (tabel log yang sama
yang diisi oleh monitor.py). Grafik dirender di browser pakai
Chart.js (dimuat dari CDN), datanya diambil lewat endpoint JSON
/analytics/data dan /analytics/camera/<nama>/data.

Dipanggil dari dashboard.py lewat:
    from analytics_routes import analytics_bp
    app.register_blueprint(analytics_bp)
"""

import sqlite3
from datetime import datetime, timedelta

import pandas as pd
from flask import Blueprint, jsonify, request

from theme import BASE_CSS # type: ignore

DB_NAME = "monitor.db"

analytics_bp = Blueprint("analytics_bp", __name__)

# =========================================
# RENTANG WAKTU YANG BISA DIPILIH DI HALAMAN ANALYTICS
# =========================================
RANGE_HOURS = {
    "24h": 24,
    "7d": 24 * 7,
    "30d": 24 * 30,
}
RANGE_LABELS = {
    "24h": "24 Jam Terakhir",
    "7d": "7 Hari Terakhir",
    "30d": "30 Hari Terakhir",
}
DEFAULT_RANGE = "24h"


def _normalize_range(range_key):
    return range_key if range_key in RANGE_HOURS else DEFAULT_RANGE


def _cutoff_str(hours):
    return (datetime.now() - timedelta(hours=hours)).strftime("%Y-%m-%d %H:%M:%S")


def _get_connection():
    return sqlite3.connect(DB_NAME)


# =========================================
# RINGKASAN KESELURUHAN
# =========================================
def get_overall_summary(hours=None, camera=None):
    conn = _get_connection()
    try:
        query = "SELECT status, fps, connect_time FROM log WHERE 1=1"
        params = []
        if hours is not None:
            query += " AND time >= ?"
            params.append(_cutoff_str(hours))
        if camera is not None:
            query += " AND camera = ?"
            params.append(camera)
        df = pd.read_sql(query, conn, params=params)
    except Exception:
        df = pd.DataFrame(columns=["status", "fps", "connect_time"])
    finally:
        conn.close()

    total_checks = len(df)
    if total_checks == 0:
        return {"total_checks": 0, "uptime_percent": 0, "avg_fps": 0, "avg_connect_time": 0}

    online_checks = int((df["status"] == "ONLINE").sum())
    return {
        "total_checks": total_checks,
        "uptime_percent": round(online_checks / total_checks * 100, 1),
        "avg_fps": round(df["fps"].mean(), 2),
        "avg_connect_time": round(df["connect_time"].mean(), 2),
    }


# =========================================
# RELIABILITAS PER KAMERA
# =========================================
def get_camera_reliability(hours=None, limit_rows=20000):
    conn = _get_connection()
    try:
        query = "SELECT camera, region, status, fps, time FROM log WHERE 1=1"
        params = []
        if hours is not None:
            query += " AND time >= ?"
            params.append(_cutoff_str(hours))
        query += " ORDER BY id DESC LIMIT ?"
        params.append(limit_rows)
        df = pd.read_sql(query, conn, params=params)
    except Exception:
        df = pd.DataFrame(columns=["camera", "region", "status", "fps", "time"])
    finally:
        conn.close()

    if df.empty:
        return []

    results = []
    for camera, group in df.groupby("camera"):
        total = len(group)
        online = int((group["status"] == "ONLINE").sum())
        last_row = group.sort_values("time", ascending=False).iloc[0]

        results.append({
            "camera": camera,
            "region": last_row["region"],
            "uptime_percent": round(online / total * 100, 1) if total else 0,
            "avg_fps": round(group["fps"].mean(), 2),
            "total_checks": int(total),
            "last_status": last_row["status"],
        })

    results.sort(key=lambda x: x["uptime_percent"])
    return results


# =========================================
# RINGKASAN PER WILAYAH
# =========================================
def get_region_summary(hours=None):
    conn = _get_connection()
    try:
        query = "SELECT region, status FROM log WHERE 1=1"
        params = []
        if hours is not None:
            query += " AND time >= ?"
            params.append(_cutoff_str(hours))
        df = pd.read_sql(query, conn, params=params)
    except Exception:
        df = pd.DataFrame(columns=["region", "status"])
    finally:
        conn.close()

    if df.empty:
        return []

    results = []
    for region, group in df.groupby("region"):
        total = len(group)
        online = int((group["status"] == "ONLINE").sum())
        results.append({
            "region": region,
            "uptime_percent": round(online / total * 100, 1) if total else 0,
            "total_checks": int(total),
        })

    results.sort(key=lambda x: x["region"])
    return results


# =========================================
# TREN PER JAM (dipakai untuk rentang 24 jam)
# =========================================
def get_hourly_trend(hours=24, camera=None):
    conn = _get_connection()
    try:
        query = "SELECT time, status FROM log WHERE time >= ?"
        params = [_cutoff_str(hours)]
        if camera is not None:
            query += " AND camera = ?"
            params.append(camera)
        df = pd.read_sql(query, conn, params=params)
    except Exception:
        df = pd.DataFrame(columns=["time", "status"])
    finally:
        conn.close()

    if df.empty:
        return {"labels": [], "online": [], "bermasalah": []}

    df["hour_label"] = df["time"].str.slice(0, 13) + ":00"
    grouped = df.groupby(["hour_label", "status"]).size().unstack(fill_value=0)

    for col in ["ONLINE", "OFFLINE", "UNSTABLE", "ERROR"]:
        if col not in grouped.columns:
            grouped[col] = 0

    grouped = grouped.sort_index()

    return {
        "labels": list(grouped.index),
        "online": grouped["ONLINE"].tolist(),
        "bermasalah": (grouped["OFFLINE"] + grouped["UNSTABLE"] + grouped["ERROR"]).tolist(),
    }


# =========================================
# TREN UPTIME HARIAN (dipakai untuk rentang 7 hari & 30 hari)
# =========================================
def get_daily_uptime_trend(days=14, camera=None):
    conn = _get_connection()
    try:
        query = "SELECT time, status FROM log WHERE time >= ?"
        params = [_cutoff_str(days * 24)]
        if camera is not None:
            query += " AND camera = ?"
            params.append(camera)
        df = pd.read_sql(query, conn, params=params)
    except Exception:
        df = pd.DataFrame(columns=["time", "status"])
    finally:
        conn.close()

    if df.empty:
        return {"labels": [], "uptime_percent": []}

    df["date_label"] = df["time"].str.slice(0, 10)
    grouped = df.groupby("date_label")["status"].apply(
        lambda s: round(float((s == "ONLINE").sum()) / len(s) * 100, 1)
    )
    grouped = grouped.sort_index()

    return {"labels": list(grouped.index), "uptime_percent": grouped.tolist()}


def get_trend(range_key, camera=None):
    """
    Struktur tren terpadu tergantung rentang waktu yang dipilih:
    - "24h" -> granularity "hourly" (jumlah cek online vs bermasalah per jam)
    - "7d" / "30d" -> granularity "daily" (persentase uptime per hari)
    """
    range_key = _normalize_range(range_key)
    hours = RANGE_HOURS[range_key]

    if range_key == "24h":
        data = get_hourly_trend(hours=hours, camera=camera)
        return {"granularity": "hourly", **data}

    days = hours // 24
    data = get_daily_uptime_trend(days=days, camera=camera)
    return {"granularity": "daily", **data}


# =========================================
# DETAIL SATU KAMERA
# =========================================
def get_camera_summary(camera, hours=None):
    conn = _get_connection()
    try:
        query = "SELECT region, status, fps, connect_time, time FROM log WHERE camera = ?"
        params = [camera]
        if hours is not None:
            query += " AND time >= ?"
            params.append(_cutoff_str(hours))
        df = pd.read_sql(query, conn, params=params)
    except Exception:
        df = pd.DataFrame(columns=["region", "status", "fps", "connect_time", "time"])
    finally:
        conn.close()

    if df.empty:
        return {
            "camera": camera,
            "region": "-",
            "total_checks": 0,
            "uptime_percent": 0,
            "avg_fps": 0,
            "avg_connect_time": 0,
            "last_status": "-",
            "last_time": "-",
        }

    total = len(df)
    online = int((df["status"] == "ONLINE").sum())
    last_row = df.sort_values("time", ascending=False).iloc[0]

    return {
        "camera": camera,
        "region": last_row["region"],
        "total_checks": int(total),
        "uptime_percent": round(online / total * 100, 1) if total else 0,
        "avg_fps": round(df["fps"].mean(), 2),
        "avg_connect_time": round(df["connect_time"].mean(), 2),
        "last_status": last_row["status"],
        "last_time": last_row["time"],
    }


def camera_exists_in_history(camera):
    conn = _get_connection()
    try:
        cur = conn.cursor()
        cur.execute("SELECT 1 FROM log WHERE camera = ? LIMIT 1", (camera,))
        return cur.fetchone() is not None
    except Exception:
        return False
    finally:
        conn.close()


# =========================================
# ENDPOINT JSON: RINGKASAN KESELURUHAN
# =========================================
@analytics_bp.route("/analytics/data")
def analytics_data():
    range_key = _normalize_range(request.args.get("range", DEFAULT_RANGE))
    hours = RANGE_HOURS[range_key]

    return jsonify({
        "range": range_key,
        "range_label": RANGE_LABELS[range_key],
        "summary": get_overall_summary(hours=hours),
        "camera_reliability": get_camera_reliability(hours=hours),
        "region_summary": get_region_summary(hours=hours),
        "trend": get_trend(range_key),
    })


# =========================================
# ENDPOINT JSON: DETAIL SATU KAMERA
# =========================================
@analytics_bp.route("/analytics/camera/<camera_name>/data")
def analytics_camera_data(camera_name):
    range_key = _normalize_range(request.args.get("range", DEFAULT_RANGE))
    hours = RANGE_HOURS[range_key]

    return jsonify({
        "range": range_key,
        "range_label": RANGE_LABELS[range_key],
        "summary": get_camera_summary(camera_name, hours=hours),
        "trend": get_trend(range_key, camera=camera_name),
    })


# =========================================
# HALAMAN: TRAFFIC ANALYTICS (KESELURUHAN)
# =========================================
def _range_buttons_html(base_url, active_range):
    buttons = ""
    for key in ["24h", "7d", "30d"]:
        active_class = "range-btn-active" if key == active_range else ""
        buttons += f'<a class="range-btn {active_class}" href="{base_url}?range={key}">{RANGE_LABELS[key]}</a>'
    return buttons


@analytics_bp.route("/analytics")
def analytics_page():
    active_range = _normalize_range(request.args.get("range", DEFAULT_RANGE))
    range_buttons_html = _range_buttons_html("/analytics", active_range)

    html = f"""
    <!DOCTYPE html>
    <html lang="id">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Traffic Analytics</title>
        <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js"></script>
        <style>
            {BASE_CSS}
            .reliability-bar {{
                height: 8px;
                border-radius: 999px;
                background: #e2e8f0;
                overflow: hidden;
                margin-top: 4px;
            }}
            .reliability-fill {{ height: 100%; border-radius: 999px; }}
            .range-switch {{
                display: flex;
                gap: 8px;
                margin-bottom: 20px;
                flex-wrap: wrap;
            }}
            .range-btn {{
                background: var(--panel);
                color: var(--text-dark);
                text-decoration: none;
                padding: 8px 16px;
                border-radius: 999px;
                font-size: 13px;
                font-weight: 600;
                box-shadow: 0 2px 8px rgba(0,0,0,0.06);
                border: 1px solid #e2e8f0;
            }}
            .range-btn:hover {{ background: #eef2ff; }}
            .range-btn-active {{ background: var(--primary); color: white; border-color: var(--primary); }}
            .camera-link {{ color: var(--primary-dark); text-decoration: none; font-weight: 600; }}
            .camera-link:hover {{ text-decoration: underline; }}
        </style>
    </head>
    <body>
        <div class="header">
            <h1>&#128202; Traffic Analytics</h1>
            <p>Statistik uptime &amp; performa kamera berdasarkan histori monitoring</p>
            <div class="navbar">
                <a href="/">Dashboard</a>
                <a href="/kamera">Kelola Kamera</a>
                <a href="/analytics" class="active">Traffic Analytics</a>
            </div>
        </div>
        <div class="container">
            <a href="/" class="back-link">&larr; Kembali ke Dashboard</a>

            <div class="range-switch">{range_buttons_html}</div>

            <div class="summary" id="summaryCards">
                <div class="summary-card"><h3>Total Pengecekan</h3><p id="sumTotal">-</p></div>
                <div class="summary-card"><h3>Uptime Keseluruhan</h3><p id="sumUptime" style="color:var(--green);">-</p></div>
                <div class="summary-card"><h3>Rata-rata FPS</h3><p id="sumFps">-</p></div>
                <div class="summary-card"><h3>Rata-rata Connect Time</h3><p id="sumConnect">-</p></div>
            </div>

            <div class="chart-card">
                <h2 id="trendTitle">Tren Traffic</h2>
                <div class="chart-wrap"><canvas id="trendChart"></canvas></div>
            </div>

            <div class="chart-card">
                <h2>Uptime per Wilayah</h2>
                <div class="chart-wrap"><canvas id="regionChart"></canvas></div>
            </div>

            <div class="card">
                <h2>Reliabilitas per Kamera (urut dari paling bermasalah)</h2>
                <p style="font-size:13px;color:var(--text-muted);margin-top:-10px;">Klik nama kamera untuk melihat analitik detail kamera tersebut.</p>
                <div class="table-wrap">
                    <table class="data-table" id="reliabilityTable">
                        <thead>
                            <tr>
                                <th>Kamera</th><th>Wilayah</th><th>Uptime</th>
                                <th>Rata-rata FPS</th><th>Total Cek</th><th>Status Terakhir</th>
                            </tr>
                        </thead>
                        <tbody id="reliabilityBody">
                            <tr><td colspan="6" class="empty-note">Memuat data...</td></tr>
                        </tbody>
                    </table>
                </div>
            </div>
        </div>

        <script>
            const ACTIVE_RANGE = "{active_range}";

            function uptimeColor(pct) {{
                if (pct >= 90) return '#16a34a';
                if (pct >= 70) return '#f59e0b';
                return '#dc2626';
            }}

            let trendChart = null;
            let regionChart = null;

            function renderTrendChart(trend) {{
                const ctx = document.getElementById('trendChart');
                if (trendChart) trendChart.destroy();

                if (trend.granularity === 'hourly') {{
                    document.getElementById('trendTitle').innerText = 'Tren Traffic per Jam (24 jam terakhir)';
                    trendChart = new Chart(ctx, {{
                        type: 'bar',
                        data: {{
                            labels: trend.labels,
                            datasets: [
                                {{ label: 'Online', data: trend.online, backgroundColor: '#16a34a' }},
                                {{ label: 'Bermasalah', data: trend.bermasalah, backgroundColor: '#dc2626' }}
                            ]
                        }},
                        options: {{
                            responsive: true, maintainAspectRatio: false,
                            scales: {{ x: {{ stacked: true }}, y: {{ stacked: true, beginAtZero: true }} }}
                        }}
                    }});
                }} else {{
                    document.getElementById('trendTitle').innerText = 'Tren Uptime Harian';
                    trendChart = new Chart(ctx, {{
                        type: 'line',
                        data: {{
                            labels: trend.labels,
                            datasets: [{{
                                label: 'Uptime (%)',
                                data: trend.uptime_percent,
                                borderColor: '#2563eb',
                                backgroundColor: 'rgba(37,99,235,0.15)',
                                fill: true, tension: 0.3
                            }}]
                        }},
                        options: {{
                            responsive: true, maintainAspectRatio: false,
                            scales: {{ y: {{ beginAtZero: true, max: 100 }} }}
                        }}
                    }});
                }}
            }}

            fetch('/analytics/data?range=' + ACTIVE_RANGE)
                .then(r => r.json())
                .then(data => {{
                    document.getElementById('sumTotal').innerText = data.summary.total_checks;
                    document.getElementById('sumUptime').innerText = data.summary.uptime_percent + '%';
                    document.getElementById('sumFps').innerText = data.summary.avg_fps;
                    document.getElementById('sumConnect').innerText = data.summary.avg_connect_time + 's';

                    renderTrendChart(data.trend);

                    // grafik uptime per wilayah
                    if (regionChart) regionChart.destroy();
                    regionChart = new Chart(document.getElementById('regionChart'), {{
                        type: 'bar',
                        data: {{
                            labels: data.region_summary.map(r => r.region),
                            datasets: [{{
                                label: 'Uptime (%)',
                                data: data.region_summary.map(r => r.uptime_percent),
                                backgroundColor: data.region_summary.map(r => uptimeColor(r.uptime_percent))
                            }}]
                        }},
                        options: {{
                            indexAxis: 'y', responsive: true, maintainAspectRatio: false,
                            scales: {{ x: {{ beginAtZero: true, max: 100 }} }}
                        }}
                    }});

                    // tabel reliabilitas per kamera
                    const tbody = document.getElementById('reliabilityBody');
                    if (data.camera_reliability.length === 0) {{
                        tbody.innerHTML = "<tr><td colspan='6' class='empty-note'>Belum ada data histori.</td></tr>";
                    }} else {{
                        tbody.innerHTML = data.camera_reliability.map(c => `
                            <tr>
                                <td><a class="camera-link" href="/analytics/camera/${{encodeURIComponent(c.camera)}}?range=${{ACTIVE_RANGE}}">${{c.camera}}</a></td>
                                <td>${{c.region}}</td>
                                <td>
                                    ${{c.uptime_percent}}%
                                    <div class="reliability-bar">
                                        <div class="reliability-fill" style="width:${{c.uptime_percent}}%; background:${{uptimeColor(c.uptime_percent)}};"></div>
                                    </div>
                                </td>
                                <td>${{c.avg_fps}}</td>
                                <td>${{c.total_checks}}</td>
                                <td>${{c.last_status}}</td>
                            </tr>
                        `).join('');
                    }}
                }})
                .catch(err => {{
                    document.getElementById('reliabilityBody').innerHTML =
                        "<tr><td colspan='6' class='empty-note'>Gagal memuat data analytics.</td></tr>";
                    console.error(err);
                }});
        </script>
    </body>
    </html>
    """
    return html


# =========================================
# HALAMAN: ANALITIK DETAIL SATU KAMERA
# =========================================
@analytics_bp.route("/analytics/camera/<camera_name>")
def analytics_camera_page(camera_name):
    active_range = _normalize_range(request.args.get("range", DEFAULT_RANGE))
    base_url = f"/analytics/camera/{camera_name}"
    range_buttons_html = _range_buttons_html(base_url, active_range)

    has_history = camera_exists_in_history(camera_name)
    safe_name = camera_name.replace("<", "&lt;").replace(">", "&gt;")

    html = f"""
    <!DOCTYPE html>
    <html lang="id">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Analitik Kamera - {safe_name}</title>
        <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.4/dist/chart.umd.min.js"></script>
        <style>
            {BASE_CSS}
            .range-switch {{
                display: flex;
                gap: 8px;
                margin-bottom: 20px;
                flex-wrap: wrap;
            }}
            .range-btn {{
                background: var(--panel);
                color: var(--text-dark);
                text-decoration: none;
                padding: 8px 16px;
                border-radius: 999px;
                font-size: 13px;
                font-weight: 600;
                box-shadow: 0 2px 8px rgba(0,0,0,0.06);
                border: 1px solid #e2e8f0;
            }}
            .range-btn:hover {{ background: #eef2ff; }}
            .range-btn-active {{ background: var(--primary); color: white; border-color: var(--primary); }}
        </style>
    </head>
    <body>
        <div class="header">
            <h1>&#128200; Analitik Kamera: {safe_name}</h1>
            <p>Statistik uptime &amp; performa khusus untuk kamera ini</p>
            <div class="navbar">
                <a href="/">Dashboard</a>
                <a href="/kamera">Kelola Kamera</a>
                <a href="/analytics" class="active">Traffic Analytics</a>
            </div>
        </div>
        <div class="container">
            <a href="/analytics" class="back-link">&larr; Kembali ke Traffic Analytics</a>

            <div class="range-switch">{range_buttons_html}</div>

            {"" if has_history else '<div class="alert alert-error">Belum ada data histori untuk kamera ini.</div>'}

            <div class="summary" id="summaryCards">
                <div class="summary-card"><h3>Wilayah</h3><p id="sumRegion" style="font-size:18px;">-</p></div>
                <div class="summary-card"><h3>Uptime</h3><p id="sumUptime" style="color:var(--green);">-</p></div>
                <div class="summary-card"><h3>Rata-rata FPS</h3><p id="sumFps">-</p></div>
                <div class="summary-card"><h3>Rata-rata Connect Time</h3><p id="sumConnect">-</p></div>
                <div class="summary-card"><h3>Total Pengecekan</h3><p id="sumTotal">-</p></div>
                <div class="summary-card"><h3>Status Terakhir</h3><p id="sumLastStatus" style="font-size:18px;">-</p></div>
            </div>

            <div class="chart-card">
                <h2 id="trendTitle">Tren Traffic</h2>
                <div class="chart-wrap"><canvas id="trendChart"></canvas></div>
            </div>
        </div>

        <script>
            const CAMERA_NAME = {camera_name!r};
            const ACTIVE_RANGE = "{active_range}";
            let trendChart = null;

            function renderTrendChart(trend) {{
                const ctx = document.getElementById('trendChart');
                if (trendChart) trendChart.destroy();

                if (trend.granularity === 'hourly') {{
                    document.getElementById('trendTitle').innerText = 'Tren Traffic per Jam (24 jam terakhir)';
                    trendChart = new Chart(ctx, {{
                        type: 'bar',
                        data: {{
                            labels: trend.labels,
                            datasets: [
                                {{ label: 'Online', data: trend.online, backgroundColor: '#16a34a' }},
                                {{ label: 'Bermasalah', data: trend.bermasalah, backgroundColor: '#dc2626' }}
                            ]
                        }},
                        options: {{
                            responsive: true, maintainAspectRatio: false,
                            scales: {{ x: {{ stacked: true }}, y: {{ stacked: true, beginAtZero: true }} }}
                        }}
                    }});
                }} else {{
                    document.getElementById('trendTitle').innerText = 'Tren Uptime Harian';
                    trendChart = new Chart(ctx, {{
                        type: 'line',
                        data: {{
                            labels: trend.labels,
                            datasets: [{{
                                label: 'Uptime (%)',
                                data: trend.uptime_percent,
                                borderColor: '#2563eb',
                                backgroundColor: 'rgba(37,99,235,0.15)',
                                fill: true, tension: 0.3
                            }}]
                        }},
                        options: {{
                            responsive: true, maintainAspectRatio: false,
                            scales: {{ y: {{ beginAtZero: true, max: 100 }} }}
                        }}
                    }});
                }}
            }}

            fetch('/analytics/camera/' + encodeURIComponent(CAMERA_NAME) + '/data?range=' + ACTIVE_RANGE)
                .then(r => r.json())
                .then(data => {{
                    const s = data.summary;
                    document.getElementById('sumRegion').innerText = s.region;
                    document.getElementById('sumUptime').innerText = s.uptime_percent + '%';
                    document.getElementById('sumFps').innerText = s.avg_fps;
                    document.getElementById('sumConnect').innerText = s.avg_connect_time + 's';
                    document.getElementById('sumTotal').innerText = s.total_checks;
                    document.getElementById('sumLastStatus').innerText = s.last_status;

                    renderTrendChart(data.trend);
                }})
                .catch(err => console.error(err));
        </script>
    </body>
    </html>
    """
    return html