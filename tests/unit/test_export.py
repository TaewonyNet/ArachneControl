"""GT-export: 수집 payload → 표(레코드) 변환과 CSV 직렬화 — 순수 함수."""
from __future__ import annotations

from arachne.domain.export import payload_records, rows_to_csv, safe_cell, table_rows


def _items(*pairs: tuple[str, str]) -> list[dict[str, str]]:
    return [{"field": f, "value": v} for f, v in pairs]


def test_items_grouped_into_records_GT_export() -> None:
    """GT-export: [{field,value}] 가 필드 순서대로 반복되면 요소 하나 = 레코드 하나."""
    payload = {"items": _items(("text", "노트"), ("href", "/1"), ("text", "젤펜"), ("href", "/2"))}
    assert payload_records(payload) == [{"text": "노트", "href": "/1"}, {"text": "젤펜", "href": "/2"}]


def test_missing_field_starts_no_phantom_record_GT_export() -> None:
    """GT-export: 같은 필드가 다시 나오면 새 레코드 — 중간에 빠진 필드는 빈칸."""
    payload = {"items": _items(("text", "a"), ("text", "b"), ("href", "/b"))}
    assert payload_records(payload) == [{"text": "a"}, {"text": "b", "href": "/b"}]


def test_other_payload_shapes_GT_export() -> None:
    """GT-export: 레코드 목록(예: v1 랭킹 스크립트의 ranking)·단일 값도 표로."""
    assert payload_records({"ranking": [{"rank": 1, "title": "가"}, {"rank": 2, "title": "나"}]}) == [
        {"rank": 1, "title": "가"}, {"rank": 2, "title": "나"}]
    assert payload_records({"title": "페이지"}) == [{"title": "페이지"}]
    assert payload_records({}) == []


def test_table_rows_adds_meta_and_union_columns_GT_export() -> None:
    """GT-export: 수집 행마다 시각·사이트·출처를 붙이고, 열은 처음 나온 순서의 합집합."""
    cols, rows = table_rows([
        {"received_at": "2026-12-08T01:00:00", "target": "shop.test",
         "payload": {"source": "extract", "items": _items(("text", "노트"), ("href", "/1"))}},
        {"received_at": "2026-12-08T00:00:00", "target": "news.test", "payload": {"title": "제목"}},
    ])
    assert cols == ["received_at", "target", "source", "text", "href", "title"]
    assert rows[0] == {"received_at": "2026-12-08T01:00:00", "target": "shop.test", "source": "extract",
                       "text": "노트", "href": "/1"}
    assert rows[1]["source"] == "site" and rows[1]["title"] == "제목"


def test_csv_has_bom_and_blocks_formula_injection_GT_export() -> None:
    """GT-export: 엑셀 한글용 BOM, 수식으로 시작하는 값(=,+,-,@)은 ' 를 붙여 글자로."""
    text = rows_to_csv(["text", "n"], [{"text": "=HYPERLINK(\"x\")", "n": 3}, {"text": "가죽, 필통"}])
    assert text.startswith("﻿")
    lines = text.lstrip("﻿").splitlines()
    assert lines == ["text,n", "\"'=HYPERLINK(\"\"x\"\")\",3", "\"가죽, 필통\","]
    assert safe_cell("-1") == "'-1" and safe_cell(None) == "" and safe_cell(5) == "5" and safe_cell(-2) == "-2"
