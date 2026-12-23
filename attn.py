from zk import ZK
import requests

# zk = ZK('192.168.10.79', port=4370, timeout=5, password=2837)
zk = ZK('192.168.10.170', port=4370, timeout=5, password=12345)
# zk = ZK('45.248.148.76', port=4371, timeout=5, password=12345)

try:
    conn = zk.connect()
    attendance = conn.get_attendance()

    data = []

    for log in attendance:
        data.append({
            "personnel_id": log.user_id,
            "event_time": str(log.timestamp)
        })

    print(data)

    conn.disconnect()

    headers = {
        "X-DEVICE-KEY": "ZK-SYNC-123"
    }

    res = requests.post(
        "https://portal.hbdservices.com/api/attendance/sync",
        json={"test": 1},
        headers={"X-DEVICE-KEY": "ZK-SYNC-123"},
        timeout=30
    )

    print(res.status_code, res.text)

except Exception as e:
    print("Failed:", e)