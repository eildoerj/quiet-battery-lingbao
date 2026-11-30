"""Minimal WebHID-like HID probe for Windows using ctypes (no external deps).

Enumerates HID collections (usage page/usage, report lengths, VID/PID) and can
passively read input reports or send a feature/output report.

Usage:
  python hidprobe.py list
  python hidprobe.py listen --vid 1D57 --pid FA60 --upage 0x0A --usage 0x00 --seconds 10
  python hidprobe.py feature --vid 3554 --pid FA09 --upage 0xFF02 --usage 0x02
"""
import ctypes
import ctypes.wintypes as w
import struct
import sys
import time
import io
import argparse
import json

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
setupapi = ctypes.WinDLL("setupapi", use_last_error=True)
hid = ctypes.WinDLL("hid", use_last_error=True)

GENERIC_READ = 0x80000000
GENERIC_WRITE = 0x40000000
FILE_SHARE_READ = 0x00000001
FILE_SHARE_WRITE = 0x00000002
OPEN_EXISTING = 3
FILE_FLAG_OVERLAPPED = 0x40000000
DIGCF_PRESENT = 0x02
DIGCF_DEVICEINTERFACE = 0x10
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_NO_MORE_ITEMS = 259
WAIT_OBJECT_0 = 0
WAIT_TIMEOUT = 258
HIDP_STATUS_SUCCESS = 0x00110000


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", w.DWORD),
        ("Data2", w.WORD),
        ("Data3", w.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]

    def __str__(self):
        return "{%08X-%04X-%04X-%s}" % (
            self.Data1, self.Data2, self.Data3,
            "".join("%02X" % b for b in self.Data4),
        )


class SP_DEVICE_INTERFACE_DATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", w.DWORD),
        ("InterfaceClassGuid", GUID),
        ("Flags", w.DWORD),
        ("Reserved", ctypes.POINTER(ctypes.c_ulong)),
    ]


class SP_DEVICE_INTERFACE_DETAIL_DATA_W(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("DevicePath", ctypes.c_wchar * 1)]


class HIDD_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("Size", w.ULONG),
        ("VendorID", w.USHORT),
        ("ProductID", w.USHORT),
        ("VersionNumber", w.USHORT),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", w.USHORT),
        ("UsagePage", w.USHORT),
        ("InputReportByteLength", w.USHORT),
        ("OutputReportByteLength", w.USHORT),
        ("FeatureReportByteLength", w.USHORT),
        ("Reserved", w.USHORT * 17),
        ("NumberLinkCollectionNodes", w.USHORT),
        ("NumberInputButtonCaps", w.USHORT),
        ("NumberInputValueCaps", w.USHORT),
        ("NumberInputDataIndices", w.USHORT),
        ("NumberOutputButtonCaps", w.USHORT),
        ("NumberOutputValueCaps", w.USHORT),
        ("NumberOutputDataIndices", w.USHORT),
        ("NumberFeatureButtonCaps", w.USHORT),
        ("NumberFeatureValueCaps", w.USHORT),
        ("NumberFeatureDataIndices", w.USHORT),
    ]


class OVERLAPPED(ctypes.Structure):
    _fields_ = [
        ("Internal", ctypes.c_void_p),
        ("InternalHigh", ctypes.c_void_p),
        ("Offset", w.DWORD),
        ("OffsetHigh", w.DWORD),
        ("hEvent", w.HANDLE),
    ]


setupapi.SetupDiGetClassDevsW.restype = w.HANDLE
setupapi.SetupDiGetClassDevsW.argtypes = [ctypes.POINTER(GUID), w.LPCWSTR, w.HWND, w.DWORD]
setupapi.SetupDiEnumDeviceInterfaces.argtypes = [
    w.HANDLE, ctypes.c_void_p, ctypes.POINTER(GUID), w.DWORD,
    ctypes.POINTER(SP_DEVICE_INTERFACE_DATA)]
setupapi.SetupDiGetDeviceInterfaceDetailW.argtypes = [
    w.HANDLE, ctypes.POINTER(SP_DEVICE_INTERFACE_DATA), ctypes.c_void_p, w.DWORD,
    ctypes.POINTER(w.DWORD), ctypes.c_void_p]
setupapi.SetupDiDestroyDeviceInfoList.argtypes = [w.HANDLE]

kernel32.CreateFileW.restype = w.HANDLE
kernel32.CreateFileW.argtypes = [
    w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.HANDLE]
kernel32.CloseHandle.argtypes = [w.HANDLE]
kernel32.CreateEventW.restype = w.HANDLE
kernel32.CreateEventW.argtypes = [ctypes.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR]
kernel32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
kernel32.GetOverlappedResult.argtypes = [
    w.HANDLE, ctypes.POINTER(OVERLAPPED), ctypes.POINTER(w.DWORD), w.BOOL]
kernel32.CancelIoEx.argtypes = [w.HANDLE, ctypes.POINTER(OVERLAPPED)]
kernel32.ReadFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD),
                              ctypes.POINTER(OVERLAPPED)]
kernel32.WriteFile.argtypes = [w.HANDLE, ctypes.c_void_p, w.DWORD, ctypes.POINTER(w.DWORD),
                               ctypes.POINTER(OVERLAPPED)]

hid.HidD_GetHidGuid.argtypes = [ctypes.POINTER(GUID)]
hid.HidD_GetAttributes.argtypes = [w.HANDLE, ctypes.POINTER(HIDD_ATTRIBUTES)]
hid.HidD_GetPreparsedData.argtypes = [w.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
hid.HidD_FreePreparsedData.argtypes = [ctypes.c_void_p]
hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.POINTER(HIDP_CAPS)]
hid.HidD_GetProductString.argtypes = [w.HANDLE, ctypes.c_void_p, w.ULONG]
hid.HidD_GetManufacturerString.argtypes = [w.HANDLE, ctypes.c_void_p, w.ULONG]
hid.HidD_GetFeature.argtypes = [w.HANDLE, ctypes.c_void_p, w.ULONG]
hid.HidD_SetFeature.argtypes = [w.HANDLE, ctypes.c_void_p, w.ULONG]
hid.HidD_SetNumInputBuffers.argtypes = [w.HANDLE, w.ULONG]


def hid_guid():
    g = GUID()
    hid.HidD_GetHidGuid(ctypes.byref(g))
    return g


def enumerate_hid():
    guid = hid_guid()
    info = setupapi.SetupDiGetClassDevsW(
        ctypes.byref(guid), None, None, DIGCF_PRESENT | DIGCF_DEVICEINTERFACE)
    if info == w.HANDLE(-1).value or info is None:
        raise ctypes.WinError(ctypes.get_last_error())
    out = []
    index = 0
    while True:
        did = SP_DEVICE_INTERFACE_DATA()
        did.cbSize = ctypes.sizeof(SP_DEVICE_INTERFACE_DATA)
        if not setupapi.SetupDiEnumDeviceInterfaces(
                info, None, ctypes.byref(guid), index, ctypes.byref(did)):
            err = ctypes.get_last_error()
            if err == ERROR_NO_MORE_ITEMS:
                break
            raise ctypes.WinError(err)
        index += 1
        required = w.DWORD(0)
        setupapi.SetupDiGetDeviceInterfaceDetailW(
            info, ctypes.byref(did), None, 0, ctypes.byref(required), None)
        buf = ctypes.create_string_buffer(required.value)
        struct.pack_into("I", buf, 0, 8 if ctypes.sizeof(ctypes.c_void_p) == 8 else 6)
        if not setupapi.SetupDiGetDeviceInterfaceDetailW(
                info, ctypes.byref(did), buf, required.value, ctypes.byref(required), None):
            continue
        path = ctypes.wstring_at(ctypes.addressof(buf) + 4)
        rec = probe_path(path)
        if rec:
            out.append(rec)
    setupapi.SetupDiDestroyDeviceInfoList(info)
    return out


def probe_path(path):
    h = kernel32.CreateFileW(path, 0, FILE_SHARE_READ | FILE_SHARE_WRITE, None,
                             OPEN_EXISTING, 0, None)
    if h == w.HANDLE(-1).value:
        return {"path": path, "open_error": ctypes.get_last_error()}
    rec = {"path": path}
    try:
        attrs = HIDD_ATTRIBUTES()
        attrs.Size = ctypes.sizeof(HIDD_ATTRIBUTES)
        if hid.HidD_GetAttributes(h, ctypes.byref(attrs)):
            rec["vid"] = attrs.VendorID
            rec["pid"] = attrs.ProductID
            rec["version"] = attrs.VersionNumber
        pp = ctypes.c_void_p()
        if hid.HidD_GetPreparsedData(h, ctypes.byref(pp)) and pp:
            caps = HIDP_CAPS()
            if hid.HidP_GetCaps(pp, ctypes.byref(caps)) == HIDP_STATUS_SUCCESS:
                rec["usage_page"] = caps.UsagePage
                rec["usage"] = caps.Usage
                rec["input_len"] = caps.InputReportByteLength
                rec["output_len"] = caps.OutputReportByteLength
                rec["feature_len"] = caps.FeatureReportByteLength
            hid.HidD_FreePreparsedData(pp)
        for key, fn in (("product", hid.HidD_GetProductString),
                        ("manufacturer", hid.HidD_GetManufacturerString)):
            b = ctypes.create_string_buffer(512)
            if fn(h, b, 512):
                rec[key] = b.raw.decode("utf-16-le", "ignore").split("\x00")[0]
    finally:
        kernel32.CloseHandle(h)
    return rec


def open_dev(path, read=True, write=False):
    access = (GENERIC_READ if read else 0) | (GENERIC_WRITE if write else 0)
    h = kernel32.CreateFileW(path, access, FILE_SHARE_READ | FILE_SHARE_WRITE, None,
                             OPEN_EXISTING, FILE_FLAG_OVERLAPPED, None)
    if h == w.HANDLE(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    return h


def get_feature(path, report_id, length):
    h = open_dev(path, read=True, write=False)
    try:
        buf = ctypes.create_string_buffer(length)
        buf[0] = bytes([report_id])
        ok = hid.HidD_GetFeature(h, buf, length)
        if not ok:
            return None, ctypes.get_last_error()
        return bytes(buf.raw[:length]), 0
    finally:
        kernel32.CloseHandle(h)


def wait_read(h, ev, buf, length, timeout_ms):
    ov = OVERLAPPED()
    ov.hEvent = ev
    n = w.DWORD(0)
    kernel32.ResetEvent(ev)
    if not kernel32.ReadFile(h, buf, length, ctypes.byref(n), ctypes.byref(ov)):
        err = ctypes.get_last_error()
        if err != 997:  # ERROR_IO_PENDING
            return None, err
    rc = kernel32.WaitForSingleObject(ev, timeout_ms)
    if rc != WAIT_OBJECT_0:
        kernel32.CancelIoEx(h, ctypes.byref(ov))
        kernel32.WaitForSingleObject(ev, 1000)
        return None, 1460
    got = w.DWORD(0)
    if not kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(got), False):
        return None, ctypes.get_last_error()
    return bytes(buf.raw[:got.value]), 0


def listen(path, seconds, length, source="input"):
    h = open_dev(path)
    ev = kernel32.CreateEventW(None, True, False, None)
    buf = ctypes.create_string_buffer(max(length, 64))
    end = time.time() + seconds
    seen = {}
    try:
        while time.time() < end:
            data, err = wait_read(h, ev, buf, max(length, 64), 400)
            if data:
                key = data.hex()
                seen[key] = seen.get(key, 0) + 1
                print(f"{time.strftime('%H:%M:%S')} {source} {len(data):3d} {data.hex(' ')}")
    finally:
        kernel32.CloseHandle(ev)
        kernel32.CloseHandle(h)
    print("--- aggregated")
    for k, v in sorted(seen.items(), key=lambda kv: -kv[1]):
        print(f"x{v:<4d} {k}")


def send_output(path, payload, read_len, timeout_ms=800, do_read=True):
    h = open_dev(path, read=True, write=True)
    ev = kernel32.CreateEventW(None, True, False, None)
    try:
        if do_read:
            rb = ctypes.create_string_buffer(max(read_len, 64))
            kernel32.ResetEvent(ev)
            ov = OVERLAPPED()
            ov.hEvent = ev
            n = w.DWORD(0)
            kernel32.ReadFile(h, rb, max(read_len, 64), ctypes.byref(n), ctypes.byref(ov))
        time.sleep(0.02)
        data = bytes(payload)
        wbuf = ctypes.create_string_buffer(data, len(data))
        wo = OVERLAPPED()
        wo.hEvent = kernel32.CreateEventW(None, True, False, None)
        written = w.DWORD(0)
        ok = kernel32.WriteFile(h, wbuf, len(data), ctypes.byref(written), ctypes.byref(wo))
        if not ok:
            err = ctypes.get_last_error()
            if err != 997:
                print("write error", err)
            else:
                if kernel32.WaitForSingleObject(wo.hEvent, timeout_ms) != WAIT_OBJECT_0:
                    print("write timeout")
                else:
                    kernel32.GetOverlappedResult(h, ctypes.byref(wo), ctypes.byref(written), False)
        print("wrote", written.value, data.hex(" "))
        if do_read:
            rc = kernel32.WaitForSingleObject(ev, timeout_ms)
            if rc != WAIT_OBJECT_0:
                print("read timeout")
                kernel32.CancelIoEx(h, ctypes.byref(ov))
            else:
                got = w.DWORD(0)
                kernel32.GetOverlappedResult(h, ctypes.byref(ov), ctypes.byref(got), False)
                print("read", got.value, rb.raw[:got.value].hex(" "))
        kernel32.CloseHandle(wo.hEvent)
    finally:
        kernel32.CloseHandle(ev)
        kernel32.CloseHandle(h)


def find(cols, vid, pid, upage, usage, interface=None):
    for c in cols:
        if c.get("vid") != vid or c.get("pid") != pid:
            continue
        if upage is not None and c.get("usage_page") != upage:
            continue
        if usage is not None and c.get("usage") != usage:
            continue
        yield c


def parse_hex(s):
    return bytes(int(x, 16) for x in s.replace(",", " ").split())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["list", "listen", "feature", "output"])
    ap.add_argument("--vid", type=lambda s: int(s, 16), default=None)
    ap.add_argument("--pid", type=lambda s: int(s, 16), default=None)
    ap.add_argument("--upage", type=lambda s: int(s, 16), default=None)
    ap.add_argument("--usage", type=lambda s: int(s, 16), default=None)
    ap.add_argument("--seconds", type=float, default=8)
    ap.add_argument("--payload", type=parse_hex, default=None)
    ap.add_argument("--report-id", type=lambda s: int(s, 16), default=0)
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.cmd == "list":
        cols = enumerate_hid()
        for c in cols:
            print(json.dumps(c, ensure_ascii=False))
        return

    cols = enumerate_hid()
    targets = list(find(cols, args.vid, args.pid, args.upage, args.usage))
    if not targets:
        print("no matching collection")
        return
    for c in targets:
        print("target:", json.dumps(c, ensure_ascii=False))
        if args.cmd == "listen":
            listen(c["path"], args.seconds, c.get("input_len") or 64)
        elif args.cmd == "feature":
            length = c.get("feature_len") or 0
            if length == 0:
                print("no feature reports")
                continue
            data, err = get_feature(c["path"], args.report_id, length)
            print("feature", args.report_id, "=>", None if data is None else data.hex(" "), "err", err)
        elif args.cmd == "output":
            if not args.payload:
                print("need --payload")
                return
            send_output(c["path"], args.payload, c.get("input_len") or 64)


if __name__ == "__main__":
    main()
