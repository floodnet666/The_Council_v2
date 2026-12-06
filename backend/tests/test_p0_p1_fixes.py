import os
import tempfile
import warnings
from decimal import Decimal
import pytest
import polars as pl
from fastapi.testclient import TestClient

from engines.data_engine import DataEngine
from engines.semantic_engine import SemanticEngine
from utils.json_utils import sanitize_for_json, safe_json_dumps


def _write_temp_csv(content: str) -> str:
    fd, path = tempfile.mkstemp(suffix=".csv")
    os.close(fd)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(content)
    return path


def _reset_data_engine_cache():
    DataEngine._global_lazy_df = None
    DataEngine._global_scanned_file = None
    DataEngine._global_ctx = None
    if hasattr(DataEngine, "_cache"):
        DataEngine._cache.clear()


def test_currency_column_detected_as_float_and_summed():
    _reset_data_engine_cache()
    csv_text = (
        "Store Name,Sale (Dollars)\n"
        'Store A,"$1,200.50"\n'
        'Store B,"$500.00"\n'
        'Store C,"$75.25"\n'
    )
    path = _write_temp_csv(csv_text)
    try:
        eng = DataEngine()
        assert eng.load_data(path) is True
        schema = eng.df.collect_schema()
        assert schema["sale_dollars"] == pl.Float64, f"Expected Float64, got {schema['sale_dollars']}"
        res = eng.execute_sql("SELECT SUM(sale_dollars) AS total FROM data")
        assert "error" not in res
        assert abs(res["data"][0]["total"] - 1775.75) < 1e-6
    finally:
        os.remove(path)


def test_boolean_t_f_and_blank_cells():
    _reset_data_engine_cache()
    csv_text = (
        "id,is_active\n"
        "1,t\n"
        "2,f\n"
        "3,True\n"
        "4,False\n"
        "5,\n"
    )
    path = _write_temp_csv(csv_text)
    try:
        eng = DataEngine()
        assert eng.load_data(path) is True
        vals = eng.df.select("is_active").collect()["is_active"].to_list()
        assert vals == [True, False, True, False, None]
    finally:
        os.remove(path)


def test_date_format_detection_uses_full_sample_not_row_zero():
    _reset_data_engine_cache()
    csv_text = (
        "order_date,amount\n"
        "01/05/2024,10.0\n"
        "25/05/2024,20.0\n"
        "15/06/2024,30.0\n"
    )
    path = _write_temp_csv(csv_text)
    try:
        eng = DataEngine()
        assert eng.load_data(path) is True
        dates = eng.df.select("order_date").collect()["order_date"].to_list()
        assert [str(d) for d in dates] == ["2024-05-01", "2024-05-25", "2024-06-15"]
    finally:
        os.remove(path)


def test_global_cache_preserves_metadata_and_invalidates_on_change():
    _reset_data_engine_cache()
    path = _write_temp_csv("city,sales\nDes Moines,100\nWaterloo,200\n")
    try:
        eng1 = DataEngine()
        assert eng1.load_data(path) is True
        assert eng1.metadata.get("file_size", 0) > 0
        assert eng1.metadata.get("source") == os.path.realpath(path) or eng1.metadata.get("source") == path

        eng2 = DataEngine()
        assert eng2.load_data(path) is True
        assert eng2.metadata.get("file_size", 0) > 0
        assert eng2.metadata.get("semantic_types") == eng1.metadata.get("semantic_types")

        # Modify file -> cache must invalidate
        with open(path, "w", encoding="utf-8") as f:
            f.write("city,sales,extra\nDes Moines,100,1\nWaterloo,200,2\nCedar Rapids,300,3\n")
        eng3 = DataEngine()
        assert eng3.load_data(path) is True
        assert "extra" in eng3.df.collect_schema().names()
    finally:
        os.remove(path)


def test_header_deduplication_and_derive_columns_without_date():
    _reset_data_engine_cache()
    csv_text = (
        "Sales ($),Sales,quantity,price\n"
        "10,20,2,5.0\n"
        "30,40,3,10.0\n"
    )
    path = _write_temp_csv(csv_text)
    try:
        eng = DataEngine()
        assert eng.load_data(path) is True
        cols = eng.df.collect_schema().names()
        assert len(cols) == len(set(cols))
        assert "sales" in cols and "sales_2" in cols
        assert "vendas" in cols
        vendas_vals = eng.df.select("vendas").collect()["vendas"].to_list()
        assert vendas_vals == [10.0, 30.0]
    finally:
        os.remove(path)


def test_semantic_engine_word_boundaries_category_operator_and_integer_year():
    se = SemanticEngine()
    df = pl.DataFrame({
        "products": ["A", "B", "C", "D"] * 5,
        "units": [10, 20, 30, 40] * 5,
        "costs": [1.5, 2.5, 3.5, 4.5] * 5,
        "whiskey_brand": ["Jack", "Jim", "Jameson", "Maker"] * 5,
        "year": [2022, 2023, 2022, 2023] * 5,
        "status": [1, 2, 1, 2] * 5,
        "sku_note": ["item-alpha"] * 19 + ["Part 12-34-56"],
    })
    meta = se.detect_semantic_types(df)
    assert meta["products"]["semantic_type"] != "DATE"
    assert meta["units"]["semantic_type"] == "MEASURE"
    assert meta["costs"]["semantic_type"] == "MEASURE"
    assert meta["whiskey_brand"]["semantic_type"] != "ID"
    assert meta["status"]["semantic_type"] == "CATEGORY"
    assert meta["year"]["suggested_dtype"] != "Date"
    assert meta["sku_note"]["suggested_dtype"] != "Date"


def test_post_row_200_decimals_not_nulled():
    _reset_data_engine_cache()
    rows = ["amount"] + ["10"] * 205 + ["10.5"]
    path = _write_temp_csv("\n".join(rows) + "\n")
    try:
        eng = DataEngine()
        assert eng.load_data(path) is True
        vals = eng.df.select("amount").collect()["amount"].to_list()
        assert vals[-1] == 10.5
        assert None not in vals
    finally:
        os.remove(path)


def test_execute_sql_blocks_file_reader_functions_and_no_deprecation_warning():
    _reset_data_engine_cache()
    path = _write_temp_csv("a,b\n1,2\n")
    try:
        eng = DataEngine()
        assert eng.load_data(path) is True
        sec_res = eng.execute_sql("SELECT * FROM read_csv('e:/The_Council_v2/backend/.env.example')")
        assert "error" in sec_res
        assert "read_csv" in sec_res["error"].lower() or "security" in sec_res["error"].lower() or "disallowed" in sec_res["error"].lower()

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            ok_res = eng.execute_sql("SELECT SUM(a) AS s FROM data")
        assert "error" not in ok_res
        assert not any("streaming" in str(w.message).lower() for w in caught)
    finally:
        os.remove(path)


def test_json_utils_sanitizes_nan_inf_and_decimal():
    payload = {"a": float("nan"), "b": float("inf"), "c": float("-inf"), "d": Decimal("12.34")}
    clean = sanitize_for_json(payload)
    assert clean == {"a": None, "b": None, "c": None, "d": 12.34}
    dumped = safe_json_dumps(payload, allow_nan=False)
    assert "null" in dumped and "12.34" in dumped


def test_upload_and_path_traversal_security():
    from main import app
    with TestClient(app) as client:
        # Path traversal in /upload or disallowed extension
        bad_ext = client.post("/upload", files={"file": ("evil.exe", b"mz", "application/octet-stream")})
        assert bad_ext.status_code == 400

        dotdot = client.post("/upload", files={"file": ("..", b"bad", "text/csv")})
        assert dotdot.status_code == 400

        # Path traversal in /chat
        chat_bad = client.post("/chat", json={"message": "summarize", "session_id": "sec_test", "file_path": "../README.md"})
        assert chat_bad.status_code in (400, 403) or chat_bad.json().get("status") == "error"
