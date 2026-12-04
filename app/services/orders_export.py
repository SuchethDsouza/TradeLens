"""Export a user's executed paper trades (fills) as a tidy CSV or a formatted Excel workbook.

Money is rounded to 2 decimals, sizes and prices keep only the digits that matter, dates are readable, and the currency is in the
headers. Nothing here changes what is stored; it only shapes the downloaded file.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone
from decimal import Decimal

CURRENCY = {"STOCK": "INR", "US": "USD", "CRYPTO": "USDT"}
MARKET_NAME = {"STOCK": "Indian market", "US": "US market", "CRYPTO": "Crypto market"}


def _trim(d, places: int = 8) -> float | int:
    """Drop the padding zeros of a stored Decimal (8dp) without inventing precision."""
    d = Decimal(str(d)).quantize(Decimal(1).scaleb(-places)).normalize()
    return int(d) if d == d.to_integral_value() else float(d)


def _money(d) -> float:
    return float(Decimal(str(d)).quantize(Decimal("0.01")))


def _price(d) -> float:
    d = Decimal(str(d))
    return float(d.quantize(Decimal("0.01"))) if abs(d) >= 1 else float(d.quantize(Decimal("0.00000001")).normalize())


def rows_for(fills) -> list[dict]:
    out = []
    for f, o in fills:
        out.append({
            "when": f.executed_at, "market": o.market, "symbol": f.symbol, "side": f.side, "type": str(o.order_type).replace("_", " ").capitalize(),
            "qty": _trim(f.quantity), "price": _price(f.price), "value": _money(f.value), "fee": _money(f.fee),
            "pnl": _money(f.realized_pnl), "cash": _money(f.cash_after),
        })
    return out


def _headers(rows: list[dict], market: str | None) -> list[str]:
    cur = CURRENCY.get(market or "") or (CURRENCY[rows[0]["market"]] if rows and len({r["market"] for r in rows}) == 1 else "")
    c = f" ({cur})" if cur else ""
    head = ["Date (UTC)", "Time (UTC)"] + (["Market"] if not cur else []) + ["Symbol", "Side", "Order type", "Quantity", f"Price{c}", f"Value{c}", f"Fee{c}", f"Realized P&L{c}", f"Cash after{c}"]
    return head


def _cells(r: dict, with_market: bool):
    w = r["when"].astimezone(timezone.utc) if r["when"].tzinfo else r["when"]
    base = [w.strftime("%d %b %Y"), w.strftime("%H:%M")]
    if with_market:
        base.append(MARKET_NAME.get(r["market"], r["market"]))
    return base + [r["symbol"], r["side"], r["type"], r["qty"], r["price"], r["value"], r["fee"], r["pnl"], r["cash"]]


def to_csv(rows: list[dict], market: str | None = None) -> str:
    head = _headers(rows, market)
    with_market = "Market" in head
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(head)
    for r in rows:
        w.writerow(_cells(r, with_market))
    return "﻿" + buf.getvalue()  # BOM so Excel reads UTF-8 correctly


def to_xlsx(rows: list[dict], market: str | None = None) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    head = _headers(rows, market)
    with_market = "Market" in head
    wb = Workbook()
    ws = wb.active
    ws.title = "Paper trades"
    ws.append(head)
    hfill, hfont = PatternFill("solid", fgColor="2A1B6B"), Font(bold=True, color="FFFFFF", size=11)
    widths = [13, 9] + ([15] if with_market else []) + [14, 8, 13, 12, 14, 14, 11, 16, 16]
    ws.row_dimensions[1].height = 26
    for i, w in enumerate(widths, start=1):
        c = ws.cell(row=1, column=i)
        c.fill, c.font = hfill, hfont
        c.alignment = Alignment(horizontal="left" if head[i - 1] in ("Symbol", "Side", "Order type", "Market") else "center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = w
    band, line = PatternFill("solid", fgColor="F6F5FC"), Border(bottom=Side(style="thin", color="E2DDF3"))
    first_num = head.index("Quantity") + 1
    for n, r in enumerate(rows):
        ws.append(_cells(r, with_market))
        row = ws.max_row
        for i in range(1, len(head) + 1):
            c = ws.cell(row=row, column=i)
            c.border = line
            if n % 2:
                c.fill = band
            if i >= first_num:
                c.alignment = Alignment(horizontal="right")
                c.number_format = "#,##0.####" if i == first_num else "#,##0.00;[Red]-#,##0.00"
            elif i <= 2:
                c.alignment = Alignment(horizontal="center")
        side = ws.cell(row=row, column=head.index("Side") + 1)
        side.font = Font(bold=True, color="0A8F63" if r["side"] == "BUY" else "D92D4A")
        pnl = ws.cell(row=row, column=head.index(next(h for h in head if h.startswith("Realized"))) + 1)
        pnl.font = Font(bold=True, color="0A8F63" if r["pnl"] > 0 else "D92D4A" if r["pnl"] < 0 else "171536")
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(head))}{max(ws.max_row, 1)}"
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    s = wb.create_sheet("Summary")
    s.sheet_view.showGridLines = False
    s.append(["Paper trades — " + MARKET_NAME.get(market or "", "all markets")]); s["A1"].font = Font(bold=True, size=14, color="2A1B6B")
    s.append([f"Exported {datetime.now(timezone.utc).strftime('%d %b %Y')} · {len(rows)} executions · virtual money only"])
    s.append([])
    s.append(["Market", "Currency", "Executions", "Buys", "Sells", "Fees", "Realized P&L"])
    for c in s[4]:
        c.font, c.fill, c.alignment = hfont, hfill, Alignment(horizontal="center", vertical="center")
    for mk in ("STOCK", "US", "CRYPTO"):
        sub = [r for r in rows if r["market"] == mk]
        if sub:
            s.append([MARKET_NAME[mk], CURRENCY[mk], len(sub), sum(r["side"] == "BUY" for r in sub), sum(r["side"] == "SELL" for r in sub),
                      round(sum(r["fee"] for r in sub), 2), round(sum(r["pnl"] for r in sub), 2)])
            for col in (6, 7):
                s.cell(row=s.max_row, column=col).number_format = "#,##0.00;[Red]-#,##0.00"
    s.append([])
    s.append(["Totals are never added across markets because the currencies differ."])
    for col, wd in zip("ABCDEFG", (16, 10, 11, 7, 7, 12, 14)):
        s.column_dimensions[col].width = wd
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
