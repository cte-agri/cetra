# SPDX-License-Identifier: MIT
"""Optional integration check. Run with pandas and openpyxl installed."""

import sys
from datetime import date, datetime, time
from pathlib import Path
from tempfile import TemporaryDirectory

import openpyxl
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cetra_kernel.farm import compare, definition


def main():
    farm = ("greenhouse_vegetables", "visible_fruit")
    a, b = definition(*farm)["example"]
    rows = [
        dict(a, at=date(2026, 12, 7), plants=2, value=24),
        dict(b, at=datetime.combine(date(2026, 12, 7), time(9)), plants=2, value=26),
    ]
    df = pd.DataFrame(rows)
    df["at"] = pd.to_datetime(df["at"])
    with TemporaryDirectory() as d:
        path = Path(d) / "dates.xlsx"
        book = openpyxl.Workbook()
        sheet = book.active
        sheet.append(list(rows[0]))
        for r in rows:
            sheet.append([r[k] for k in rows[0]])
        sheet.cell(2, list(rows[0]).index("at") + 1).number_format = "yyyy/mm/dd"
        book.save(path)
        book.close()
        excel = pd.read_excel(path)
    for frame in (df, excel):
        assert frame["at"].iloc[0] == pd.Timestamp("2026-12-07 00:00")
        (result,) = compare(frame, *farm, strict=True)
        assert result["status"] == "hold" and result["value"] is None
        assert {"code": "order_unknown", "field": "at"} in result["reasons"]
        assert (
            compare(frame, *farm, strict=True, midnight_is_exact=True)[0]["value"] == 1
        )
        frame.loc[0, "at"] = pd.Timestamp("2026-12-07 15:00")
        assert compare(frame, *farm, strict=True)[0]["value"] == -1
    print("Spreadsheet roundtrip passed", pd.__version__, openpyxl.__version__)


if __name__ == "__main__":
    main()
