#!/usr/bin/env python3
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
import csv
import html
import json
import os
import shutil
import subprocess
import urllib.parse

HOME = os.path.expanduser("~")
META_FILE = os.path.join(HOME, "Mjunior/Projects/projects_meta.json")
PROJECTS_ROOT = os.path.join(HOME, "Mjunior/Projects")
LEDGERS_DIR = os.path.join(HOME, "fhs_master_root/mnt/chip_ledgers")
USB_DIR = os.path.join(HOME, "fhs_master_root/mnt/usb_projects")
WEB_DIR = os.path.join(HOME, "Mjunior/Projects/github-portfolio")

def ensure_project_folder(proj):
    slug = (proj.get("slug") or proj.get("folder") or proj.get("name") or "").strip()
    if not slug:
        return
    pid = proj.get("id", "UNASSIGNED")
    cat = proj.get("category", "Uncategorized")
    bud = float(proj.get("budget_kshs") or proj.get("budget") or 0)
    act = float(proj.get("actual") or 0)
    var = float(proj.get("variance") if proj.get("variance") is not None else (bud - act))

    p_dir = os.path.join(PROJECTS_ROOT, slug)
    for sub in ["src", "data", "doc", "config", "assets", "tests"]:
        os.makedirs(os.path.join(p_dir, sub), exist_ok=True)

    local_meta = os.path.join(p_dir, "meta.json")
    if not os.path.exists(local_meta):
        with open(local_meta, "w", encoding="utf-8") as f:
            json.dump(proj, f, indent=2)

    readme = os.path.join(p_dir, "README.md")
    if not os.path.exists(readme):
        with open(readme, "w", encoding="utf-8") as f:
            f.write(
                f"# {slug} ({pid})\n\n"
                f"- **Category:** {cat}\n"
                f"- **Baseline Budget:** Kshs {bud:,.0f}\n"
                f"- **Status:** {proj.get('status', 'Active')}\n"
            )

    local_csv = os.path.join(p_dir, "data", f"{slug}_budget.csv")
    if not os.path.exists(local_csv):
        with open(local_csv, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["Project_ID", "Project_Name", "Phase", "Task", "Estimated_Kshs", "Actual_Kshs", "Variance_Kshs", "Status"])
            w.writerow([pid, slug, "Phase 1", "Core Implementation", bud, act, var, proj.get("status", "Active")])

    if os.path.isdir(LEDGERS_DIR):
        ledger_link = os.path.join(LEDGERS_DIR, f"{slug}_budget.csv")
        if not os.path.exists(ledger_link):
            os.symlink(local_csv, ledger_link)

    if os.path.isdir(USB_DIR):
        usb_link = os.path.join(USB_DIR, slug)
        if not os.path.exists(usb_link):
            os.symlink(p_dir, usb_link)

def sync_all_existing():
    if not os.path.exists(META_FILE):
        return
    with open(META_FILE, "r", encoding="utf-8") as f:
        projects = json.load(f)
    for p in projects:
        ensure_project_folder(p)

class PortfolioHandler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=WEB_DIR, **kwargs)

    def version_string(self):
        return "RKM-Server"

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN")
        super().end_headers()

    def do_GET(self):
        parsed_url = urllib.parse.urlparse(self.path)
        clean_path = urllib.parse.unquote(parsed_url.path)

        if clean_path == "/api/projects":
            try:
                with open(META_FILE, "r", encoding="utf-8") as f:
                    data = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data.encode("utf-8"))
            except Exception as e:
                self.send_response(500)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode("utf-8"))
            return

        if clean_path.startswith("/open/"):
            slug = clean_path[len("/open/"):].strip("/")
            target_fs = os.path.realpath(os.path.join(PROJECTS_ROOT, slug))
            root_real = os.path.realpath(PROJECTS_ROOT)
            if target_fs.startswith(root_real + os.sep) and os.path.isdir(target_fs):
                subprocess.Popen(["xdg-open", target_fs], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"opened": target_fs}).encode("utf-8"))
            else:
                self.send_response(404)
                self.end_headers()
            return

        if clean_path == "/local" or clean_path.startswith("/local/"):
            rel_sub = clean_path[len("/local"):].lstrip("/")
            parts = rel_sub.split("/") if rel_sub else []
            if parts and parts[0]:
                # Auto-create folder on demand if slug exists in projects_meta.json
                top_dir = os.path.join(PROJECTS_ROOT, parts[0])
                if not os.path.exists(top_dir) and os.path.exists(META_FILE):
                    with open(META_FILE, "r", encoding="utf-8") as f:
                        for p in json.load(f):
                            if (p.get("slug") or p.get("name")) == parts[0]:
                                ensure_project_folder(p)
                                break

            target_fs = os.path.realpath(os.path.join(PROJECTS_ROOT, rel_sub))
            root_real = os.path.realpath(PROJECTS_ROOT)

            if not (target_fs == root_real or target_fs.startswith(root_real + os.sep)) or not os.path.exists(target_fs):
                self.send_response(404)
                self.end_headers()
                self.wfile.write(b"Local project path not found.")
                return

            if os.path.isdir(target_fs):
                entries = sorted(os.listdir(target_fs), key=lambda x: (not os.path.isdir(os.path.join(target_fs, x)), x.lower()))
                parent_href = "/local/" + os.path.dirname(rel_sub).strip("/") if rel_sub else "/"
                display_path = "~/Mjunior/Projects" + (f"/{rel_sub}" if rel_sub else "")
                items_html = []
                for name in entries:
                    full_p = os.path.join(target_fs, name)
                    is_d = os.path.isdir(full_p)
                    href = "/local/" + urllib.parse.quote((f"{rel_sub}/{name}" if rel_sub else name)) + ("/" if is_d else "")
                    icon = "📁" if is_d else "📄"
                    size = "-" if is_d else f"{os.path.getsize(full_p):,} B"
                    items_html.append(f'<tr><td>{icon} <a href="{href}">{html.escape(name)}{"/" if is_d else ""}</a></td><td style="text-align:right;color:#94a3b8">{size}</td></tr>')

                page = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(display_path)}</title>
                <style>body{{background:#090d16;color:#f1f5f9;font-family:system-ui,sans-serif;padding:24px;max-width:900px;margin:auto}}
                a{{color:#38bdf8;text-decoration:none}}a:hover{{text-decoration:underline}}
                .bar{{display:flex;justify-content:space-between;align-items:center;background:#111827;border:1px solid #1e293b;padding:12px 16px;border-radius:8px;margin-bottom:14px}}
                table{{width:100%;border-collapse:collapse;background:#111827;border:1px solid #1e293b;border-radius:8px;overflow:hidden}}
                td{{padding:9px 14px;border-bottom:1px solid #1e293b;font-family:ui-monospace,monospace;font-size:13px}}</style></head>
                <body><div class="bar"><strong>{html.escape(display_path)}</strong>
                <div><a href="{parent_href}">&larr; Up</a> &nbsp;|&nbsp; <a href="/">Portfolio Home</a></div></div>
                <table>{"".join(items_html) or "<tr><td>Empty directory</td></tr>"}</table></body></html>"""
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(page.encode("utf-8"))
            else:
                with open(target_fs, "rb") as f:
                    content = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.end_headers()
                self.wfile.write(content)
            return

        super().do_GET()

    def do_POST(self):
        if self.path == "/api/projects":
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = self.rfile.read(length).decode("utf-8")
                parsed = json.loads(body)
                if not isinstance(parsed, list):
                    raise ValueError("Expected JSON array of projects")

                for p in parsed:
                    ensure_project_folder(p)

                shutil.copy2(META_FILE, META_FILE + ".bak")
                with open(META_FILE, "w", encoding="utf-8") as f:
                    json.dump(parsed, f, indent=2)
                static_copy = os.path.join(WEB_DIR, "data", "projects_meta.json")
                shutil.copy2(META_FILE, static_copy)
                subprocess.Popen(
                    ["bash", "-c", f"cd {WEB_DIR} && git add data/projects_meta.json && git commit -m 'chore(sync): mirror projects_meta.json to GitHub Pages' && git push origin main"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )

                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps({"status": "saved", "count": len(parsed)}).encode("utf-8"))
            except Exception as e:
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"error": str(e)}).encode("utf-8"))
        else:
            self.send_response(404)
            self.end_headers()

if __name__ == "__main__":
    sync_all_existing()
    port = 8210
    server = ThreadingHTTPServer(("127.0.0.1", port), PortfolioHandler)
    print(f"Verified all local folders & serving RKM Portfolio at http://127.0.0.1:{port}")
    server.serve_forever()
