"""Isolated original-page rasterisation with no active PDF content or network calls."""

import io, json, struct, sys, zlib


def chunk(kind, data):
    return (
        struct.pack(">I", len(data))
        + kind
        + data
        + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def render(raw, page_number):
    import pypdfium2 as pdfium
    import pypdfium2.raw as pdfium_c

    with pdfium.PdfDocument(raw) as document:
        if not 1 <= page_number <= min(len(document), 150):
            raise ValueError("Invalid page")
        page = document[page_number - 1]
        try:
            width, height = page.get_size()
            if min(width, height) <= 0:
                raise ValueError("Invalid page dimensions")
            scale = min(1.4, 1400 / max(width, height), 1000 / width)
            bitmap = page.render(
                scale=scale,
                rotation=0,
                rev_byteorder=True,
                force_bitmap_format=pdfium_c.FPDFBitmap_BGRA,
            )
            try:
                w, h = bitmap.width, bitmap.height
                if w * h > 2000000:
                    raise ValueError("Preview dimensions exceed limit")
                pixels = bytes(bitmap.buffer)
                scanlines = b"".join(
                    b"\0" + pixels[y * bitmap.stride : y * bitmap.stride + w * 4]
                    for y in range(h)
                )
                return (
                    b"\x89PNG\r\n\x1a\n"
                    + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(scanlines, 6))
                    + chunk(b"IEND", b"")
                )
            finally:
                bitmap.close()
        finally:
            page.close()


if __name__ == "__main__":
    try:
        if sys.platform != "win32":
            import resource

            resource.setrlimit(
                resource.RLIMIT_AS, (384 * 1024 * 1024, 384 * 1024 * 1024)
            )
            resource.setrlimit(resource.RLIMIT_CPU, (8, 8))
        raw = sys.stdin.buffer.read(4194305)
        if len(raw) > 4194304:
            raise ValueError("File too large")
        result = render(raw, int(sys.argv[1]))
        sys.stdout.buffer.write(result)
    except Exception:
        sys.exit(1)
