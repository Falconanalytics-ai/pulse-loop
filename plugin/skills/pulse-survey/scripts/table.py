"""Read a CSV or Excel file the way HR systems really export them."""
import csv
import io
import re
import sys
from pathlib import Path


def rows(path):
    path = Path(path)
    if path.suffix.lower() in (".xlsx", ".xlsm"):
        try:
            from openpyxl import load_workbook
        except ImportError:
            sys.exit("Reading Excel files needs openpyxl. Run: pip install openpyxl. Or save the file as CSV.")
        sheets = load_workbook(path, read_only=True, data_only=True).worksheets
        tables = [[["" if v is None else str(v).strip() for v in r] for r in s.iter_rows(values_only=True)] for s in sheets]
        return max(tables, key=len)
    if path.suffix.lower() == ".xls":
        sys.exit("This is an old Excel format. Open it and save it as .xlsx or .csv first.")
    raw = path.read_bytes()
    for encoding in ("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig", "cp1252"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        sys.exit("The file's text could not be read. Save it again as .xlsx.")
    first = text[:4000]
    mark = max(",;\t", key=first.count)
    return [[v.strip() for v in r] for r in csv.reader(io.StringIO(text), delimiter=mark)]


def plain(header):
    """'Email - Primary Work' -> 'email primary work'"""
    return re.sub(r"[^a-z0-9]+", " ", header.lower()).strip()


def table(path, known):
    """Return (headers, records). Skips the title lines that reports often put above the real headers."""
    data = [r for r in rows(path) if any(r)]
    if not data:
        sys.exit("The file is empty.")
    score = lambda r: (sum(plain(c) in known for c in r), sum(bool(c) for c in r))   # noqa: E731
    top = max(range(min(15, len(data))), key=lambda i: (score(data[i]), -i))
    headers, seen = [], {}
    for h in data[top]:                                             # two columns can share a heading, so number the repeats
        seen[h] = seen.get(h, 0) + 1
        headers.append(f"{h} ({seen[h]})" if h and seen[h] > 1 else h)
    return headers, [dict(zip(headers, r + [""] * (len(headers) - len(r)))) for r in data[top + 1:]]
