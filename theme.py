"""
theme.py
========
CSS dasar yang dipakai bersama oleh dashboard.py, camera_routes.py,
dan analytics_routes.py supaya tampilan konsisten tanpa perlu
menyalin-nempel CSS yang sama di banyak file.
"""

BASE_CSS = """
:root {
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
}
* { box-sizing: border-box; }
body {
    font-family: 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
    margin: 0;
    background: var(--page-bg);
    color: var(--text-dark);
}
.header {
    background: linear-gradient(120deg, #0f172a 0%, #1e3a8a 55%, #2563eb 100%);
    color: white;
    padding: 22px 34px;
    box-shadow: 0 4px 18px rgba(0,0,0,0.15);
    position: sticky;
    top: 0;
    z-index: 20;
}
.header h1 { margin: 0; font-size: 24px; letter-spacing: 0.3px; }
.header p { margin: 6px 0 0 0; color: #cbd5e1; font-size: 13px; }

.navbar {
    display: flex;
    gap: 10px;
    margin-top: 14px;
    flex-wrap: wrap;
    align-items: center;
}
.navbar a, .navbar .nav-btn {
    color: #e2e8f0;
    background: rgba(255,255,255,0.1);
    padding: 7px 14px;
    border-radius: 8px;
    text-decoration: none;
    font-size: 13px;
    font-weight: 600;
    transition: background 0.15s ease;
    border: none;
    cursor: pointer;
}
.navbar a:hover, .navbar .nav-btn:hover { background: rgba(255,255,255,0.22); }
.navbar a.active { background: white; color: var(--primary-dark); }

.refresh-form {
    margin-left: auto;
    display: flex;
    align-items: center;
    gap: 8px;
    color: #cbd5e1;
    font-size: 13px;
}
.refresh-form select {
    padding: 6px 10px;
    border-radius: 8px;
    border: none;
    font-size: 13px;
    font-weight: 600;
    cursor: pointer;
}

.container { padding: 24px 34px 50px 34px; max-width: 1500px; margin: 0 auto; }

.back-link {
    display: inline-block;
    margin-bottom: 18px;
    color: var(--primary-dark);
    text-decoration: none;
    font-weight: 600;
    font-size: 14px;
}
.back-link:hover { text-decoration: underline; }

.card {
    background: var(--panel);
    border-radius: 14px;
    padding: 22px 24px;
    box-shadow: 0 2px 10px rgba(0,0,0,0.08);
    margin-bottom: 26px;
}
.card h2 {
    margin: 0 0 16px 0;
    font-size: 18px;
    color: var(--text-dark);
}

.alert {
    padding: 12px 16px;
    border-radius: 10px;
    margin-bottom: 20px;
    font-size: 14px;
    font-weight: 500;
}
.alert-success { background: #dcfce7; color: #166534; border: 1px solid #86efac; }
.alert-error { background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; }

.btn-primary {
    background: var(--primary);
    color: white;
    border: none;
    padding: 10px 18px;
    border-radius: 8px;
    font-size: 14px;
    font-weight: 600;
    cursor: pointer;
    transition: background 0.15s ease;
}
.btn-primary:hover { background: var(--primary-dark); }

.btn-delete {
    background: var(--red);
    color: white;
    border: none;
    padding: 6px 12px;
    border-radius: 6px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
}
.btn-delete:hover { background: #b91c1c; }

.camera-form { display: flex; flex-direction: column; gap: 14px; max-width: 480px; }
.form-row { display: flex; flex-direction: column; gap: 6px; }
.form-row label { font-size: 13px; font-weight: 600; color: var(--text-muted); }
.form-row input {
    padding: 10px 12px;
    border-radius: 8px;
    border: 1px solid #cbd5e1;
    font-size: 14px;
}
.form-row input:focus { outline: 2px solid var(--primary); border-color: var(--primary); }

.table-wrap { overflow-x: auto; }
table.data-table { width: 100%; border-collapse: collapse; font-size: 13px; }
table.data-table th, table.data-table td {
    border: 1px solid #eef0f3;
    padding: 9px 12px;
    text-align: left;
}
table.data-table th { background: #111827; color: white; }
table.data-table tr:nth-child(even) { background: #f8fafc; }
.url-cell { font-family: monospace; font-size: 12px; color: var(--text-muted); word-break: break-all; }
.empty-note { color: var(--text-muted); text-align: center; }

.summary { display: grid; grid-template-columns: repeat(auto-fit, minmax(160px, 1fr)); gap: 16px; margin-bottom: 26px; }
.summary-card {
    background: var(--panel);
    padding: 18px 20px;
    border-radius: 14px;
    box-shadow: 0 2px 10px rgba(0,0,0,0.06);
    border-left: 5px solid #cbd5e1;
}
.summary-card h3 {
    margin: 0 0 8px 0; font-size: 12px; font-weight: 600;
    text-transform: uppercase; letter-spacing: 0.5px; color: var(--text-muted);
}
.summary-card p { margin: 0; font-size: 28px; font-weight: 700; }

.chart-card { background: var(--panel); border-radius: 14px; padding: 20px; box-shadow: 0 2px 10px rgba(0,0,0,0.08); margin-bottom: 26px; }
.chart-card h2 { margin: 0 0 14px 0; font-size: 17px; }
.chart-wrap { position: relative; height: 320px; }
"""