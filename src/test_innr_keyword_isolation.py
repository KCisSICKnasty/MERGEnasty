import struct
import unittest
from mergenasty.esp.binary import Record, Subrecord
from mergenasty.esp.merge import MergeEngine

def record(kind, keywords):
    subs = [Subrecord(b'EDID', b'NamingRegression\0')]
    for index, values in enumerate(keywords):
        if kind == b'INNR':
            subs.extend([Subrecord(b'VNAM', struct.pack('<I', 1)), Subrecord(b'WNAM', ('Rule' + str(index)).encode() + b'\0')])
        subs.extend([Subrecord(b'KSIZ', struct.pack('<I', len(values))), Subrecord(b'KWDA', struct.pack('<' + 'I' * len(values), *values))])
    return Record(kind, 0, 0x800, 0, 131, 0, subs)

class KeywordIsolation(unittest.TestCase):
    def test_separate_naming_conditions_survive(self):
        winner = record(b'INNR', [[0x1001], [0x1002]])
        donor = record(b'INNR', [[0x2001], [0x2002]])
        merged = MergeEngine._union_keywords(None, winner, [donor, winner])
        self.assertEqual(merged.raw_payload(), winner.raw_payload())
        self.assertEqual(merged.find_all(b'KWDA'), [struct.pack('<I', 0x1001), struct.pack('<I', 0x1002)])

    def test_single_naming_rule_keeps_its_condition(self):
        winner = record(b'INNR', [[0x1001]])
        donor = record(b'INNR', [[0x2001]])
        merged = MergeEngine._union_keywords(None, winner, [donor, winner])
        self.assertEqual(merged.raw_payload(), winner.raw_payload())

    def test_record_level_armor_keywords_still_union(self):
        winner = record(b'ARMO', [[0x1001, 0x1002]])
        donor = record(b'ARMO', [[0x1002, 0x2001]])
        merged = MergeEngine._union_keywords(None, winner, [winner, donor])
        self.assertEqual(merged.find(b'KSIZ'), struct.pack('<I', 3))
        self.assertEqual(merged.find(b'KWDA'), struct.pack('<III', 0x1001, 0x1002, 0x2001))

if __name__ == '__main__':
    unittest.main()
