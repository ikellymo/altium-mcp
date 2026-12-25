"""Unit tests for dblib_query (pure Python: the Excel path reads a real
workbook, the ADO path runs against a fake ADODB built on sqlite3).

Run from server/:  python -m unittest tests.test_dblib_query -v
"""
import os
import re
import sqlite3
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import dblib  # noqa: E402
import dblib_query  # noqa: E402
from tests.test_dblib import DBLIB, _xlsx  # noqa: E402

SQL_DBLIB = """[OutputDatabaseLinkFile]
Version=1.1
[DatabaseLinks]
ConnectionString = Provider=SQLNCLI11.1; User ID=u; Password="s3cret"; Initial Catalog=lib; Data Source=db.example.com,1433
[Table1]
TableName = Voltage Regulators - Linear
Enabled = True
[Table2]
TableName = Diodes - TVS
Enabled = True
[Table3]
TableName = z_Old
Enabled = False
[FieldMap1]
Options = FieldName=Voltage Regulators - Linear.Part Number|TableNameOnly=Voltage Regulators - Linear|FieldNameOnly=Part Number|FieldType=0|ParameterName=Part Number|VisibleOnAdd=False
[FieldMap2]
Options = FieldName=Diodes - TVS.Part Number|TableNameOnly=Diodes - TVS|FieldNameOnly=Part Number|FieldType=0|ParameterName=Part Number|VisibleOnAdd=False
[FieldMap3]
Options = FieldName=Voltage Regulators - Linear.Library Ref|TableNameOnly=Voltage Regulators - Linear|FieldNameOnly=Library Ref|FieldType=1|ParameterName=[Library Ref]|VisibleOnAdd=False
[FieldMap4]
Options = FieldName=Voltage Regulators - Linear.Library Path|TableNameOnly=Voltage Regulators - Linear|FieldNameOnly=Library Path|FieldType=1|ParameterName=[Library Path]|VisibleOnAdd=False
[FieldMap5]
Options = FieldName=Voltage Regulators - Linear.Footprint Ref 2|TableNameOnly=Voltage Regulators - Linear|FieldNameOnly=Footprint Ref 2|FieldType=1|ParameterName=[Footprint Ref 2]|VisibleOnAdd=False
"""

LDO = ["Part Number", "Description", "Manufacturer", "Library Ref", "Library Path", "Footprint Ref",
       "Footprint Ref 2", "Package / Case"]
TVS = ["Part Number", "Description", "Manufacturer"]


def _db():
    db = sqlite3.connect(":memory:", check_same_thread=False)
    db.execute("CREATE TABLE [Voltage Regulators - Linear] (" + ", ".join(f"[{c}] TEXT" for c in LDO) + ")")
    db.execute("CREATE TABLE [Diodes - TVS] (" + ", ".join(f"[{c}] TEXT" for c in TVS) + ")")
    db.execute("CREATE TABLE [z_Old] ([Part Number] TEXT)")
    rows = [("TPS7B4253QDDARQ1", "150 mA tracking LDO, 40 V", "Texas Instruments", "TPS7B4253",
             "SYMBOLS/TPS7B4253.SchLib", "HSOIC8", "", "8-PowerSOIC"),
            ("TPS7B4250QDBVRQ1", "50 mA tracking LDO", "Texas Instruments", "TPS7B4250",
             "SYMBOLS/TPS7B4250.SchLib", "SOT23-5", "SOT23-5-ALT", "SOT-23-5"),
            ("LM2936QM-3.3", "Ultra-low Iq LDO", "Texas Instruments", "LM2936", "SYMBOLS/LM2936.SchLib",
             "SOIC8", "", "8-SOIC"),
            ("50%_PART", "odd key", "Acme", "X", "X.SchLib", "", "", "")]
    db.executemany("INSERT INTO [Voltage Regulators - Linear] VALUES (?,?,?,?,?,?,?,?)", rows)
    db.executemany("INSERT INTO [Diodes - TVS] VALUES (?,?,?)",
                   [("SMBJ36CA", "TVS 36 V bidirectional tracking", "Littelfuse")])
    return db


def _to_sqlite(sql):
    """The T-SQL the module writes, in SQLite's dialect."""
    sql = sql.replace("SET NOCOUNT ON; ", "")
    sql = re.sub(r"CAST\((.*?) AS nvarchar\(\d+\)\)", r"\1", sql)
    sql = re.sub(r"N'((?:[^']|'')*)'", r"'\1'", sql)

    def top(m):
        return f"SELECT {m.group(2)} FROM {m.group(3)} LIMIT {m.group(1)}"
    # SELECT TOP n cols FROM [t] WHERE ...  ->  ... LIMIT n (innermost first)
    sql = re.sub(r"SELECT TOP (\d+) (.*?) FROM (\[[^\]]*\](?: WHERE .*?)?)(?=\) AS q|$)", top, sql)
    # LIKE with [%] escapes -> ESCAPE form
    return sql


class _Field:
    def __init__(self, name):
        self.Name = name


class _Fields:
    def __init__(self, names):
        self._names = names
        self.Count = len(names)

    def Item(self, i):
        return _Field(self._names[i])


class _Recordset:
    def __init__(self, names, rows):
        self.Fields = _Fields(names)
        self._rows = rows
        self.EOF = not rows
        self.State = 1

    def GetRows(self):
        return tuple(tuple(r[i] for r in self._rows) for i in range(len(self.Fields._names)))

    def Close(self):
        pass


class FakeAdo:
    """ADODB.Connection / Command over sqlite3: enough for dblib_query."""
    def __init__(self, db, providers_ok=("SQLNCLI11.1",)):
        self.db, self.providers_ok, self.sql = db, providers_ok, []

    def Dispatch(self, prog):
        fake = self
        if prog == "ADODB.Connection":
            class Cn:
                ConnectionTimeout = CommandTimeout = 0

                def Open(self, cs):
                    prov = re.search(r"Provider=([^;]*)", cs).group(1).strip()
                    if prov not in fake.providers_ok:
                        raise Exception(-2146824582, "Provider cannot be found",
                                        (0, "ADODB.Connection", f"Provider cannot be found. {cs}", None, 0, 0), None)

                def OpenSchema(self, kind):
                    rows = []
                    for (t,) in fake.db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
                        for c in fake.db.execute(f"PRAGMA table_info([{t}])"):
                            rows.append((t, c[1], c[0] + 1))
                    return _Recordset(["TABLE_NAME", "COLUMN_NAME", "ORDINAL_POSITION"], rows)

                def Close(self):
                    pass
            return Cn()
        if prog == "ADODB.Command":
            class Params:
                def __init__(self):
                    self.values = []

                def Append(self, p):
                    self.values.append(p)

            class Cmd:
                def __init__(self):
                    self.Parameters = Params()

                def CreateParameter(self, name, typ, direction, size, value):
                    return value

                def Execute(self):
                    sql = _to_sqlite(self.CommandText)
                    fake.sql.append((self.CommandText, list(self.Parameters.values)))
                    # SQL Server LIKE escapes ([%]) -> sqlite ESCAPE
                    vals = []
                    for v in self.Parameters.values:
                        vals.append(v.replace("[%]", "\\%").replace("[_]", "\\_").replace("[[]", "["))
                    sql = re.sub(r"LIKE \?", r"LIKE ? ESCAPE '\\'", sql)
                    cur = fake.db.execute(sql, vals)
                    names = [d[0] for d in cur.description]
                    return (_Recordset(names, cur.fetchall()), 0)
            return Cmd()
        raise AssertionError(prog)


class QueryTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        dblib_query._schema_cache.clear()

    def _sql_lib(self):
        path = os.path.join(self.dir, "Cel.DbLib")
        with open(path, "w") as f:
            f.write(SQL_DBLIB)
        os.makedirs(os.path.join(self.dir, "SYMBOLS"), exist_ok=True)
        open(os.path.join(self.dir, "SYMBOLS", "TPS7B4253.SchLib"), "w").close()
        return path

    def _patch(self, fake):
        client = types.SimpleNamespace(Dispatch=fake.Dispatch)
        win32com = types.SimpleNamespace(client=client)
        pythoncom = types.SimpleNamespace(CoInitialize=lambda: None, CoUninitialize=lambda: None)
        return mock.patch.dict(sys.modules, {"win32com": win32com, "win32com.client": client,
                                             "pythoncom": pythoncom})

    def test_mask(self):
        self.assertEqual(dblib_query.mask('a; Password="x;y"; b'), "a; Password=***; b")
        self.assertEqual(dblib_query.mask("PWD=abc;User=u"), "PWD=***;User=u")

    def test_like_pattern(self):
        self.assertEqual(dblib_query.like_pattern("50%_[x]", True), "%50[%][_][[]x]%")
        self.assertEqual(dblib_query.like_pattern("TPS7B*Q?", False), "TPS7B%Q_")

    def test_excel_search(self):
        lib = os.path.join(self.dir, "Lib.DbLib")
        with open(lib, "w") as f:
            f.write(DBLIB)
        _xlsx(os.path.join(self.dir, "Lib.xlsx"))
        r = dblib_query.search(lib, "resistor 1K")
        self.assertEqual((r["backend"], r["count"]), ("excel", 1))
        self.assertEqual(r["rows"][0]["key"], "R-1K")
        self.assertEqual(r["rows"][0]["table"], "Resistor$")
        self.assertEqual(dblib_query.search(lib, "", filters={"Footprint Ref": "R06*"})["count"], 1)
        self.assertEqual(dblib_query.search(lib, "", filters={"Footprint Ref": "R06"})["count"], 0)
        self.assertEqual(dblib_query.search(lib, "capacitor")["count"], 0)
        t = dblib_query.list_tables(lib, "Resistor")
        self.assertEqual(t["tables"][0]["key"], "PartNr")
        self.assertIn("Footprint Ref", t["tables"][0]["column_names"])

    def test_sql_search_union(self):
        fake = FakeAdo(_db())
        with self._patch(fake):
            r = dblib_query.search(self._sql_lib(), "tracking", limit=10)
        self.assertEqual(r["provider"], "SQLNCLI11.1")
        self.assertEqual(r["tables_searched"], 2)          # z_Old is disabled
        self.assertEqual(sorted(x["key"] for x in r["rows"]), ["SMBJ36CA", "TPS7B4250QDBVRQ1", "TPS7B4253QDDARQ1"])
        self.assertEqual(len(fake.sql), 1)                  # one UNION query for both tables
        self.assertIn("UNION ALL", fake.sql[0][0])
        self.assertNotIn("tracking", fake.sql[0][0])        # search text only as parameters
        self.assertNotIn("s3cret", str(r))

    def test_sql_words_filters_and_limit(self):
        fake = FakeAdo(_db())
        with self._patch(fake):
            lib = self._sql_lib()
            r = dblib_query.search(lib, "tracking 150", table="Linear")
            self.assertEqual([x["key"] for x in r["rows"]], ["TPS7B4253QDDARQ1"])
            r = dblib_query.search(lib, "", filters={"package / case": "SOT-23*"})
            self.assertEqual([x["key"] for x in r["rows"]], ["TPS7B4250QDBVRQ1"])
            self.assertEqual(r["tables_skipped"][0]["table"], "Diodes - TVS")
            r = dblib_query.search(lib, "texas", limit=2)
            self.assertEqual((r["count"], r["truncated"]), (2, True))
            r = dblib_query.search(lib, "50%")                # % taken literally
            self.assertEqual([x["key"] for x in r["rows"]], ["50%_PART"])
            r = dblib_query.search(lib, "LM2936", columns=["*"])
            self.assertEqual(r["rows"][0]["Package / Case"], "8-SOIC")

    def test_provider_fallback_and_errors(self):
        fake = FakeAdo(_db(), providers_ok=("MSOLEDBSQL",))
        with self._patch(fake):
            r = dblib_query.search(self._sql_lib(), "LM2936")
            self.assertEqual(r["provider"], "MSOLEDBSQL")
        fake = FakeAdo(_db(), providers_ok=())
        with self._patch(fake):
            with self.assertRaises(dblib.DbLibError) as e:
                dblib_query.search(self._sql_lib(), "LM2936")
        self.assertIn("cannot open", str(e.exception))
        self.assertNotIn("s3cret", str(e.exception))
        with self.assertRaisesRegex(dblib.DbLibError, "no enabled table"):
            with self._patch(FakeAdo(_db())):
                dblib_query.search(self._sql_lib(), "x", table="Capacitors")
        with self.assertRaisesRegex(dblib.DbLibError, "search text or filters"):
            dblib_query.search(self._sql_lib(), "  ")

    def test_place_from_sql(self):
        fake = FakeAdo(_db())
        with self._patch(fake):
            op = dblib.place_operation({"op": "place_component", "dblib": self._sql_lib(),
                                        "part_number": "TPS7B4253QDDARQ1", "designator": "U1", "x": 0, "y": 0})
        self.assertEqual((op["symbol"], op["db_table"]), ("TPS7B4253", "Voltage Regulators - Linear"))
        self.assertTrue(op["library"].endswith(os.path.join("SYMBOLS", "TPS7B4253.SchLib")))
        self.assertEqual(op["db_footprints"], ["HSOIC8"])
        # No Comment column: the symbol keeps its own comment (ApplyDbLink fills in a blank one)
        self.assertEqual(op["comment"], "")
        with self._patch(FakeAdo(_db())):
            with self.assertRaisesRegex(dblib.DbLibError, "not a key"):
                dblib.place_operation({"dblib": self._sql_lib(), "part_number": "NOPE"})

    def test_footprint_ref_spelled_with_a_space(self):
        fake = FakeAdo(_db())
        lib = self._sql_lib()
        open(os.path.join(self.dir, "SYMBOLS", "TPS7B4250.SchLib"), "w").close()
        with self._patch(fake):
            op = dblib.place_operation({"dblib": lib, "part_number": "TPS7B4250QDBVRQ1", "designator": "U2",
                                        "x": 0, "y": 0})
        self.assertEqual(op["db_footprints"], ["SOT23-5", "SOT23-5-ALT"])


if __name__ == "__main__":
    unittest.main()
