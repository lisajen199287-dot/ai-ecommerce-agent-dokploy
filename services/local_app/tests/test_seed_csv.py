import unittest

from aiec.seed_csv import parse
from aiec.store import Failure


def mapping(*names):
    return dict(fields=[dict(source_field=k, target=dict(id=k)) for k in names], identity_fields=list(names))


class SeedCSVTests(unittest.TestCase):
    def test_preserves_long_identifiers_and_accounts_for_duplicate_blank_and_invalid_rows(self):
        content = b'id\n0001\n 0001 \n900719925474099312345\n""\nbad\tid\n'
        value = parse(content, mapping('id'), lambda: None)
        self.assertEqual((value['input_count'], value['valid'], value['duplicates'], value['rejected']), (5, 2, 1, 2))
        self.assertEqual(value['identities'], [['0001'], ['900719925474099312345']])
        self.assertEqual(value['rows'][1]['raw_identity'], [' 0001 '])
        self.assertEqual(value['rows'][1]['duplicate_of'], 1)
        self.assertEqual(value['rows'][3]['reason'], 'missing_identity')

    def test_composite_identifiers_are_not_ambiguous_concatenations_and_remain_case_sensitive(self):
        value = parse(b'left,right\nab,c\na,bc\nAB,c\nab,c\n', mapping('left', 'right'), lambda: None)
        self.assertEqual(value['identities'], [['ab', 'c'], ['a', 'bc'], ['AB', 'c']])
        self.assertEqual((value['valid'], value['duplicates']), (3, 1))

    def test_bom_multiline_records_empty_records_and_column_errors_have_a_logical_and_physical_ledger(self):
        content = '\ufeffid,note\r\n0001,"line1\r\nline2"\r\n\r\n0002\r\n0003,ok\r\n'.encode()
        value = parse(content, mapping('id'), lambda: None)
        self.assertEqual((value['input_count'], value['valid'], value['rejected']), (4, 2, 2))
        self.assertEqual([(r['line_start'], r['line_end']) for r in value['rows']], [(2, 3), (4, 4), (5, 5), (6, 6)])
        self.assertEqual(value['identities'], [['0001'], ['0003']])

    def test_no_truncated_prefix_is_returned_for_malformed_csv_bad_encoding_or_capacity_exhaustion(self):
        for content in [b'id\n0001\n"unterminated', b'id\n\xff', b'id\na\0b', b'id\n' + b'A\n' * 501, b'id\n' + b'1' * (1024 * 1024)]:
            with self.subTest(bytes=len(content)), self.assertRaises(Failure):
                parse(content, mapping('id'), lambda: None)
        self.assertEqual(parse(b'id\n' + b'A\n' * 500, mapping('id'), lambda: None)['input_count'], 500)

    def test_missing_mapped_identity_column_and_duplicate_headers_are_rejected_before_rows(self):
        for content in [b'other\nA\n', b'id,id\nA,A\n']:
            with self.assertRaises(Failure):
                parse(content, mapping('id'), lambda: None)

    def test_current_access_and_cancellation_checks_can_stop_each_record(self):
        calls = []
        def check():
            calls.append(1)
            if len(calls) == 2:
                raise Failure(403, 'source withdrawn')
        with self.assertRaises(Failure):
            parse(b'id\nA\nB\nC\n', mapping('id'), check)
        self.assertEqual(len(calls), 2)

    def test_control_characters_in_quoted_identity_are_rejected_even_at_the_edges(self):
        value = parse(b'id\n" A\t"\n"B\nC"\nD\n', mapping('id'), lambda: None)
        self.assertEqual((value['valid'], value['rejected']), (1, 2))
        self.assertEqual(value['identities'], [['D']])
