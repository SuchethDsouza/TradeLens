"""Export the user's own journal entries to Excel (.xlsx) or CSV.

Two layouts share this module, so the two screens give clearly different files:
  * "journal"  - the planning view: what you intended (entry, stop, target, R:R) and why.
  * "history"  - the results view: what happened (exit, net P&L, result, R multiple) and what you learned.

Only the columns a reader needs are exported (no internal ids, no raw fee breakdowns). Dates are plain calendar dates, codes such as
TARGET_HIT are written as words, and money columns carry the currency in the header.
Free-text fields come from the user, so cells that start with = + - @ are neutralised (spreadsheet formula injection):
CSV cells get a leading apostrophe, Excel cells are written as plain text.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timezone

CURRENCY = {"STOCK": "INR", "US": "USD", "CRYPTO": "USDT"}
MARKET_NAME = {"STOCK": "Indian market", "US": "US market", "CRYPTO": "Crypto market"}

# (header, key, width, kind)   kind: text | num | money | ratio | date | wrap
_JOURNAL = [
    ("Date planned", "createdAt", 13, "date"), ("Symbol", "symbol", 14, "text"), ("Direction", "direction", 10, "text"),
    ("Status", "status", 11, "text"), ("Strategy", "strategyName", 24, "text"), ("Quantity", "quantity", 10, "num"),
    ("Entry price", "entryPrice", 12, "money"), ("Stop loss", "stopLoss", 12, "money"), ("Target", "targetPrice", 12, "money"),
    ("Planned R:R", "riskReward", 11, "ratio"), ("Market condition", "marketCondition", 15, "text"),
    ("Reason for trade", "motivation", 22, "text"), ("Confirmations", "confirmations", 30, "wrap"), ("Rationale", "rationale", 55, "wrap"),
]
_HISTORY = [
    ("Date closed", "when", 13, "date"), ("Symbol", "symbol", 14, "text"), ("Direction", "direction", 10, "text"),
    ("Strategy", "strategyName", 24, "text"), ("Status", "status", 11, "text"), ("Quantity", "quantity", 10, "num"),
    ("Entry price", "actualOrPlannedEntry", 12, "money"), ("Exit price", "exitPrice", 12, "money"), ("Exit reason", "exitReason", 15, "text"),
    ("Net P&L", "netPnl", 13, "money"), ("Result", "result", 10, "text"), ("R multiple", "rMultiple", 11, "ratio"),
    ("Plan followed?", "planAdherence", 13, "text"), ("Reflection", "reflection", 55, "wrap"),
]
LAYOUTS = {"journal": _JOURNAL, "history": _HISTORY}
_MONEY_HEADERS = {"Entry price", "Exit price", "Stop loss", "Target", "Net P&L"}


def _pretty(v) -> str:
    """TARGET_HIT -> 'Target hit'; text the user typed is left alone."""
    s = "" if v is None else str(v)
    return s.replace("_", " ").capitalize() if s.isupper() and "_" in s else (s.capitalize() if s.isupper() and len(s) > 3 else s)


def _day(v) -> str:
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).strftime("%d %b %Y")
    except (TypeError, ValueError):
        return ""


def flatten(t: dict) -> dict:
    """trade_dict() -> one flat row (a superset of what both layouts need)."""
    plan, act = t.get("plan") or {}, t.get("actual") or {}
    return {
        "id": t["id"], "market": t["market"], "currency": CURRENCY.get(t["market"], ""), "symbol": t["symbol"], "direction": t["direction"],
        "status": t["status"], "strategyName": t.get("strategyName"), "entryPrice": plan.get("entryPrice"), "actualEntry": act.get("entryPrice"),
        "actualOrPlannedEntry": act.get("entryPrice") if act.get("entryPrice") is not None else plan.get("entryPrice"),
        "quantity": plan.get("quantity"), "stopLoss": plan.get("stopLoss"), "targetPrice": plan.get("targetPrice"), "exitPrice": act.get("exitPrice"),
        "exitReason": act.get("exitReason"), "fees": act.get("fees"), "otherCosts": act.get("otherCosts"), "grossPnl": act.get("grossPnl"),
        "netPnl": act.get("netPnl"), "result": act.get("result"), "riskAmount": plan.get("riskAmount"), "potentialReward": plan.get("potentialReward"),
        "riskReward": plan.get("riskReward"), "rMultiple": act.get("rMultiple"), "marketCondition": t.get("marketCondition"),
        "motivation": t.get("motivation"), "confirmations": ", ".join(t.get("confirmations") or []), "rationale": t.get("rationale"),
        "planAdherence": t.get("planAdherence"), "reflection": t.get("reflection"), "createdAt": t.get("createdAt"),
        "activatedAt": t.get("activatedAt"), "completedAt": t.get("completedAt"),
        "when": t.get("completedAt") or t.get("activatedAt") or t.get("createdAt"),
    }


def _columns(view: str, rows: list[dict]):
    cols = list(LAYOUTS.get(view, _JOURNAL))
    markets = {r["market"] for r in rows}
    cur = CURRENCY[next(iter(markets))] if len(markets) == 1 else None
    out = []
    for head, key, width, kind in cols:
        if head in _MONEY_HEADERS and cur:
            head = f"{head} ({cur})"
        out.append((head, key, width, kind))
    if len(markets) > 1:  # mixed markets: say which currency each row is in rather than mixing silently
        out.insert(2, ("Market", "market", 14, "text"))
        out.insert(3, ("Currency", "currency", 9, "text"))
    return out


def _num(v):
    try:
        return None if v is None or v == "" else float(v)
    except (TypeError, ValueError):
        return v


def _safe_text(v) -> str:
    s = "" if v is None else str(v)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def _cell(r: dict, key: str, kind: str):
    v = r.get(key)
    if kind in ("num", "money", "ratio"):
        n = _num(v)
        if isinstance(n, float) and kind == "num":
            return int(n) if n == int(n) else n
        return round(n, 2) if isinstance(n, float) else n
    if kind == "date":
        return _day(v)
    if key == "market":
        return MARKET_NAME.get(v, v)
    if key in ("rationale", "reflection", "confirmations", "strategyName", "motivation", "symbol"):
        text = _pretty(v) if key == "motivation" else ("" if v is None else str(v))
        return text
    if key == "planAdherence":
        return "" if v is None else str(v).capitalize()
    return v if key == "direction" else _pretty(v)


def to_csv(rows: list[dict], view: str = "journal") -> bytes:
    cols = _columns(view, rows)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([c[0] for c in cols])
    for r in rows:
        w.writerow([(lambda x: x if isinstance(x, (int, float)) and not isinstance(x, bool) else _safe_text(x))(_cell(r, k, kind)) for _, k, _, kind in cols])
    return ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so Excel opens UTF-8 correctly


def to_xlsx(rows: list[dict], title: str = "Trading journal", view: str = "journal") -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    cols = _columns(view, rows)
    wb = Workbook()
    ws = wb.active
    ws.title = "Trade history" if view == "history" else "Trade journal"
    thin = Side(style="thin", color="E2DDF3")
    head_fill, head_font = PatternFill("solid", fgColor="2A1B6B"), Font(bold=True, color="FFFFFF", name="Calibri", size=11)
    ws.append([c[0] for c in cols])
    ws.row_dimensions[1].height = 24
    for i, (_, _, width, _) in enumerate(cols, start=1):
        c = ws.cell(row=1, column=i)
        c.fill, c.font = head_fill, head_font
        c.alignment = Alignment(vertical="center", horizontal="center" if cols[i - 1][3] in ("num", "money", "ratio", "date") else "left", wrap_text=True)
        ws.column_dimensions[get_column_letter(i)].width = width
    band = PatternFill("solid", fgColor="F6F5FC")
    for n, r in enumerate(rows):
        ws.append([None] * len(cols))
        row_no = ws.max_row
        for i, (_, key, _, kind) in enumerate(cols, start=1):
            cell = ws.cell(row=row_no, column=i)
            v = _cell(r, key, kind)
            if kind in ("num", "money", "ratio"):
                cell.value = v
                cell.number_format = {"money": "#,##0.00;[Red]-#,##0.00", "ratio": "0.00", "num": "#,##0.####"}[kind]
                cell.alignment = Alignment(horizontal="right", vertical="top")
            else:
                cell.value = v
                cell.data_type = "s"  # never let user text become a formula
                cell.alignment = Alignment(wrap_text=(kind == "wrap"), vertical="top", horizontal="center" if kind == "date" else "left")
            cell.border = Border(bottom=thin)
            if n % 2:
                cell.fill = band
            if key == "result":
                cell.font = Font(bold=True, color={"WIN": "0A8F63", "LOSS": "D92D4A"}.get(str(r.get("result")), "171536"))
            if key == "netPnl" and isinstance(v, (int, float)):
                cell.font = Font(bold=True, color="0A8F63" if v > 0 else "D92D4A" if v < 0 else "171536")
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{max(ws.max_row, 1)}"
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True

    s = wb.create_sheet("Summary")
    s.sheet_view.showGridLines = False
    s.append([title]); s["A1"].font = Font(bold=True, size=14, color="2A1B6B")
    s.append([f"Exported {datetime.now(timezone.utc).strftime('%d %b %Y')} · {len(rows)} entries"])
    s.append([])
    s.append(["Market", "Currency", "Entries", "Completed", "Wins", "Losses", "Net P&L (completed)"])
    for c in s[4]:
        c.font, c.fill, c.alignment = head_font, head_fill, Alignment(horizontal="center", vertical="center", wrap_text=True)
    for mkt in ("STOCK", "US", "CRYPTO"):
        sub = [r for r in rows if r["market"] == mkt]
        if not sub:
            continue
        done = [r for r in sub if r["status"] == "COMPLETED"]
        pnl = sum(_num(r["netPnl"]) or 0 for r in done)
        s.append([MARKET_NAME[mkt], CURRENCY[mkt], len(sub), len(done),
                  sum(1 for r in done if r["result"] == "WIN"), sum(1 for r in done if r["result"] == "LOSS"), round(pnl, 2)])
        s.cell(row=s.max_row, column=7).number_format = "#,##0.00;[Red]-#,##0.00"
    s.append([])
    s.append(["P&L is never added across markets because the currencies differ."])
    for col, w in zip("ABCDEFG", (16, 10, 9, 11, 7, 8, 20)):
        s.column_dimensions[col].width = w
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
