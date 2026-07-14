import cv2
import time
from datetime import datetime
from database import save
import config_manager  # type: ignore # baca config.json (bisa reload tanpa restart)

# =========================================
# PENGATURAN MONITORING
# =========================================
CHECK_DURATION = 5       # lama membaca stream untuk hitung fps
LOOP_DELAY = 5           # jeda antar putaran monitoring
MIN_FPS_STABLE = 5       # di bawah ini dianggap UNSTABLE

def check_stream(cam):
    """
    Cek 1 kamera:
    - buka stream
    - hitung connect_time
    - baca frame selama CHECK_DURATION detik
    - hitung fps
    - tentukan status ONLINE / UNSTABLE / OFFLINE / ERROR
    - simpan ke database
    """
    name = cam["name"]
    url = cam["url"]
    region = cam.get("region", "Lainnya")

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"\n[{now}] Cek {name} ({region})")

    status = "OFFLINE"
    reconnect = 1
    fps = 0.0
    connect_time = 0.0
    cap = None

    try:
        # =========================================
        # COBA BUKA STREAM
        # =========================================
        t0 = time.time()
        cap = cv2.VideoCapture(url)
        connect_time = round(time.time() - t0, 2)

        if not cap.isOpened():
            status = "OFFLINE"
            reconnect = 1
            fps = 0.0

            print(f"{region} | {name} | {status} | connect_time={connect_time}s | fps={fps}")
            save((now, region, name, connect_time, fps, status, reconnect))
            return

        # =========================================
        # BACA FRAME SELAMA BEBERAPA DETIK
        # =========================================
        start = time.time()
        frame_count = 0
        fail_count = 0

        while time.time() - start < CHECK_DURATION:
            ret, frame = cap.read()

            if ret and frame is not None:
                frame_count += 1
            else:
                fail_count += 1
                time.sleep(0.1)

        elapsed = time.time() - start
        fps = round(frame_count / elapsed, 2) if elapsed > 0 else 0.0

        # =========================================
        # TENTUKAN STATUS
        # =========================================
        if frame_count == 0:
            status = "OFFLINE"
            reconnect = 1
        elif fail_count > 0:
            status = "UNSTABLE"
            reconnect = 1
        elif fps < MIN_FPS_STABLE:
            status = "UNSTABLE"
            reconnect = 1
        else:
            status = "ONLINE"
            reconnect = 0

        print(
            f"{region} | {name} | {status} | "
            f"connect_time={connect_time}s | fps={fps} | fail={fail_count}"
        )

        save((now, region, name, connect_time, fps, status, reconnect))

    except Exception as e:
        print(f"{region} | {name} | ERROR | {e}")
        try:
            save((now, region, name, -1, 0, "ERROR", 1))
        except Exception:
            pass

    finally:
        if cap is not None:
            cap.release()


def main():
    print("=" * 70)
    print("MONITORING CCTV RTMP DIMULAI")
    print("=" * 70)

    while True:
        # baca ulang config.json tiap putaran, supaya kamera yang baru
        # ditambah lewat halaman web "Kelola Kamera" otomatis ikut dimonitor.
        # Kamera yang dinonaktifkan (enabled=False) dilewati supaya tidak
        # membuang waktu/koneksi dan tidak mengotori data uptime.
        camera_list = config_manager.load_enabled_config()

        skipped = len(config_manager.load_config()) - len(camera_list)
        if skipped > 0:
            print(f"[INFO] Melewati {skipped} kamera nonaktif")

        for cam in camera_list:
            check_stream(cam)

        print(f"\nMenunggu {LOOP_DELAY} detik sebelum pengecekan berikutnya...\n")
        time.sleep(LOOP_DELAY)


if __name__ == "__main__":
    main()