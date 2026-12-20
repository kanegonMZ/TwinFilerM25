"""Check actual D88 serialization separately from the logical filesystem."""
from pathlib import Path
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
from build import Disk, d88


def decode_mz2500_d88(image):
    """Decode by CHRN and the MZ-2500 interface's physical polarity."""
    logical = {}
    for track in range(160):
        p = struct.unpack_from('<I', image, 0x20 + track * 4)[0]
        for _ in range(16):
            c, h, r, n = image[p:p + 4]
            size = struct.unpack_from('<H', image, p + 14)[0]
            assert n == 1 and size == 256
            lba = (c * 2 + (h ^ 1)) * 16 + r - 1
            assert lba not in logical
            logical[lba] = bytes(v ^ 255 for v in image[p + 16:p + 16 + size])
            p += 16 + size
    return b''.join(logical[i] for i in range(2560))


class DiskTests(unittest.TestCase):
    def test_physical_polarity_against_supplied_basic_disk(self):
        raw = decode_mz2500_d88((ROOT / '参考/Emulator/BASIC-M25 (6Z002).D88').read_bytes())
        self.assertEqual(raw[:7], b'\x01IPLPRO')
        self.assertEqual(raw[15 * 256], 1)
        self.assertEqual(raw[16 * 256], 0x80)
        self.assertEqual(raw[16 * 256 + 32], 1)
        self.assertEqual(raw[16 * 256 + 33:16 * 256 + 50], b'BASIC-M25(6Z002)\r')

    def test_all_sectors_round_trip(self):
        disk = Disk()
        disk.add('OBJECT', bytes(range(256)) * 23)
        raw = disk.finish()
        image = d88(raw, 'TEST')
        self.assertEqual(struct.unpack_from('<I', image, 0x1c)[0], len(image))
        self.assertEqual(len(image), 697008)
        self.assertEqual(decode_mz2500_d88(image), raw)
        track_head0 = struct.unpack_from('<I', image, 0x20)[0]
        track_head1 = struct.unpack_from('<I', image, 0x24)[0]
        self.assertEqual(image[track_head0 + 16], 0x7f)  # inverted SWAP
        self.assertEqual(image[track_head1 + 16], 0xfb)  # inverted machine ID 04h


if __name__ == '__main__':
    unittest.main(verbosity=2)
