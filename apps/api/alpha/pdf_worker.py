"""Isolated, bounded text/layout extraction. No network, model or database access."""

import io, json, re, sys


def extract(raw):
    from pypdf import PdfReader, overwrite_configuration

    overwrite_configuration(
        maximum_declared_stream_length=4 * 1024 * 1024,
        array_based_stream_maximum_output_length=4 * 1024 * 1024,
        zlib_maximum_output_length=4 * 1024 * 1024,
        lzw_maximum_output_length=4 * 1024 * 1024,
        run_length_maximum_output_length=4 * 1024 * 1024,
        stream_decoding_work_maximum_length=16 * 1024 * 1024,
        page_tree_maximum_page_entries=300,
    )
    reader = PdfReader(io.BytesIO(raw), strict=True)
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported")
    if not 1 <= len(reader.pages) <= 150:
        raise ValueError("Use a PDF with 1 to 150 pages")
    pages = []
    remaining = 250000
    for number, page in enumerate(reader.pages, 1):
        content = page.get_contents()
        if content and len(content.get_data()) > 4 * 1024 * 1024:
            raise ValueError("Page content exceeds the extraction limit")
        text = page.extract_text(extraction_mode="layout") or ""
        text = "".join(c for c in text if c in "\n\t" or ord(c) >= 32)
        take = min(12000, remaining)
        clipped = len(text) > take
        text = text[:take]
        remaining -= len(text)
        rows = []
        for line in text.splitlines():
            cells = re.split(r"\s{2,}", line.strip())
            if len(cells) >= 2 and any(re.search(r"\d", cell) for cell in cells[1:]):
                rows.append({"text": line.strip(), "cells": cells[:12]})
        pages.append(
            {
                "page": number,
                "text": text,
                "truncated": clipped,
                "text_available": bool(text.strip()),
                "table_rows": rows[:30],
            }
        )
    return {
        "pages": pages,
        "page_count": len(pages),
        "text_pages": sum(p["text_available"] for p in pages),
        "truncated": any(p["truncated"] for p in pages),
    }


if __name__ == "__main__":
    try:
        if sys.platform != "win32":
            import resource

            resource.setrlimit(
                resource.RLIMIT_AS, (384 * 1024 * 1024, 384 * 1024 * 1024)
            )
            resource.setrlimit(resource.RLIMIT_CPU, (12, 12))
        raw = sys.stdin.buffer.read(4194305)
        if len(raw) > 4194304 or not raw.startswith(b"%PDF-"):
            raise ValueError("Use a PDF no larger than 4 MiB")
        result = extract(raw)
        print(json.dumps(result, ensure_ascii=True))
    except Exception:
        print(
            json.dumps(
                {
                    "error": "PDF could not be safely extracted. Use an unencrypted text PDF of at most 150 pages and 4 MiB."
                }
            )
        )
        sys.exit(1)
