import csv
import hashlib
import json
from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from pathlib import PurePath
from unicodedata import normalize
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import load_workbook
from openpyxl.utils.datetime import WINDOWS_EPOCH, from_excel
from openpyxl.utils.exceptions import InvalidFileException
from pydantic import ValidationError

from app.ledger.schemas import BrokerRow, ImportBatch, SkippedRow, execution_time

ALIASES = {
    "symbol": ("证券代码", "股票代码", "代码", "symbol"),
    "name": ("证券名称", "股票名称", "名称", "name"),
    "side": ("买卖标志", "业务名称", "操作", "委托方向", "side"),
    "price": ("成交均价", "成交价格", "价格", "price"),
    "quantity": ("成交数量", "数量", "发生数量", "quantity"),
    "fee": ("手续费", "佣金", "净佣金", "fee"),
    "tax": ("印花税", "tax"),
    "date": ("成交日期", "发生日期"),
    "time": ("成交时间",),
    "executed_at": ("executed_at",),
}
SIDES = {
    "买入": "BUY", "证券买入": "BUY", "BUY": "BUY",
    "卖出": "SELL", "证券卖出": "SELL", "SELL": "SELL",
}


def _cell_text(value: object) -> str:
    return "" if value is None else normalize("NFKC", str(value)).strip().lstrip("\ufeff")


def _header(values: tuple) -> dict[str, int]:
    columns = {_cell_text(value).lower(): index for index, value in enumerate(values)}
    found = {
        field: next(columns[alias] for alias in aliases if alias in columns)
        for field, aliases in ALIASES.items() if any(alias in columns for alias in aliases)
    }
    if {"symbol", "side", "price", "quantity"} <= found.keys() and found.keys() & {
        "date", "time", "executed_at",
    }:
        return found
    return {}


def _number(value: object) -> Decimal:
    result = Decimal(_cell_text(value).replace(",", ""))
    if not result.is_finite():
        raise ValueError("Expected a finite number")
    return result


def _charges(value: object) -> float:
    return 0.0 if _cell_text(value) in {"", "-", "--"} else float(abs(_number(value)))


def _symbol(value: object) -> str:
    code = _cell_text(value).upper().lstrip("'")
    for exchange in ("SH", "SZ", "BJ"):
        code = code.removeprefix(exchange).lstrip(".").removesuffix(exchange).rstrip(".")
    if code.endswith(".0"):
        code = code[:-2]
    return code.zfill(6) if code.isascii() and code.isdecimal() else code


def _clock(value: object, epoch: datetime) -> time:
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value
    if isinstance(value, (int, float)) and 0 <= value < 1:
        return from_excel(value, epoch)
    text = _cell_text(value)
    if ":" in text:
        return time.fromisoformat(text)
    return datetime.strptime(text.zfill(6), "%H%M%S").time()


def _timestamp(value: object, clock: object, epoch: datetime) -> datetime:
    if isinstance(value, (int, float)) and 1 <= value < 1000000:
        value = from_excel(value, epoch)
    if isinstance(value, datetime):
        timestamp = value
    elif isinstance(value, date):
        timestamp = datetime.combine(value, time())
    else:
        text = _cell_text(value).replace("/", "-").replace("年", "-").replace("月", "-").replace("日", "")
        try:
            timestamp = datetime.fromisoformat(text)
        except ValueError:
            day, _, local_time = text.replace("T", " ", 1).partition(" ")
            timestamp = datetime.combine(
                datetime.strptime(day, "%Y-%m-%d").date(),
                _clock(local_time, epoch) if local_time else time(),
            )
    if _cell_text(clock):
        timestamp = datetime.combine(timestamp.date(), _clock(clock, epoch))
    return execution_time(timestamp)


def _parse_table(
    rows: Iterable[tuple], batch: ImportBatch, sheet: str | None = None, epoch: datetime = WINDOWS_EPOCH,
) -> bool:
    columns = {}
    for number, values in enumerate(rows, start=1):
        if not columns:
            columns = _header(values)
            continue
        if not any(_cell_text(value) for value in values) or _header(values):
            continue

        def cell(field: str) -> object:
            index = columns.get(field, len(values))
            return values[index] if index < len(values) else None

        operation = _cell_text(cell("side"))
        side = SIDES.get(operation.upper())
        if side is None:
            batch.skipped_rows.append(SkippedRow(
                row_number=number, sheet=sheet, reason=f"Non-trade or unsupported operation: {operation or '(empty)'}",
            ))
            continue
        try:
            quantity = abs(_number(cell("quantity")))
            if quantity != quantity.to_integral_value():
                raise ValueError("Expected a whole share quantity")
            trade_date = cell("date")
            batch.rows.append(BrokerRow(
                symbol=_symbol(cell("symbol")), name=_cell_text(cell("name")), side=side,
                price=float(_number(cell("price"))), quantity=int(quantity),
                fee=_charges(cell("fee")), tax=_charges(cell("tax")),
                executed_at=(
                    _timestamp(trade_date, cell("time"), epoch) if _cell_text(trade_date)
                    else _timestamp(cell("executed_at") or cell("time"), None, epoch)
                ),
                row_number=number, sheet=sheet,
            ))
        except (ValueError, TypeError, InvalidOperation, OverflowError) as error:
            reason = error.errors()[0]["msg"] if isinstance(error, ValidationError) else str(error)
            batch.skipped_rows.append(SkippedRow(
                row_number=number, sheet=sheet, reason=f"Invalid trade row: {reason}",
            ))
    return bool(columns)


def hash_rows(rows: list[BrokerRow]) -> None:
    counts: Counter[str] = Counter()
    for row in rows:
        identity = json.dumps([
            row.symbol, row.side, row.executed_at.isoformat(), row.price, row.quantity, row.fee, row.tax,
        ])
        occurrence = row.occurrence or (counts[identity] + 1)
        counts[identity] = max(counts[identity], occurrence)
        row.occurrence = occurrence
        row.import_hash = hashlib.sha256(f"{identity}:{occurrence}".encode()).hexdigest()


def parse_statement(filename: str, content: bytes) -> ImportBatch:
    batch = ImportBatch(rows=[])
    extension = PurePath(filename).suffix.lower()
    if extension == ".csv":
        for encoding in ("utf-8-sig", "utf-8", "gbk", "gb18030"):
            try:
                decoded = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            raise ValueError("Unsupported broker CSV encoding")
        try:
            supported = any(
                _parse_table(csv.reader(StringIO(decoded), delimiter=delimiter, strict=True), batch)
                for delimiter in (",", "\t", ";")
            )
        except csv.Error as error:
            raise ValueError(f"Invalid broker CSV: {error}") from error
    elif extension == ".xlsx":
        try:
            with BytesIO(content) as stream:
                workbook = load_workbook(stream, read_only=True, data_only=True)
                try:
                    supported = False
                    for sheet in workbook.worksheets:
                        if _parse_table(sheet.values, batch, sheet.title, workbook.epoch):
                            supported = True
                finally:
                    workbook.close()
        except (BadZipFile, InvalidFileException, KeyError, OSError, ParseError, ValueError) as error:
            raise ValueError("Invalid broker XLSX") from error
    else:
        raise ValueError("Broker statements must be .csv or .xlsx files")
    if not supported:
        raise ValueError("Broker statement is missing required columns")
    batch.skipped_count = len(batch.skipped_rows)
    hash_rows(batch.rows)
    return batch
