"""Tests for SQL statement splitting and USE parsing."""

from __future__ import annotations

from sleepybricks.core.statements import UseTarget, parseUse, splitStatements


def testSingleStatementUnchanged() -> None:
    assert splitStatements("select 1") == ["select 1"]
    assert splitStatements("  select 1 ;  ") == ["select 1"]


def testSplitsOnTopLevelSemicolons() -> None:
    assert splitStatements("select 1; select 2;\nselect 3") == ["select 1", "select 2", "select 3"]


def testSemicolonsInsideQuotesAndCommentsAreLiteral() -> None:
    sql = """
    select 'a;b' as s, "c;d" as t, `e;f` from x; -- trailing; comment
    /* block; comment */ select 'it''s; fine', 'back\\'slash;';
    """
    assert splitStatements(sql) == [
        "select 'a;b' as s, \"c;d\" as t, `e;f` from x",
        "-- trailing; comment\n    /* block; comment */ select 'it''s; fine', 'back\\'slash;'",
    ]


def testDropsEmptyAndCommentOnlyPieces() -> None:
    assert splitStatements(";;  -- nothing here\n; /* nope */ ;") == []
    assert splitStatements("select 1;;; -- done") == ["select 1"]


def testParseUseVariants() -> None:
    assert parseUse("USE CATALOG main") == UseTarget("main", None)
    assert parseUse("use schema sales") == UseTarget(None, "sales")
    assert parseUse("USE DATABASE sales") == UseTarget(None, "sales")
    assert parseUse("use sales") == UseTarget(None, "sales")
    assert parseUse("USE main.sales") == UseTarget("main", "sales")
    assert parseUse("USE SCHEMA `my cat`.`we.ird`") == UseTarget("my cat", "we.ird")
    assert parseUse("-- switch\nUSE CATALOG main") == UseTarget("main", None)


def testParseUseIgnoresOtherStatements() -> None:
    assert parseUse("select * from users") is None
    assert parseUse("USE CATALOG a.b") is None
    assert parseUse("user_defined_thing()") is None
