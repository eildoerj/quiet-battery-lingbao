"""Multi-collection HID report monitor (identification / passive battery sniffing)."""
import ctypes
import io
import sys
import threading
import time

sys.path.insert(0, r"C:\Users\jh\Documents\deepseek-harness\default-workspace\tools")
import hidprobe as H

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

TARGETS = [
    # (label, vid, pid, usage_page, usage)
    ("1D57.mouse", 0x1D57, 0xFA60, 0x0001, 0x0002),
    ("1D57.kbd", 0x1D57, 0xFA60, 0x0001, 0x0006),
    ("1D57.0A", 0x1D57, 0xFA60, 0x000A, 0x0000),
    ("3554.mouse", 0x3554, 0xFA09, 0x0001, 0x0002),
    ("3554.kbd", 0x3554, 0xFA09, 0x0001, 0x0006),
    ("3554.FF02", 0x3554, 0xFA09, 0xFF02, 0x0002),
    ("413D.FF7A", 0x413D, 0x2106, 0xFF7A, 0x0001),
    ("291D.consumer", 0x291D, 0x385D, 0x000C, 0x0001),
]


def run(label, path, length, seconds, out, lock):
    try:
        h = H.open_dev(path)
    except OSError as e:
        with lock:
            out.write(f"[{label}] open failed: {e}\n")
        return
    ev = H.kernel32.CreateEventW(None, True, False, None)
    buf = ctypes.create_string_buffer(max(length, 64))
    end = time.time() + seconds
    try:
        while time.time() < end:
            data, err = H.wait_read(h, ev, buf, max(length, 64), 300)
            if data:
                with lock:
                    out.write(f"{time.time():.3f} [{label}] {data.hex(' ')}\n")
                    out.flush()
    finally:
        H.kernel32.CloseHandle(ev)
        H.kernel32.CloseHandle(h)


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 45
    cols = H.enumerate_hid()
    log = open(r"C:\Users\jh\Documents\deepseek-harness\default-workspace\validation\monitor.log",
               "w", encoding="utf-8")
    lock = threading.Lock()
    threads = []
    for label, vid, pid, up, u in TARGETS:
        matches = list(H.find(cols, vid, pid, up, u))
        if not matches:
            log.write(f"[{label}] not found\n")
            continue
        c = matches[0]
        log.write(f"[{label}] {c['path']} in={c.get('input_len')} out={c.get('output_len')} feat={c.get('feature_len')}\n")
        t = threading.Thread(target=run, args=(label, c["path"], c.get("input_len") or 64, seconds, log, lock),
                             daemon=True)
        t.start()
        threads.append(t)
    log.flush()
    print("monitoring", seconds, "s; start actions now")
    for t in threads:
        t.join()
    log.close()
    print("done")


if __name__ == "__main__":
    main()
