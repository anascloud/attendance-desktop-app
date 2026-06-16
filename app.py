import tkinter as tk
from tkinter import ttk
from zk import ZK
import requests
import threading

DEVICE_IP = "192.168.10.79"
PASSWORD = 2837

API_URL = "https://portal.hbdservices.com/api/attendance/sync"

class App:
    def __init__(self, root):
        self.root = root
        self.root.title("HR Sync Manager")
        self.root.geometry("600x500")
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

        # ================= STATUS =================
        self.status = tk.StringVar(value="Checking device...")

        self.status_label = tk.Label(
            root,
            textvariable=self.status,
            bg="#ffffff",
            fg="#334155",
            font=("Segoe UI", 11, "bold"),
            padx=15,
            pady=10,
            relief="solid",
            bd=1
        )
        self.status_label.pack(pady=10, fill="x", padx=20)

        # ================= PROGRESS =================
        self.progress = ttk.Progressbar(root, length=500, mode='determinate')
        self.progress.pack(pady=10, padx=20)

        # ================= LOG =================
        self.log = tk.Text(
            root,
            height=18,
            bg="#ffffff",
            fg="#0f172a",
            font=("Consolas", 10),
            relief="solid",
            bd=1
        )
        self.log.pack(fill="both", expand=True, padx=20, pady=10)

        # ================= STYLE =================
        style = ttk.Style()
        style.theme_use("default")
        style.configure("TProgressbar", troughcolor="#e2e8f0", background="#3b82f6")

        # ================= INIT =================
        self.check_device()

        # AUTO SYNC ON START
        self.root.after(1500, self.start_sync)

    # =====================================================
    # DEVICE CHECK
    # =====================================================
    def check_device(self):
        try:
            zk = ZK(DEVICE_IP, port=4370, timeout=5, password=PASSWORD)
            conn = zk.connect()
            conn.disconnect()

            self.status.set("Device Connected ✓")
        except Exception:
            self.status.set("Device Not Reachable ⚠ Please check connection")
            self.log_insert("Unable to reach device. Check network or device power.")

    # =====================================================
    # THREAD START
    # =====================================================
    def start_sync(self):
        thread = threading.Thread(target=self.sync)
        thread.start()

    # =====================================================
    # LOG WRITER
    # =====================================================
    def log_insert(self, msg):
        self.log.insert(tk.END, msg + "\n")
        self.log.see(tk.END)

    # =====================================================
    # FRIENDLY ERROR MAPPER
    # =====================================================
    def friendly_error(self, error):
        error = str(error).lower()

        if "timeout" in error:
            return "Device is not responding. Please try again."
        if "refused" in error:
            return "Connection refused by device."
        if "http" in error:
            return "Server is not reachable. Please check internet."
        if "json" in error:
            return "Invalid server response received."
        return "Something went wrong. Please contact support."

    # =====================================================
    # SYNC LOGIC
    # =====================================================
    def sync(self):
        try:
            self.progress['value'] = 10
            self.log_insert("Starting synchronization...")

            zk = ZK(DEVICE_IP, port=4370, timeout=10, password=PASSWORD)
            conn = zk.connect()

            self.progress['value'] = 30
            self.log_insert("Connected to biometric device")

            attendance = conn.get_attendance()
            self.log_insert(f"{len(attendance)} records fetched")

            data = []
            for log in attendance:
                data.append({
                    "user_id": log.user_id,
                    "timestamp": str(log.timestamp),
                    "status": log.status
                })

            self.progress['value'] = 60
            self.log_insert("Uploading records...")

            res = requests.post(
                API_URL,
                json={
                    "records": data
                },
                headers={
                    "X-DEVICE-KEY": "ZK-SYNC-123",
                    "Content-Type": "application/json",
                    "Accept": "application/json"
                },
                timeout=30
            )

            if not res.ok:
                raise Exception(f"HTTP {res.status_code}")

            self.progress['value'] = 85
            self.log_insert("Processing server response...")

            conn.disconnect()

            self.progress['value'] = 100
            self.log_insert("Synchronization completed successfully ✔")

        except Exception as e:
            self.progress['value'] = 0
            friendly = self.friendly_error(e)
            self.log_insert(f"REAL ERROR: {repr(e)}")
            # self.log_insert(f"Error: {friendly}")


# =====================================================
# RUN APP
# =====================================================
if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    root.mainloop()