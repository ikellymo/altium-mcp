"""Searching the rows of an Altium database library (.DbLib), read only.

A DbLib names its tables and how their columns map to parameters; the rows
live in a database. Two kinds of database are read:

  * Excel (.xlsx / .xlsm), read directly from the file (dblib.read_xlsx_sheet);
  * anything else reached through the DbLib's ADO ConnectionString (SQL
    Server, such as a hosted library like the Celestial Altium Library, or
    Access), through ADO with pywin32 - the same OLE DB provider Altium
    uses. When that provider is not registered for this Python, the other
    SQL Server providers are tried (MSOLEDBSQL19, MSOLEDBSQL, SQLOLEDB).

Only SELECT statements are built. Table and column names are checked
against the database's own schema and bracket-quoted; search text goes in as
command parameters, never into the SQL. The connection string, which often
holds a password, is never returned, and passwords are masked in errors.

Search: every word of `search` must appear (case-insensitive, as a
substring) in at least one of the search columns of a row; `filters` adds
{column: pattern} conditions, with * and ? as wildcards (no wildcard: exact
match). Columns a table lacks are left out of its search; a table without a
filtered column is skipped.
"""
import datetime
import os
import re
import threading
import time
from typing import Dict, List, Optional, Tuple

import dblib

# Columns searched by default (those a table has), besides its key
SEARCH_COLUMNS = ("Description", "Comment", "Value", "Manufacturer", "Manufacturer Part Number",
                  "Library Ref")
# Columns returned by default (those a table has), besides table and key
RESULT_COLUMNS = ("Description", "Manufacturer", "Value", "Comment", "Library Ref", "Footprint Ref")
SQL_SERVER_PROVIDERS = ("MSOLEDBSQL19", "MSOLEDBSQL", "SQLOLEDB")
MAX_LIMIT = 500
MAX_PARAMETERS = 2000          # SQL Server allows 2100 per command
SCHEMA_TTL = 3600.0            # seconds a table/column listing is reused
CONNECT_TIMEOUT, COMMAND_TIMEOUT = 20, 90

_schema_cache: Dict[Tuple[str, float], Tuple[float, dict]] = {}
_cache_lock = threading.Lock()


def mask(text: str) -> str:
    """text with any password in a connection string replaced by ***."""
    return re.sub(r'(?i)\b(password|pwd)\s*=\s*("[^"]*"|\'[^\']*\'|[^;]*)', r"\1=***", str(text))


def _value(v) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "True" if v else "False"
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else f"{v:.15g}"
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat()
    return str(v)


def like_pattern(text: str, contains: bool) -> str:
    """A LIKE pattern for text: % _ [ taken literally, * and ? as wildcards;
    wrapped in % when contains."""
    out = []
    for ch in text:
        if ch in "%_[":
            out.append(f"[{ch}]")
        elif ch == "*":
            out.append("%")
        elif ch == "?":
            out.append("_")
        else:
            out.append(ch)
    p = "".join(out)
    return f"%{p}%" if contains else p


def _wildcard_match(pattern: str, value: str) -> bool:
    """Case-insensitive match with * and ?; no wildcard means equal."""
    if "*" not in pattern and "?" not in pattern:
        return value.strip().lower() == pattern.strip().lower()
    rx = "".join(".*" if c == "*" else "." if c == "?" else re.escape(c) for c in pattern)
    return re.fullmatch(rx, value, re.I | re.S) is not None


def quote(name: str) -> str:
    return "[" + name.replace("]", "]]") + "]"


def is_sql_server(connection: str) -> bool:
    c = connection.lower()
    return any(p.lower() in c for p in ("SQLNCLI",) + SQL_SERVER_PROVIDERS) or "sql server" in c


class QueryError(dblib.DbLibError):
    pass


# ---------------------------------------------------------------- sources
class ExcelSource:
    kind = "excel"
    provider = ""

    def __init__(self, lib: dict):
        self.lib = lib
        self._rows: Dict[str, list] = {}

    def close(self):
        pass

    def _sheet(self, table: str) -> list:
        if table not in self._rows:
            self._rows[table] = dblib.read_xlsx_sheet(self.lib["database"], dblib.sheet_name(table))
        return self._rows[table]

    def columns(self) -> Dict[str, List[str]]:
        out = {}
        for t in self.lib["tables"]:
            rows = self._sheet(t)
            out[t] = list(rows[0].keys()) if rows else []
        return out

    def select(self, table: str, key: str, out_cols: List[str], terms: List[str], search_cols: List[str],
               filters: Dict[str, str], limit: int) -> Tuple[List[Dict[str, str]], bool]:
        hits = []
        for r in self._sheet(table):
            if not all(any(t.lower() in r.get(c, "").lower() for c in search_cols) for t in terms):
                continue
            if not all(_wildcard_match(p, r.get(c, "")) for c, p in filters.items()):
                continue
            hits.append(r)
            if len(hits) > limit:
                break
        rows = [{c: r.get(c, "") for c in out_cols} for r in hits[:limit]]
        return rows, len(hits) > limit


class AdoSource:
    kind = "ado"

    def __init__(self, lib: dict):
        self.lib = lib
        self.connection = lib.get("connection", "")
        if not self.connection:
            raise QueryError(f"{lib['name']} has no ConnectionString")
        try:
            import pythoncom
            import win32com.client
        except ImportError as e:
            raise QueryError(f"reading a database library needs pywin32 (ADO): {e}")
        self._pythoncom, self._client = pythoncom, win32com.client
        pythoncom.CoInitialize()
        self.cn, self.provider = self._open()
        self.sql_server = is_sql_server(self.provider + ";" + self.connection)

    def _open(self):
        tries = [self.connection]
        if is_sql_server(self.connection):
            rest = ";".join(p for p in self.connection.split(";") if not p.strip().lower().startswith("provider="))
            tries += [f"Provider={p};{rest}" for p in SQL_SERVER_PROVIDERS
                      if p.lower() not in self.connection.lower()]
        errors = []
        for cs in tries:
            provider = (re.search(r"(?i)provider\s*=\s*([^;]*)", cs) or [None, "?"])[1].strip()
            cn = self._client.Dispatch("ADODB.Connection")
            cn.ConnectionTimeout = CONNECT_TIMEOUT
            cn.CommandTimeout = COMMAND_TIMEOUT
            try:
                cn.Open(cs)
                return cn, provider
            except Exception as e:     # pywintypes.com_error: provider missing, login, network
                errors.append(f"{provider}: {self._message(e)}")
        raise QueryError("cannot open the database of " + self.lib["name"] + ": " + "; ".join(errors))

    @staticmethod
    def _message(e) -> str:
        # com_error args: (hresult, text, (wcode, source, description, ...), argerr)
        try:
            desc = e.args[2][2] if e.args[2] and e.args[2][2] else e.args[1]
        except (IndexError, TypeError):
            desc = str(e)
        return mask(" ".join(str(desc).split()))

    def close(self):
        try:
            self.cn.Close()
        except Exception:
            pass
        try:
            self._pythoncom.CoUninitialize()
        except Exception:
            pass

    def _execute(self, sql: str, params: List[str]):
        cmd = self._client.Dispatch("ADODB.Command")
        cmd.ActiveConnection = self.cn
        cmd.CommandText = sql
        cmd.CommandType = 1                     # adCmdText
        cmd.CommandTimeout = COMMAND_TIMEOUT
        for v in params:
            # adVarWChar input
            cmd.Parameters.Append(cmd.CreateParameter("", 202, 1, max(len(v), 1), v))
        try:
            result = cmd.Execute()
        except Exception as e:
            raise QueryError(f"query failed: {self._message(e)}")
        rs = result[0] if isinstance(result, tuple) else result
        # A batch can return closed recordsets (row counts) before the rows
        while rs is not None and rs.State == 0:
            try:
                rs = rs.NextRecordset()[0]
            except Exception:
                rs = None
        return rs

    @staticmethod
    def _rows(rs) -> List[Dict[str, str]]:
        if rs is None:
            return []
        names = [rs.Fields.Item(i).Name for i in range(rs.Fields.Count)]
        out = []
        if not rs.EOF:
            data = rs.GetRows()                 # field-major
            for j in range(len(data[0]) if data else 0):
                out.append({n: _value(data[i][j]) for i, n in enumerate(names)})
        rs.Close()
        return out

    def columns(self) -> Dict[str, List[str]]:
        try:
            rs = self.cn.OpenSchema(4)          # adSchemaColumns
        except Exception as e:
            raise QueryError(f"cannot list the columns: {self._message(e)}")
        cols: Dict[str, List[Tuple[int, str]]] = {}
        if not rs.EOF:
            names = [rs.Fields.Item(i).Name for i in range(rs.Fields.Count)]
            data = rs.GetRows()
            t, c, o = names.index("TABLE_NAME"), names.index("COLUMN_NAME"), names.index("ORDINAL_POSITION")
            for j in range(len(data[0])):
                cols.setdefault(data[t][j], []).append((int(data[o][j] or 0), data[c][j]))
        rs.Close()
        return {t: [n for _, n in sorted(v)] for t, v in cols.items()}

    def _where(self, terms, search_cols, filters, params) -> str:
        conds = []
        for t in terms:
            ors = []
            for c in search_cols:
                ors.append(f"{quote(c)} LIKE ?")
                params.append(like_pattern(t, True))
            conds.append("(" + " OR ".join(ors) + ")")
        for c, p in filters.items():
            if "*" in p or "?" in p:
                conds.append(f"{quote(c)} LIKE ?")
                params.append(like_pattern(p, False))
            else:
                conds.append(f"{quote(c)} = ?")
                params.append(p.strip())
        return " WHERE " + " AND ".join(conds) if conds else ""

    def select(self, table, key, out_cols, terms, search_cols, filters, limit):
        params: List[str] = []
        cols = ", ".join(quote(c) for c in out_cols)
        sql = f"SELECT TOP {limit + 1} {cols} FROM {quote(table)}{self._where(terms, search_cols, filters, params)}"
        rows = self._rows(self._execute(sql, params))
        return rows[:limit], len(rows) > limit

    def select_many(self, plans, names, terms, limit):
        """One UNION ALL query over many tables (SQL Server). plans is
        [(table, key, search_cols, filters, columns)], names the result
        columns ("__key" for the key), resolved per table; at most limit + 1
        rows per table. Returns rows {"__table", name: value}."""
        params: List[str] = []
        parts = []
        for table, key, search_cols, filters, have in plans:
            sel = [f"N'{table.replace(chr(39), chr(39) * 2)}' AS [__table]"]
            for i, n in enumerate(names):
                real = key if n == "__key" else _column(n, have)
                sel.append(f"CAST({quote(real)} AS nvarchar(4000)) AS [c{i}]" if real
                           else f"CAST(NULL AS nvarchar(4000)) AS [c{i}]")
            where = self._where(terms, search_cols, filters, params)
            parts.append(f"SELECT * FROM (SELECT TOP {limit + 1} {', '.join(sel)} FROM {quote(table)}{where}) AS q{len(parts)}")
        sql = "SET NOCOUNT ON; " + " UNION ALL ".join(parts)
        rows = self._rows(self._execute(sql, params))
        return [dict({"__table": r["__table"]}, **{n: r[f"c{i}"] for i, n in enumerate(names)}) for r in rows]


def open_source(lib: dict):
    if lib["database"].lower().endswith((".xlsx", ".xlsm")):
        if not os.path.isfile(lib["database"]):
            raise QueryError(f"the Excel database of {lib['name']} is not found: {lib['database']}")
        return ExcelSource(lib)
    return AdoSource(lib)


def _schema(lib: dict, src) -> Dict[str, List[str]]:
    """{enabled table: columns}, cached for SCHEMA_TTL per DbLib file."""
    key = (os.path.normcase(lib["path"]), os.path.getmtime(lib["path"]))
    now = time.monotonic()
    with _cache_lock:
        hit = _schema_cache.get(key)
        if hit and now - hit[0] < SCHEMA_TTL:
            return hit[1]
    cols = src.columns()
    by_name = {dblib.sheet_name(t).lower(): v for t, v in cols.items()}
    out = {t: by_name.get(dblib.sheet_name(t).lower(), cols.get(t, [])) for t in lib["tables"]}
    with _cache_lock:
        _schema_cache[key] = (now, out)
    return out


def _pick_tables(lib: dict, table) -> List[str]:
    if not table:
        return list(lib["tables"])
    wanted = [table] if isinstance(table, str) else list(table)
    out = []
    for w in wanted:
        exact = [t for t in lib["tables"] if dblib.sheet_name(t).lower() == dblib.sheet_name(w).lower()]
        part = [t for t in lib["tables"] if w.strip().lower() in t.lower()]
        hits = exact or part
        if not hits:
            raise QueryError(f"no enabled table matches '{w}' in {lib['name']}")
        out += [t for t in hits if t not in out]
    return out


def _column(name: str, have: List[str]) -> Optional[str]:
    """The table's spelling of a column, ignoring case and spaces."""
    norm = lambda s: re.sub(r"\s+", "", s).lower()
    for c in have:
        if norm(c) == norm(name):
            return c
    return None


def list_tables(dblib_path: str, table=None) -> dict:
    lib = dblib.read_dblib(dblib_path)
    src = open_source(lib)
    try:
        schema = _schema(lib, src)
        tables = _pick_tables(lib, table) if table else lib["tables"]
        out = []
        for t in tables:
            have = schema.get(t, [])
            entry = {"table": t, "key": dblib.key_field(lib, t, [dict.fromkeys(have)]) if have else "",
                     "columns": len(have)}
            if table:
                entry["column_names"] = have
            out.append(entry)
        return {"success": True, "dblib": lib["path"], "backend": src.kind, "provider": src.provider,
                "count": len(out), "tables": out}
    finally:
        src.close()


def search(dblib_path: str, search: str = "", table=None, filters: Optional[Dict[str, str]] = None,
           columns: Optional[List[str]] = None, limit: int = 50) -> dict:
    lib = dblib.read_dblib(dblib_path)
    limit = max(1, min(int(limit or 50), MAX_LIMIT))
    terms = [t for t in (search or "").split() if t]
    filters = {str(k): str(v) for k, v in (filters or {}).items() if str(v).strip()}
    if not terms and not filters:
        raise QueryError("give search text or filters (or list the tables)")
    tables = _pick_tables(lib, table)
    src = open_source(lib)
    started = time.monotonic()
    try:
        schema = _schema(lib, src)
        all_columns = bool(columns) and any(c == "*" for c in columns)
        plans, skipped = [], []
        for t in tables:
            have = schema.get(t, [])
            if not have:
                skipped.append({"table": t, "reason": "no columns (table missing?)"})
                continue
            key = dblib.key_field(lib, t, [dict.fromkeys(have)])
            fmap = {}
            for c in filters:
                real = _column(c, have)
                if real is None:
                    break
                fmap[real] = filters[c]
            else:
                scols = [key] + [c for c in (_column(n, have) for n in SEARCH_COLUMNS) if c and c != key]
                plans.append((t, key, scols, fmap, have))
                continue
            skipped.append({"table": t, "reason": "lacks a filtered column"})
        names = ["__key"] + list(RESULT_COLUMNS) + [c for c in (columns or []) if c != "*"] + list(filters)
        seen, out_names = set(), []
        for n in names:
            if n.lower() not in seen:
                seen.add(n.lower())
                out_names.append(n)
        rows, truncated = [], False
        if isinstance(src, AdoSource) and src.sql_server and len(plans) > 1:
            per = max(1, len(terms) * max(len(p[2]) for p in plans) + len(filters))
            batch = max(1, min(100, MAX_PARAMETERS // per))
            for i in range(0, len(plans), batch):
                chunk = plans[i:i + batch]
                got = src.select_many(chunk, out_names, terms, limit)
                # per table at most limit + 1 rows came back: more means truncated
                counts: Dict[str, int] = {}
                for r in got:
                    counts[r["__table"]] = counts.get(r["__table"], 0) + 1
                    if counts[r["__table"]] <= limit:
                        rows.append(r)
                truncated |= any(n > limit for n in counts.values())
                if len(rows) > limit:
                    break
        else:
            for t, key, scols, fmap, have in plans:
                out_cols = [key] + [c for c in (_column(n, have) for n in out_names[1:]) if c and c != key]
                got, more = src.select(t, key, out_cols, terms, scols, fmap, limit)
                truncated |= more
                for r in got:
                    row = {"__table": t, "__key": r.get(key, "")}
                    for n in out_names[1:]:
                        real = _column(n, have)
                        row[n] = r.get(real, "") if real else ""
                    rows.append(row)
                if len(rows) > limit:
                    break
        if len(rows) > limit:
            rows, truncated = rows[:limit], True
        if all_columns and rows:
            rows = _full_rows(lib, src, schema, rows)
        result_rows = []
        for r in rows:
            entry = {"table": r.pop("__table"), "key": r.pop("__key")}
            entry.update({k: v for k, v in r.items() if v not in ("", None) or k in RESULT_COLUMNS})
            result_rows.append(entry)
        return {"success": True, "dblib": lib["path"], "backend": src.kind, "provider": src.provider,
                "search": search, "filters": filters, "tables_searched": len(plans),
                "tables_skipped": skipped if len(skipped) <= 20 else len(skipped),
                "count": len(result_rows), "truncated": truncated,
                "seconds": round(time.monotonic() - started, 2), "rows": result_rows}
    finally:
        src.close()


def _full_rows(lib, src, schema, rows):
    """Every column of the rows found, fetched again by key."""
    out = []
    for r in rows:
        t = r["__table"]
        have = schema.get(t, [])
        key = dblib.key_field(lib, t, [dict.fromkeys(have)])
        got, _ = src.select(t, key, have, [], [], {key: r["__key"]}, 1)
        full = got[0] if got else {}
        out.append(dict({"__table": t, "__key": r["__key"]}, **{k: v for k, v in full.items() if k != key}))
    return out


def lookup(lib: dict, part: str, table: Optional[str] = None) -> Tuple[str, Dict[str, str]]:
    """(table, row with every column) of the part whose key is `part`, from a
    database reached through ADO; the counterpart of dblib.find_part's Excel
    path."""
    tables = _pick_tables(lib, table) if table else list(lib["tables"])
    src = open_source(lib)
    try:
        schema = _schema(lib, src)
        found = []
        plans = [(t, dblib.key_field(lib, t, [dict.fromkeys(schema.get(t, []))])) for t in tables if schema.get(t)]
        if isinstance(src, AdoSource) and src.sql_server and len(plans) > 1:
            batch = 100
            for i in range(0, len(plans), batch):
                chunk = plans[i:i + batch]
                # one small UNION on the key columns
                params, parts = [], []
                for t, k in chunk:
                    parts.append(f"SELECT N'{t.replace(chr(39), chr(39) * 2)}' AS [__table] FROM {quote(t)} "
                                 f"WHERE {quote(k)} = ?")
                    params.append(part.strip())
                got = AdoSource._rows(src._execute("SET NOCOUNT ON; " + " UNION ALL ".join(parts), params))
                found += [g["__table"] for g in got]
        else:
            for t, k in plans:
                got, _ = src.select(t, k, [k], [], [], {k: part}, 1)
                if got:
                    found.append(t)
        found = list(dict.fromkeys(found))
        if not found:
            raise dblib.DbLibError(f"'{part}' is not a key in {lib['name']}" + (f" table {tables[0]}" if table else ""))
        if len(found) > 1:
            raise dblib.DbLibError(f"'{part}' is in several tables ({', '.join(found)}); give table")
        t = found[0]
        have = schema[t]
        key = dblib.key_field(lib, t, [dict.fromkeys(have)])
        got, _ = src.select(t, key, have, [], [], {key: part}, 1)
        return t, dblib.Row(got[0])
    finally:
        src.close()
