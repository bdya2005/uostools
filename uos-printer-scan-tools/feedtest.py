#!/usr/bin/env python3
"""
Standalone ADF feed test for Fujitsu fi-6130Z.

Sends ONLY the OBJECT_POSITION (0x31) SCSI command with action=OP_Feed(0x01)
directly over USB bulk endpoints, bypassing SANE entirely.

If the ADF rollers turn and paper is pulled in, the feed mechanism is healthy
and the lamp circuit is the sole failure. If nothing moves, the feed mechanism
or its sensor is also faulty.

Protocol framing replicated from sane-backends backend/fujitsu.c do_usb_cmd():
  command: 31 bytes, [0]=0x43 USB_COMMAND_CODE, CDB copied at offset 0x13
  status:  13 bytes, byte[0x09] = SCSI status (0=good, 2=check cond, 8=busy)
           bytes beyond 0x0A hold residue info
"""
import ctypes, time, sys, struct

VID, PID = 0x04C5, 0x11F3
EP_OUT, EP_IN = 0x02, 0x81

USB_COMMAND_CODE = 0x43
USB_COMMAND_LEN = 0x1F
USB_COMMAND_OFFSET = 0x13
USB_STATUS_LEN = 0x0D
USB_STATUS_OFFSET = 0x09

OBJECT_POSITION_code = 0x31
OP_Feed = 0x01

lib = ctypes.CDLL("libusb-1.0.so.0")

class DevHandle(ctypes.Structure):
    _fields_ = [("_dummy", ctypes.c_void_p)]

lib.libusb_init.argtypes = [ctypes.POINTER(ctypes.c_void_p)]
lib.libusb_init.restype = ctypes.c_int
lib.libusb_open.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
lib.libusb_open.restype = ctypes.c_int
lib.libusb_claim_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
lib.libusb_claim_interface.restype = ctypes.c_int
lib.libusb_release_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
lib.libusb_release_interface.restype = ctypes.c_int
lib.libusb_close.argtypes = [ctypes.c_void_p]
lib.libusb_exit.argtypes = [ctypes.c_void_p]
lib.libusb_get_device_list.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))]
lib.libusb_get_device_list.restype = ctypes.c_ssize_t
lib.libusb_free_device_list.argtypes = [ctypes.POINTER(ctypes.c_void_p), ctypes.c_int]
lib.libusb_get_device_descriptor.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
lib.libusb_get_device_descriptor.restype = ctypes.c_int
lib.libusb_bulk_transfer.argtypes = [
    ctypes.c_void_p, ctypes.c_ubyte, ctypes.POINTER(ctypes.c_ubyte),
    ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.c_uint]
lib.libusb_bulk_transfer.restype = ctypes.c_int
lib.libusb_error_name.argtypes = [ctypes.c_int]
lib.libusb_error_name.restype = ctypes.c_char_p


def hx(b):
    """space separated hex, compatible with older python"""
    if isinstance(b, (bytes, bytearray)):
        return " ".join("%02x" % x for x in b)
    return str(b)

def errstr(r):
    return lib.libusb_error_name(r).decode()


def find_device(ctx):
    lst = ctypes.POINTER(ctypes.c_void_p)()
    n = lib.libusb_get_device_list(ctx, ctypes.byref(lst))
    if n < 0:
        raise RuntimeError("get_device_list failed: " + errstr(n))
    target = None
    for i in range(n):
        dev = lst[i]
        desc = (ctypes.c_ubyte * 18)()
        if lib.libusb_get_device_descriptor(dev, desc) == 0:
            vid = struct.unpack_from("<H", bytes(desc), 8)[0]
            pid = struct.unpack_from("<H", bytes(desc), 10)[0]
            if vid == VID and pid == PID and target is None:
                target = dev
    if target is not None:
        # retain a reference before freeing the list
        ref = ctypes.c_void_p(target)
        lib.libusb_free_device_list(lst, 1)
        return ref
    lib.libusb_free_device_list(lst, 1)
    return None


def bulk_write(h, data, timeout=30000):
    buf = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    transferred = ctypes.c_int(0)
    r = lib.libusb_bulk_transfer(h, EP_OUT, buf, len(data),
                                 ctypes.byref(transferred), timeout)
    return r, transferred.value


def bulk_read(h, length, timeout=30000):
    buf = (ctypes.c_ubyte * length)()
    transferred = ctypes.c_int(0)
    r = lib.libusb_bulk_transfer(h, EP_IN, buf, length,
                                 ctypes.byref(transferred), timeout)
    return r, bytes(buf[:transferred.value]), transferred.value


def do_cmd(h, cdb, label, in_len=0, timeout=30000):
    print("  --- %s ---" % label)
    print("  CDB: " + hx(cdb))

    frame = bytearray(USB_COMMAND_LEN)
    frame[0] = USB_COMMAND_CODE
    frame[USB_COMMAND_OFFSET:USB_COMMAND_OFFSET + len(cdb)] = cdb

    r, n = bulk_write(h, bytes(frame), timeout)
    print("  cmd  -> ret=%s wrote=%d/%d" % (errstr(r), n, USB_COMMAND_LEN))
    if r != 0:
        return None

    if in_len:
        r, data, n = bulk_read(h, in_len, timeout)
        print("  in   <- ret=%s read=%d" % (errstr(r), n))
        if n:
            print("  data:  " + hx(data))

    r, st, n = bulk_read(h, USB_STATUS_LEN, timeout)
    print("  stat <- ret=%s read=%d bytes=%s" % (errstr(r), n, hx(st)))
    if r == 0 and n >= USB_STATUS_LEN:
        status = st[USB_STATUS_OFFSET]
        names = {0: "GOOD", 2: "CHECK CONDITION", 8: "BUSY"}
        print("  SCSI status = %d (%s)" % (status, names.get(status, "other")))
        return status
    return None


def do_hw_status(h):
    """GET_HW_STATUS (0xc2), 12 byte reply; decode panel error code + sensors"""
    cdb = bytearray(10)
    cdb[0] = 0xC2
    cdb[7] = 0x00
    cdb[8] = 0x0C          # allocation length 12, big endian
    st = do_cmd(h, bytes(cdb), "GET_HW_STATUS", in_len=12)
    return st

def request_sense(h):
    # REQUEST_SENSE, alloc len 0x12
    cdb = bytes([0x03, 0, 0, 0, 0x12, 0])
    do_cmd(h, cdb, "REQUEST_SENSE", in_len=0x12)


def main():
    ctx = ctypes.c_void_p()
    r = lib.libusb_init(ctypes.byref(ctx))
    if r != 0:
        print("libusb_init failed: " + errstr(r))
        return 1

    dev = find_device(ctx)
    if dev is None:
        print("device %04x:%04x not found on bus" % (VID, PID))
        lib.libusb_exit(ctx)
        return 1

    h = ctypes.c_void_p()
    r = lib.libusb_open(dev, ctypes.byref(h))
    if r != 0:
        print("libusb_open failed: " + errstr(r))
        lib.libusb_exit(ctx)
        return 1

    r = lib.libusb_claim_interface(h, 0)
    if r != 0:
        print("claim_interface failed: " + errstr(r))
        lib.libusb_close(h)
        lib.libusb_exit(ctx)
        return 1

    print("== standalone ADF feed test (no SANE, no lamp) ==")
    try:
        print("\n[1] baseline: TEST UNIT READY")
        do_cmd(h, bytes([0x00, 0, 0, 0, 0, 0]), "TEST UNIT READY")

        print("\n[2] read hardware status (GET_HW_STATUS)")
        do_hw_status(h)

        print("\n[3] FEED: OBJECT_POSITION action=OP_Feed(1)")
        st = do_cmd(h, bytes([OBJECT_POSITION_code, OP_Feed, 0, 0, 0, 0,
                              0, 0, 0, 0]), "OBJECT_POSITION FEED")
        if st == 2:
            print()
            request_sense(h)

        print("\n[4] watch for paper movement (8 s)")
        for i in range(8):
            time.sleep(1)
            print("    ... %ds" % (i + 1))

        print("\n[5] read hardware status again (top-edge sensor)")
        do_hw_status(h)
    finally:
        lib.libusb_release_interface(h, 0)
        lib.libusb_close(h)
        lib.libusb_exit(ctx)

    print("\n== test complete ==")
    return 0


if __name__ == "__main__":
    sys.exit(main())
