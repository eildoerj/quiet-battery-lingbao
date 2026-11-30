"""Read-only feature-report scan for one HID collection."""
import sys

sys.path.insert(0, r"C:\Users\jh\Documents\deepseek-harness\default-workspace\tools")
import hidprobe as H  # noqa: E402

vid = int(sys.argv[1], 16)
pid = int(sys.argv[2], 16)
up = int(sys.argv[3], 16)
usage = int(sys.argv[4], 16)

cols = H.enumerate_hid()
targets = list(H.find(cols, vid, pid, up, usage))
if not targets:
    print("no collection")
    raise SystemExit(1)
c = targets[0]
length = c.get("feature_len") or 0
print("feature_len", length, "path", c["path"])
if not length:
    raise SystemExit(1)
for rid in range(0, 32):
    data, err = H.get_feature(c["path"], rid, length)
    if data is None:
        print(f"id {rid:#04x}: err {err}")
        continue
    body = data[1:] if data and data[0] == rid else data
    if any(body):
        print(f"id {rid:#04x}: {data.hex(' ')}")
    else:
        print(f"id {rid:#04x}: (zeros)")
