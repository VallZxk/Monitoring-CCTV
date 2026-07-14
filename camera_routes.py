"""
camera_routes.py
=================
Blueprint Flask terpisah untuk halaman "Kelola Kamera":
- lihat daftar kamera
- tambah kamera baru lewat form web (tanpa edit config.json manual)
- hapus kamera

Dipanggil dari dashboard.py lewat:
    from camera_routes import camera_bp
    app.register_blueprint(camera_bp)
"""

from flask import Blueprint, request, redirect

import config_manager
from theme import BASE_CSS # type: ignore

camera_bp = Blueprint("camera_bp", __name__)


@camera_bp.route("/kamera")
def kamera_page():
    cameras = config_manager.load_config()
    msg = request.args.get("msg", "")
    msg_type = request.args.get("type", "success")

    rows_html = ""
    for cam in cameras:
        enabled = cam.get("enabled", True)
        status_label = "Aktif" if enabled else "Nonaktif"
        status_class = "status-pill-on" if enabled else "status-pill-off"
        toggle_label = "Nonaktifkan" if enabled else "Aktifkan"
        toggle_class = "btn-toggle-off" if enabled else "btn-toggle-on"

        rows_html += f"""
        <tr>
            <td>{cam['name']}</td>
            <td>{cam.get('region', 'Lainnya')}</td>
            <td class="url-cell">{cam['url']}</td>
            <td><span class="status-pill {status_class}">{status_label}</span></td>
            <td class="actions-cell">
                <form method="POST" action="/kamera/toggle/{cam['name']}">
                    <button type="submit" class="btn-toggle {toggle_class}">{toggle_label}</button>
                </form>
                <a href="/analytics/camera/{cam['name']}" class="btn-analytics">Analitik</a>
                <form method="POST" action="/kamera/hapus/{cam['name']}"
                      onsubmit="return confirm('Yakin ingin menghapus kamera {cam['name']}?');">
                    <button type="submit" class="btn-delete">Hapus</button>
                </form>
            </td>
        </tr>
        """

    if not cameras:
        rows_html = "<tr><td colspan='5' class='empty-note'>Belum ada kamera terdaftar.</td></tr>"

    alert_html = ""
    if msg:
        alert_class = "alert-success" if msg_type == "success" else "alert-error"
        alert_html = f'<div class="alert {alert_class}">{msg}</div>'

    existing_regions = config_manager.list_regions()
    region_options = "".join(f'<option value="{r}"></option>' for r in existing_regions)

    html = f"""
    <!DOCTYPE html>
    <html lang="id">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Kelola Kamera</title>
        <style>
            {BASE_CSS}
            .status-pill {{
                display: inline-block;
                padding: 4px 12px;
                border-radius: 999px;
                font-size: 12px;
                font-weight: 700;
            }}
            .status-pill-on {{ background: #dcfce7; color: #166534; }}
            .status-pill-off {{ background: #f1f5f9; color: #64748b; }}
            .actions-cell {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
            .actions-cell form {{ margin: 0; }}
            .btn-toggle {{
                border: none;
                padding: 6px 12px;
                border-radius: 6px;
                font-size: 12px;
                font-weight: 600;
                cursor: pointer;
                color: white;
            }}
            .btn-toggle-off {{ background: var(--amber); }}
            .btn-toggle-off:hover {{ background: #d97706; }}
            .btn-toggle-on {{ background: var(--green); }}
            .btn-toggle-on:hover {{ background: #15803d; }}
            .btn-analytics {{
                background: var(--purple);
                color: white;
                border: none;
                padding: 6px 12px;
                border-radius: 6px;
                font-size: 12px;
                font-weight: 600;
                text-decoration: none;
            }}
            .btn-analytics:hover {{ background: #6d28d9; }}
        </style>
    </head>
    <body>
        <div class="header">
            <h1>&#127919; Kelola Kamera</h1>
            <p>Tambah atau hapus kamera CCTV langsung dari halaman web</p>
            <div class="navbar">
                <a href="/">Dashboard</a>
                <a href="/kamera" class="active">Kelola Kamera</a>
                <a href="/analytics">Traffic Analytics</a>
            </div>
        </div>
        <div class="container">
            <a href="/" class="back-link">&larr; Kembali ke Dashboard</a>

            {alert_html}

            <div class="card">
                <h2>Tambah Kamera Baru</h2>
                <form method="POST" action="/kamera/tambah" class="camera-form">
                    <div class="form-row">
                        <label>Nama Kamera</label>
                        <input type="text" name="name" placeholder="Contoh: SimpangBaru" required>
                    </div>
                    <div class="form-row">
                        <label>Wilayah / Region</label>
                        <input type="text" name="region" list="region-list" placeholder="Contoh: Sleman" required>
                        <datalist id="region-list">{region_options}</datalist>
                    </div>
                    <div class="form-row">
                        <label>URL Stream (RTMP)</label>
                        <input type="text" name="url" placeholder="rtmp://alamat-server/path/nama.stream" required>
                    </div>
                    <button type="submit" class="btn-primary">Tambah Kamera</button>
                </form>
            </div>

            <div class="card">
                <h2>Daftar Kamera ({len(cameras)})</h2>
                <div class="table-wrap">
                    <table class="data-table">
                        <thead>
                            <tr><th>Nama</th><th>Wilayah</th><th>URL</th><th>Status</th><th>Aksi</th></tr>
                        </thead>
                        <tbody>
                            {rows_html}
                        </tbody>
                    </table>
                </div>
            </div>
        </div>
    </body>
    </html>
    """
    return html


@camera_bp.route("/kamera/tambah", methods=["POST"])
def kamera_tambah():
    name = request.form.get("name", "")
    region = request.form.get("region", "")
    url = request.form.get("url", "")

    success, message = config_manager.add_camera(name, region, url)
    msg_type = "success" if success else "error"
    return redirect(f"/kamera?msg={message}&type={msg_type}")


@camera_bp.route("/kamera/hapus/<name>", methods=["POST"])
def kamera_hapus(name):
    success, message = config_manager.delete_camera(name)
    msg_type = "success" if success else "error"
    return redirect(f"/kamera?msg={message}&type={msg_type}")


@camera_bp.route("/kamera/toggle/<name>", methods=["POST"])
def kamera_toggle(name):
    """
    Aktifkan / nonaktifkan kamera. Kamera nonaktif dilewati oleh
    monitor.py & snapshot worker (tidak dicek/di-snapshot), tapi
    tetap tersimpan di config.json dan bisa diaktifkan kembali kapan saja.
    """
    success, message = config_manager.toggle_camera(name)
    msg_type = "success" if success else "error"
    return redirect(f"/kamera?msg={message}&type={msg_type}")