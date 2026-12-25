"""Compresses wheels again with zopfli: python squeeze.py WHEEL...

It searches longer for the same format, so every installer reads the result, and 3 to 4% of the download go. The files in the
wheel stay what they are, which this checks with the standard library's own reader.
"""

import sys
import zipfile
from pathlib import Path

import zopfli.zlib


class Deflate:
    """What zipfile expects of a compressor. zlib's format is a header of 2 bytes, the raw stream that a zip file has, and 4 bytes more."""

    def __init__(self):
        self.data = bytearray()

    def compress(self, data):
        self.data += data
        return b""

    def flush(self):
        return zopfli.zlib.compress(bytes(self.data), numiterations=15)[2:-4]


def squeeze(wheel):
    before = wheel.stat().st_size
    with zipfile.ZipFile(wheel) as z:
        files = [(info, z.read(info)) for info in z.infolist()]
    small = wheel.with_suffix(".tmp")
    plain = zipfile._get_compressor
    zipfile._get_compressor = lambda method, level=None: Deflate() if method == zipfile.ZIP_DEFLATED else plain(method, level)
    try:
        with zipfile.ZipFile(small, "w") as z:
            for info, data in files:
                copy = zipfile.ZipInfo(info.filename, info.date_time)
                copy.compress_type, copy.external_attr, copy.create_system = info.compress_type, info.external_attr, info.create_system
                z.writestr(copy, data)
    finally:
        zipfile._get_compressor = plain
    with zipfile.ZipFile(small) as z:
        assert z.testzip() is None and [(i.filename, z.read(i)) for i in z.infolist()] == [(i.filename, data) for i, data in files]
    small.replace(wheel)
    print(f"{wheel.name}: {before:,} bytes, now {wheel.stat().st_size:,}")


if __name__ == "__main__":
    for path in sys.argv[1:]:
        squeeze(Path(path))
