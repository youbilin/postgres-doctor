"""Tokenizer and statement-splitter fidelity tests.

These guard the core promise of the project: a comment, a string literal or a
dollar quoted body must never be mistaken for executable DDL.
"""

from __future__ import annotations

import unittest

from postgres_doctor.sql.lexer import NUMBER, OP, PARAM, PUNCT, QIDENT, STRING, WORD, tokenize
from postgres_doctor.sql.statements import split_statements


class TestLexer(unittest.TestCase):
    def test_line_comment_is_dropped(self) -> None:
        tokens = tokenize("-- SELECT * FROM t\nSELECT 1;")
        self.assertEqual([token.text for token in tokens], ["SELECT", "1", ";"])

    def test_block_comment_nests(self) -> None:
        tokens = tokenize("/* outer /* inner */ still comment */ SELECT 1;")
        self.assertEqual([token.text for token in tokens], ["SELECT", "1", ";"])

    def test_doubled_quote_escape(self) -> None:
        tokens = tokenize("SELECT 'it''s fine';")
        string = next(token for token in tokens if token.kind == STRING)
        self.assertEqual(string.text, "'it''s fine'")

    def test_escape_string_keeps_backslash(self) -> None:
        body = "E" + "'" + "a" + chr(92) + "'" + "b" + "'"
        sql = "SELECT " + body + ";"
        tokens = tokenize(sql)
        string = next(token for token in tokens if token.kind == STRING)
        self.assertEqual(string.text, body)

    def test_dollar_quoted_body_is_single_token(self) -> None:
        sql = "CREATE FUNCTION f() RETURNS int AS $body$ SELECT 1; $body$ LANGUAGE sql;"
        tokens = tokenize(sql)
        bodies = [token for token in tokens if token.kind == STRING]
        self.assertEqual(len(bodies), 1)
        self.assertIn("SELECT 1;", bodies[0].text)
        semicolons = [token for token in tokens if token.kind == PUNCT and token.text == ";"]
        self.assertEqual(len(semicolons), 1)

    def test_quoted_identifier(self) -> None:
        tokens = tokenize('SELECT "Weird ""Column""" FROM t;')
        ident = next(token for token in tokens if token.kind == QIDENT)
        self.assertEqual(ident.text, '"Weird ""Column"""')

    def test_positions_track_lines_and_columns(self) -> None:
        tokens = tokenize("SELECT 1;\n  SELECT 2;")
        second = [token for token in tokens if token.kind == WORD][1]
        self.assertEqual((second.line, second.column), (2, 3))

    def test_offsets_reconstruct_source(self) -> None:
        sql = "SELECT a::int, b->>'k', $1 FROM t;"
        tokens = tokenize(sql)
        for token in tokens:
            self.assertEqual(sql[token.start : token.end], token.text)

    def test_multi_character_operators(self) -> None:
        tokens = tokenize("SELECT a || b, c::text, d ->> 'k', e ~* 'x';")
        operators = [token.text for token in tokens if token.kind == OP]
        self.assertIn("||", operators)
        self.assertIn("::", operators)
        self.assertIn("->>", operators)
        self.assertIn("~*", operators)

    def test_numbers_and_params(self) -> None:
        tokens = tokenize("SELECT 1, 2.5, .5, 0x1f, $1;")
        numbers = [token.text for token in tokens if token.kind == NUMBER]
        self.assertEqual(numbers, ["1", "2.5", ".5", "0x1f"])
        params = [token.text for token in tokens if token.kind == PARAM]
        self.assertEqual(params, ["$1"])


class TestStatementSplitter(unittest.TestCase):
    def test_semicolon_inside_parens_does_not_split(self) -> None:
        sql = "CREATE RULE r AS ON INSERT TO t DO (INSERT INTO log VALUES (1));"
        statements = split_statements(sql)
        self.assertEqual(len(statements), 1)

    def test_transaction_block_flag(self) -> None:
        sql = "BEGIN;\nCREATE INDEX CONCURRENTLY i ON t (a);\nCOMMIT;\nSELECT 1;"
        statements = split_statements(sql)
        flags = [(item.verb, item.in_transaction) for item in statements]
        self.assertEqual(
            flags,
            [("BEGIN", False), ("CREATE", True), ("COMMIT", False), ("SELECT", False)],
        )

    def test_statement_text_and_span(self) -> None:
        sql = "SELECT 1;\nSELECT 2;"
        statements = split_statements(sql)
        self.assertEqual(statements[0].text, "SELECT 1")
        self.assertEqual(statements[1].line, 2)

    def test_starts_with_ignores_punctuation(self) -> None:
        statements = split_statements("CREATE UNIQUE INDEX CONCURRENTLY i ON t (a);")
        self.assertTrue(statements[0].starts_with("CREATE", "UNIQUE", "INDEX"))
        self.assertTrue(statements[0].contains("CREATE", "UNIQUE", "INDEX", "CONCURRENTLY"))


if __name__ == "__main__":
    unittest.main()
