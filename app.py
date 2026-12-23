import tkinter as tk
from tkinter import ttk
from zk import ZK
import requests
import threading
import json
import os
import time
import traceback
from datetime import datetime

# =====================================================
# DEVICE CONFIGURATION
# =====================================================
# Add / edit devices here. "password" is the ZK comm password (0 if none).
DEVICES = [
    {"name": "Device 1", "ip": "192.168.10.79",  "port": 4370, "password": 2837},
    {"name": "Device 2", "ip": "192.168.10.170", "port": 4370, "password": 12345},
]


def make_zk(device, timeout):
    """Build a ZK instance for this device. Only pass the password kwarg
    when one is actually set — the zk library throws KeyError('password')
    internally if password=0/None is passed explicitly on some devices/
    firmware, so devices with no password must omit the kwarg entirely
    (matches how the original zk2 = ZK(ip, port=4370, timeout=5) call
    worked without a password arg)."""
    if device.get("password"):
        return ZK(device["ip"], port=device["port"], timeout=timeout, password=device["password"])
    return ZK(device["ip"], port=device["port"], timeout=timeout)


API_URL = "https://portal.hbdservices.com/api/attendance/sync"

# =====================================================
# DEBUG / UPLOAD CONFIGURATION
# =====================================================
# Large single POSTs (10k+ records) commonly trip connection resets on
# dev servers (memory limits, max_execution_time, single-threaded
# `php artisan serve`, proxy body-size limits, etc). Uploading in
# batches avoids this and also gives per-batch visibility into where a
# failure happens.
BATCH_SIZE = 500
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 2   # multiplied by attempt number
REQUEST_TIMEOUT = 30

DEBUG_LOG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hr_sync_debug.log")
DEBUG_DUMP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hr_sync_debug_dumps")


class App:
    def __init__(self, root):
        self.root = root
        self.root.title("HR Sync Manager")
        self.root.geometry("600x620")
        self.root.configure(bg="#f8fafc")  # light SaaS background
        self.root.resizable(False, False)

        # ================= HEADER =================
        self.header = tk.Label(
            root,
            text="Attendance Sync System",
            bg="#f8fafc",
            fg="#0f172a",
            font=("Segoe UI", 18, "bold")
        )
        self.header.pack(pady=15)

        # ================= STATUS (per device) =================
        self.status_frame = tk.Frame(root, bg="#f8fafc")
        self.status_frame.pack(pady=5, fill="x", padx=20)

        self.device_status_vars = {}
        for device in DEVICES:
            var = tk.StringVar(value=f"{device['name']} ({device['ip']}): Checking...")
            self.device_status_vars[device["name"]] = var

            label = tk.Label(
                self.status_frame,
                textvariable=var,
                bg="#ffffff",
                fg="#334155",
                font=("Segoe UI", 10, "bold"),
                padx=15,
                pady=8,
                relief="solid",
                bd=1,
                anchor="w",
                justify="left"
            )
            label.pack(pady=4, fill="x")

        # ================= PROGRESS =================
        self.progress = ttk.Progressbar(root, length=500, mode='determinate')
        self.progress.pack(pady=10, padx=20)

        # ================= LOG =================
        self.log = tk.Text(
            root,
            height=16,
            bg="#ffffff",
            fg="#0f172a",
            font=("Consolas", 10),
            relief="solid",
            bd=1
        )
        self.log.pack(fill="both", expand=True, padx=20, pady=10)

        # ================= DEBUG OPTIONS =================
        self.debug_frame = tk.Frame(root, bg="#f8fafc")
        self.debug_frame.pack(fill="x", padx=20, pady=(0, 5))

        self.debug_mode = tk.BooleanVar(value=False)
        self.debug_check = tk.Checkbutton(
            self.debug_frame,
            text="Debug mode (verbose logs + save payloads/responses to disk)",
            variable=self.debug_mode,
            bg="#f8fafc",
            fg="#334155",
            font=("Segoe UI", 9),
            anchor="w"
        )
        self.debug_check.pack(side="left")

        self.open_log_button = tk.Button(
            self.debug_frame,
            text="Open Debug Log",
            command=self.open_debug_log,
            bg="#e2e8f0",
            fg="#0f172a",
            font=("Segoe UI", 9),
            relief="flat",
            padx=8,
            pady=2
        )
        self.open_log_button.pack(side="right")

        # ================= SYNC BUTTON =================
        self.sync_button = tk.Button(
            root,
            text="Sync Now",
            command=self.start_sync,
            bg="#3b82f6",
            fg="white",
            font=("Segoe UI", 10, "bold"),
            relief="flat",
            padx=10,
            pady=6
        )
        self.sync_button.pack(pady=(0, 10))

        # ================= STYLE =================
        style = ttk.Style()
        style.theme_use("default")
        style.configure("TProgressbar", troughcolor="#e2e8f0", background="#3b82f6")

        # ================= INIT =================
        self.check_devices()

        # AUTO SYNC ON START
        self.root.after(1500, self.start_sync)

    # =====================================================
    # LOG WRITER (UI + persistent file log)
    # =====================================================
    def log_insert(self, msg, also_file=True):
        timestamp = datetime.now().strftime("%H:%M:%S")
        line = f"[{timestamp}] {msg}"
        self.log.insert(tk.END, line + "\n")
        self.log.see(tk.END)

        if also_file:
            try:
                with open(DEBUG_LOG_FILE, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            except Exception:
                # Never let file logging crash the app
                pass

    def debug_log(self, msg):
        """Only shown/written when debug mode is on — for verbose,
        noisy detail you don't want cluttering the log by default."""
        if self.debug_mode.get():
            self.log_insert(f"[DEBUG] {msg}")

    def open_debug_log(self):
        self.log_insert(f"Debug log file: {DEBUG_LOG_FILE}")
        if os.path.exists(DEBUG_DUMP_DIR):
            self.log_insert(f"Debug dumps folder: {DEBUG_DUMP_DIR}")

    def save_debug_dump(self, filename, data):
        """Write raw payload/response data to disk so it can be
        inspected after a failed sync (e.g. to check exact record
        count, encoding issues, or the server's raw error body)."""
        try:
            os.makedirs(DEBUG_DUMP_DIR, exist_ok=True)
            path = os.path.join(DEBUG_DUMP_DIR, filename)
            with open(path, "w", encoding="utf-8") as f:
                if isinstance(data, (dict, list)):
                    json.dump(data, f, indent=2, default=str)
                else:
                    f.write(str(data))
            self.log_insert(f"Saved debug dump: {path}")
        except Exception as e:
            self.log_insert(f"Failed to save debug dump {filename}: {e!r}")

    # =====================================================
    # DEVICE CHECK (both devices)
    # =====================================================
    def check_devices(self):
        for device in DEVICES:
            try:
                zk = make_zk(device, timeout=5)
                conn = zk.connect()
                conn.disconnect()
                self.device_status_vars[device["name"]].set(
                    f"{device['name']} ({device['ip']}): Connected ✓"
                )
            except Exception as e:
                self.device_status_vars[device["name"]].set(
                    f"{device['name']} ({device['ip']}): Not Reachable ⚠"
                )
                self.log_insert(
                    f"Unable to reach {device['name']} ({device['ip']}). "
                    f"Check network or device power."
                )
                self.debug_log(f"{device['name']} check_devices exception: {e!r}")

    # =====================================================
    # THREAD START
    # =====================================================
    def start_sync(self):
        self.sync_button.config(state="disabled")
        thread = threading.Thread(target=self.sync)
        thread.start()

    # =====================================================
    # FRIENDLY ERROR MAPPER
    # =====================================================
    def friendly_error(self, error):
        error = str(error).lower()

        if "timeout" in error:
            return "Device is not responding. Please try again."
        if "refused" in error:
            return "Connection refused by device."
        if "forcibly closed" in error or "connection aborted" in error or "reset" in error:
            return ("Server closed the connection mid-upload — likely a payload too large "
                    "or a server-side crash. Try a smaller batch size or check server logs.")
        if "http" in error:
            return "Server is not reachable. Please check internet."
        if "json" in error:
            return "Invalid server response received."
        return "Something went wrong. Please contact support."

    # =====================================================
    # FETCH ATTENDANCE FROM A SINGLE DEVICE
    # =====================================================
    def fetch_from_device(self, device):
        """Connect to a single device and return its attendance records
        tagged with the source device. Returns [] on failure and logs
        the error instead of raising, so one bad device doesn't block
        the other."""
        records = []
        try:
            zk = make_zk(device, timeout=10)
            conn = zk.connect()
            self.log_insert(f"Connected to {device['name']} ({device['ip']})")

            attendance = conn.get_attendance()
            self.log_insert(f"{device['name']}: {len(attendance)} records fetched")

            for log in attendance:
                records.append({
                    "personnel_id": log.user_id,
                    "event_time": str(log.timestamp),
                    "status": log.status,
                    "device": device["name"],
                    "device_ip": device["ip"],
                })

            conn.disconnect()

        except Exception as e:
            friendly = self.friendly_error(e)
            self.log_insert(f"{device['name']} ERROR: {repr(e)}")
            self.log_insert(f"{device['name']}: {friendly}")
            self.debug_log(f"{device['name']} traceback:\n{traceback.format_exc()}")

        return records

    # =====================================================
    # DEDUPLICATE MERGED RECORDS
    # =====================================================
    def dedupe(self, records):
        """Some devices/users may double-log the same punch; drop exact
        duplicates on (personnel_id, event_time, status) while keeping
        the device info of the first occurrence."""
        seen = set()
        unique = []
        for r in records:
            key = (r["personnel_id"], r["event_time"], r["status"])
            if key not in seen:
                seen.add(key)
                unique.append(r)
        return unique

    # =====================================================
    # UPLOAD (batched, with retries + verbose debug logging)
    # =====================================================
    def upload_batch(self, batch, batch_num, total_batches):
        """POST a single batch, retrying on transient connection errors
        with exponential backoff. Returns True on success, False if all
        retries were exhausted."""
        payload = {"records": batch}
        payload_bytes = len(json.dumps(payload).encode("utf-8"))

        for attempt in range(1, MAX_RETRIES + 1):
            start = time.time()
            try:
                self.debug_log(
                    f"Batch {batch_num}/{total_batches} attempt {attempt}: "
                    f"{len(batch)} records, {payload_bytes / 1024:.1f} KB"
                )

                res = requests.post(
                    API_URL,
                    json=payload,
                    headers={
                        "X-DEVICE-KEY": "ZK-SYNC-123",
                        "Content-Type": "application/json",
                        "Accept": "application/json"
                    },
                    timeout=REQUEST_TIMEOUT
                )

                elapsed = time.time() - start
                self.debug_log(
                    f"Batch {batch_num}/{total_batches} -> HTTP {res.status_code} "
                    f"in {elapsed:.2f}s"
                )

                if not res.ok:
                    # Log a preview of the response body — this is usually
                    # where the real server-side error message is (e.g.
                    # a Laravel validation error or stack trace).
                    body_preview = res.text[:500]
                    self.log_insert(
                        f"Batch {batch_num}/{total_batches} failed: HTTP {res.status_code}"
                    )
                    self.debug_log(f"Response body preview: {body_preview}")
                    if self.debug_mode.get():
                        self.save_debug_dump(
                            f"batch_{batch_num}_response_{res.status_code}.txt",
                            res.text
                        )
                    raise Exception(f"HTTP {res.status_code}")

                self.log_insert(
                    f"Batch {batch_num}/{total_batches} uploaded "
                    f"({len(batch)} records, {elapsed:.2f}s)"
                )
                return True

            except Exception as e:
                elapsed = time.time() - start
                self.log_insert(
                    f"Batch {batch_num}/{total_batches} attempt {attempt}/{MAX_RETRIES} "
                    f"failed after {elapsed:.2f}s: {e!r}"
                )
                self.debug_log(f"Traceback:\n{traceback.format_exc()}")

                if self.debug_mode.get():
                    self.save_debug_dump(f"batch_{batch_num}_payload.json", payload)

                if attempt < MAX_RETRIES:
                    wait = RETRY_BACKOFF_SECONDS * attempt
                    self.log_insert(f"Retrying batch {batch_num} in {wait}s...")
                    time.sleep(wait)
                else:
                    self.log_insert(
                        f"Batch {batch_num}/{total_batches}: giving up after "
                        f"{MAX_RETRIES} attempts."
                    )
                    return False

        return False

    def upload_records(self, records):
        """Split records into batches and upload sequentially. Returns
        (successful_count, failed_batches) so the caller can report a
        precise partial-failure summary instead of an all-or-nothing
        success/fail."""
        batches = [records[i:i + BATCH_SIZE] for i in range(0, len(records), BATCH_SIZE)]
        total_batches = len(batches)
        self.log_insert(
            f"Uploading {len(records)} records in {total_batches} batch(es) "
            f"of up to {BATCH_SIZE} records each"
        )

        successful = 0
        failed_batches = []

        for idx, batch in enumerate(batches, start=1):
            ok = self.upload_batch(batch, idx, total_batches)
            if ok:
                successful += len(batch)
            else:
                failed_batches.append(idx)

            # progress across the 60 -> 90 range of the overall bar
            self.progress['value'] = 60 + int(30 * idx / total_batches)

        return successful, failed_batches

    # =====================================================
    # SYNC LOGIC (both devices -> merge -> upload)
    # =====================================================
    def sync(self):
        try:
            self.progress['value'] = 5
            self.log_insert("Starting synchronization...")
            if self.debug_mode.get():
                self.log_insert(f"Debug mode ON — logging to {DEBUG_LOG_FILE}")

            all_records = []
            step = 40 // max(len(DEVICES), 1)

            for i, device in enumerate(DEVICES):
                self.log_insert(f"--- {device['name']} ---")
                device_records = self.fetch_from_device(device)
                all_records.extend(device_records)
                self.progress['value'] = 10 + step * (i + 1)

            if not all_records:
                self.log_insert("No records fetched from any device. Aborting upload.")
                self.progress['value'] = 0
                return

            merged = self.dedupe(all_records)
            self.log_insert(
                f"Merged {len(all_records)} records from {len(DEVICES)} device(s) "
                f"into {len(merged)} unique records"
            )

            if self.debug_mode.get():
                self.save_debug_dump("last_merged_payload.json", {"records": merged})

            self.progress['value'] = 60
            successful, failed_batches = self.upload_records(merged)

            self.progress['value'] = 95
            self.log_insert("Processing server response...")

            if failed_batches:
                self.progress['value'] = 0
                self.log_insert(
                    f"Sync finished with errors: {successful}/{len(merged)} records "
                    f"uploaded. Failed batch(es): {failed_batches}. "
                    f"See debug dumps for details."
                )
            else:
                self.progress['value'] = 100
                self.log_insert(
                    f"Synchronization completed successfully ✔ "
                    f"({successful}/{len(merged)} records uploaded)"
                )

        except Exception as e:
            self.progress['value'] = 0
            friendly = self.friendly_error(e)
            self.log_insert(f"REAL ERROR: {repr(e)}")
            self.log_insert(f"Error: {friendly}")
            self.debug_log(f"Traceback:\n{traceback.format_exc()}")

        finally:
            self.sync_button.config(state="normal")


# =====================================================
# RUN APP
# =====================================================
if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    root.mainloop()