"""Master Downloader v2 - license key screen, floating mini window, auto-resume downloads.
Only needs Python (no extra installs)."""
import hashlib
import hmac
import json
import os
import uuid
import re
import threading
import time
import tkinter as tk
import urllib.request
from tkinter import filedialog, ttk
from urllib.error import HTTPError
from urllib.parse import unquote, urlparse

CHUNK = 256 * 1024
RETRY_SECONDS = 5
state = {"done": 0, "total": 0, "speed": 0.0, "msg": "Ready", "finished": False}
stop_event = threading.Event()


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TB"


def worker(url, folder):
    name = unquote(os.path.basename(urlparse(url).path)) or "download.bin"
    final = os.path.join(folder, name)
    part = final + ".part"
    state.update(done=0, total=0, speed=0.0, finished=False)
    while not stop_event.is_set():
        try:
            done = os.path.getsize(part) if os.path.exists(part) else 0
            headers = {"User-Agent": "Mozilla/5.0"}
            if done:
                headers["Range"] = f"bytes={done}-"
            state["msg"] = "Downloading..." if not done else "Resuming..."
            with urllib.request.urlopen(
                urllib.request.Request(url, headers=headers), timeout=30
            ) as r:
                if done and r.status != 206:
                    done = 0  # server cannot resume, start over
                total = 0
                cr = r.headers.get("Content-Range")
                if cr and "/" in cr and cr.split("/")[-1].isdigit():
                    total = int(cr.split("/")[-1])
                elif r.headers.get("Content-Length"):
                    total = done + int(r.headers["Content-Length"])
                state["total"] = total
                last_t, last_d = time.time(), done
                with open(part, "ab" if done else "wb") as f:
                    while not stop_event.is_set():
                        chunk = r.read(CHUNK)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        state["done"] = done
                        now = time.time()
                        if now - last_t >= 1:
                            state["speed"] = (done - last_d) / (now - last_t)
                            last_t, last_d = now, done
            if stop_event.is_set():
                break
            if total and done < total:
                raise IOError("connection closed early")
            os.replace(part, final)
            state.update(msg=f"Done! Saved: {final}", finished=True, speed=0.0)
            return
        except HTTPError as e:
            if e.code == 416 and os.path.exists(part):  # already fully downloaded
                os.replace(part, final)
                state.update(msg=f"Done! Saved: {final}", finished=True)
                return
            state["msg"] = f"Server error {e.code}. Retrying..."
        except Exception:
            state["msg"] = f"Internet problem. Retrying in {RETRY_SECONDS}s..."
        state["speed"] = 0.0
        stop_event.wait(RETRY_SECONDS)
    if not state["finished"]:
        state["msg"] = "Stopped (you can resume later with the same link)"



SECRET = b"CHANGE-THIS-SECRET-BEFORE-SELLING"  # must match keygen.py
LIC_DIR = os.path.join(os.path.expanduser("~"), ".master_downloader")
LIC_FILE = os.path.join(LIC_DIR, "license.json")


def key_ok(key):
    parts = key.strip().upper().split("-")
    if len(parts) != 4 or parts[0] != "MD" or any(len(p) != 4 for p in parts[1:]):
        return False
    sig = hmac.new(SECRET, ("MD" + parts[1] + parts[2]).encode(), hashlib.sha256).hexdigest()[:4].upper()
    return hmac.compare_digest(sig, parts[3])


def machine_id():
    return hashlib.sha256(str(uuid.getnode()).encode()).hexdigest()[:16]


def is_activated():
    try:
        d = json.load(open(LIC_FILE))
        return key_ok(d["key"]) and d["machine"] == machine_id()
    except Exception:
        return False


def activate(key):
    if not key_ok(key):
        return False
    os.makedirs(LIC_DIR, exist_ok=True)
    json.dump({"key": key.strip().upper(), "machine": machine_id()}, open(LIC_FILE, "w"))
    return True


def license_screen():
    ok = {"v": False}
    w = tk.Tk()
    w.title("Master Downloader - Activate")
    w.geometry("420x190")
    tk.Label(w, text="Master Downloader", font=("Segoe UI", 15, "bold")).pack(pady=(14, 2))
    tk.Label(w, text="Apna License Key daalo (sirf pehli baar):").pack()
    var = tk.StringVar()
    tk.Entry(w, textvariable=var, width=26, justify="center", font=("Consolas", 13)).pack(pady=8)
    msg = tk.Label(w, text="", fg="red")
    msg.pack()

    def go():
        if activate(var.get()):
            ok["v"] = True
            w.destroy()
        else:
            msg.config(text="Key galat hai. Dobara check karo.")

    tk.Button(w, text="Activate", width=14, bg="#2e7d32", fg="white", command=go).pack(pady=6)
    w.mainloop()
    return ok["v"]


def main():
    root = tk.Tk()
    root.title("Master Downloader")
    root.geometry("560x290")
    root.attributes("-topmost", True)  # stays above other windows
    pad = {"padx": 14, "pady": 6}

    full = tk.Frame(root)
    full.pack(fill="x")
    tk.Label(full, text="Download link paste karo:").pack(anchor="w", **pad)
    url_var = tk.StringVar()
    tk.Entry(full, textvariable=url_var).pack(fill="x", **pad)
    folder_var = tk.StringVar(value=os.path.join(os.path.expanduser("~"), "Downloads"))
    row = tk.Frame(full)
    row.pack(fill="x", **pad)
    tk.Label(row, text="Save in:").pack(side="left")
    tk.Entry(row, textvariable=folder_var).pack(side="left", fill="x", expand=True, padx=6)
    tk.Button(row, text="Change", command=lambda: folder_var.set(filedialog.askdirectory() or folder_var.get())).pack(side="left")

    bar = ttk.Progressbar(root, maximum=100)
    bar.pack(fill="x", **pad)
    info = tk.Label(root, text="Ready", anchor="w", justify="left", wraplength=520)
    info.pack(fill="x", **pad)
    th = {"t": None}

    def start():
        url = url_var.get().strip()
        if not url.startswith("http"):
            info.config(text="Sahi link daalo (http se shuru hona chahiye)")
            return
        if th["t"] and th["t"].is_alive():
            return
        os.makedirs(folder_var.get(), exist_ok=True)
        stop_event.clear()
        th["t"] = threading.Thread(target=worker, args=(url, folder_var.get()), daemon=True)
        th["t"].start()

    btns = tk.Frame(root)
    btns.pack(**pad)
    tk.Button(btns, text="START", width=12, bg="#2e7d32", fg="white", command=start).pack(side="left", padx=4)
    tk.Button(btns, text="STOP", width=12, command=stop_event.set).pack(side="left", padx=4)
    mini = {"on": False}

    def toggle():
        mini["on"] = not mini["on"]
        if mini["on"]:
            full.pack_forget()
            root.geometry("330x120+20+20")
            mbtn.config(text="Bada karo")
        else:
            full.pack(fill="x", before=bar)
            root.geometry("560x290")
            mbtn.config(text="Chhota karo")

    mbtn = tk.Button(btns, text="Chhota karo", width=12, command=toggle)
    mbtn.pack(side="left", padx=4)

    def refresh():
        total, done = state["total"], state["done"]
        if total:
            bar.config(mode="determinate", value=done * 100 / total)
            left = (total - done) / state["speed"] if state["speed"] else 0
            eta = f" | {int(left // 60)} min baaki" if left else ""
            text = f"{state['msg']}\n{human(done)} / {human(total)} | {human(state['speed'])}/s{eta}"
        else:
            text = f"{state['msg']}\n{human(done)} downloaded"
        info.config(text=text)
        root.after(500, refresh)

    refresh()
    root.mainloop()


if __name__ == "__main__":
    if is_activated() or license_screen():
        main()
