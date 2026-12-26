"""Build a media-key image from the Yiser-J6 stock flash dump. Writes a file, never the ring.

Usage: python patch_media_keys.py STOCK_DUMP.bin CHIP_KEY OUT.bin

CHIP_KEY is the key jl-uboot-tool reports for your chip, for example 0x1234. The script stops
if the dump is not the exact firmware it was written for.

Makes every button send real keys (no screen touches), adds rewind, fast forward and call to
the keys the ring reports, removes the centre button's double-press wait, and stops the ring
declaring letter keys.
"""
import struct
import sys

CHIP_KEY = int(sys.argv[2], 0) if len(sys.argv) == 4 else sys.exit(__doc__)
AREA, AREA_END = 0x2000, 0x23E00          # encrypted app area, whole 32-byte blocks
APP, APP_SIZE, APP_BASE = 0x2120, 133628, 0x1E00120
TABLES = (0x1E12E70, 0x1E13404)           # mouse set, touch set
RELEASE = 0xC
# step codes; four of them send a different key because of REPORT_MAP below
PLAY, NEXT, PREV, VOL_DOWN, VOL_UP = 4, 6, 7, 8, 9
REWIND, ASSIST, FORWARD, CALL = 5, 0xA, 0xB, 0x10    # stock: Voice Command, Home, Back, Mute
# table entry: step codes to press, one after the other
ACTIONS = {
    0: [VOL_DOWN], 1: [VOL_UP],           # up, down
    2: [NEXT], 7: [FORWARD] * 3,          # right: short, hold
    3: [PREV], 8: [REWIND] * 3,           # left: short, hold
    4: [PLAY], 5: [PLAY], 6: [PLAY],      # centre: short, second quick press, hold
    9: [VOL_DOWN], 10: [VOL_UP],          # button 1: alternates, works the camera shutter
    11: [ASSIST], 14: [CALL], 15: [],      # button 2: short, hold, release after a hold
    12: [], 13: [], 16: [],               # unused, or arrow pressed while button 2 is held
}
PRESS_MS, GAP_MS, REPEAT_GAP_MS = 35, 35, 120
# report map edits, in both maps: (addresses, stock bytes, new bytes)
REPORT_MAP = (
    ((0x1E129BB, 0x1E12A5B), '0a2302', '0acb01'),   # Home -> Assistant
    ((0x1E129E5, 0x1E12A85), '09cf', '09b4'),       # Voice Command -> Rewind
    ((0x1E129C7, 0x1E12A67), '0a2402', '0ab300'),   # Back -> Fast Forward
    ((0x1E129DF, 0x1E12A7F), '09e2', '098c'),       # Mute -> Call
    # keyboard: no letter keys declared, so the phone keeps its on-screen keyboard
    ((0x1E12930,), '2965', '2903'),
    ((0x1E12AB6,), '29f4', '2903'),
)
# code edits: (address, stock bytes, new bytes)
CODE = (
    # centre button: wait before the short press is sent, 350 ms -> 10 ms
    (0x1E02836, bytes.fromhex('02fb5e01'), bytes.fromhex('02fb0a00')),
)


def crc16(data):
    crc = 0
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ (0x1021 if crc & 0x8000 else 0)) & 0xFFFF
    return crc


def cipher(buf):
    """XOR stream restarted every 32 bytes; the same call encrypts and decrypts."""
    for block in range(AREA, AREA_END, 32):
        key = CHIP_KEY ^ ((block - AREA) >> 2)
        for i in range(block, block + 32):
            buf[i] ^= key & 0xFF
            key = ((key << 1) ^ (0x1021 if key & 0x8000 else 0)) & 0xFFFF


def crcs(img):
    size, = struct.unpack_from('<I', img, AREA + 8)
    return ((0x2022, img[APP:APP + APP_SIZE]), (0x2020, img[0x2022:0x2040]),
            (0x2002, img[AREA + 32:AREA + size]), (0x2000, img[0x2002:0x2020]))


def main():
    stock = open(sys.argv[1], 'rb').read()
    img = bytearray(stock)
    cipher(img)
    for off, data in crcs(img):
        if struct.unpack_from('<H', img, off)[0] != crc16(data):
            sys.exit(f'stock checksum at {off:#x} is wrong: not the expected dump')
    for table in TABLES:
        for entry, codes in ACTIONS.items():
            off = APP + table - APP_BASE + entry * 0x54
            if struct.unpack_from('<H', img, off)[0] != entry:
                sys.exit(f'action table entry {entry} not found at {off:#x}')
            steps = []
            for n, code in enumerate(codes):
                last = n == len(codes) - 1
                steps += [(code, PRESS_MS), (RELEASE, GAP_MS if last else REPEAT_GAP_MS)]
            steps = steps or [(RELEASE, GAP_MS)]
            struct.pack_into('<H', img, off + 2, len(steps))
            for n, (code, ms) in enumerate(steps):
                struct.pack_into('<hhHH', img, off + 4 + 8 * n, 0, 0, code, ms)
    edits = [(addr, bytes.fromhex(old), bytes.fromhex(new))
             for addrs, old, new in REPORT_MAP for addr in addrs]
    for addr, old, new in (*CODE, *edits):
        off = APP + addr - APP_BASE
        if img[off:off + len(old)] != old:
            sys.exit(f'stock bytes not found at {addr:#x}')
        img[off:off + len(new)] = new
    for i in range(4):                    # each checksum covers the one before it
        off, data = crcs(img)[i]
        struct.pack_into('<H', img, off, crc16(data))
    cipher(img)
    changed = [i for i in range(len(img)) if img[i] != stock[i]]
    open(sys.argv[3], 'wb').write(img)
    print(f'{len(changed)} bytes changed, 4 KB sectors:',
          ', '.join(sorted({hex(i & ~0xFFF) for i in changed})))


if __name__ == '__main__':
    main()
