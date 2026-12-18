import struct
import unittest
from types import SimpleNamespace
from mergenasty.esp.binary import Record,Subrecord
from mergenasty.esp.templatecounts import repair_template_counts

class TemplateCountTests(unittest.TestCase):
    def make(self,declared,actual):
        record=Record(b'ARMO',0,0x800,0,131,0,[Subrecord(b'OBTE',struct.pack('<I',declared))]+[Subrecord(b'OBTS',bytes([i])) for i in range(actual)])
        return record,SimpleNamespace(iter_records=lambda:iter([record]))
    def test_reported_right_leg(self):
        r,p=self.make(9,6);old=[s.data for s in r.subrecords[1:]]
        self.assertEqual(repair_template_counts(p),[{'record':'00000800','type':'ARMO','before':9,'after':6}]);self.assertEqual([s.data for s in r.subrecords[1:]],old)
    def test_valid_is_unchanged(self):
        r,p=self.make(6,6);self.assertEqual(repair_template_counts(p),[])
    def test_repeat_is_unchanged(self):
        r,p=self.make(14,12);self.assertEqual(len(repair_template_counts(p)),1);self.assertEqual(repair_template_counts(p),[])
    def test_empty_template_not_guessed(self):
        r,p=self.make(1,0);self.assertEqual(repair_template_counts(p),[]);self.assertEqual(struct.unpack('<I',r.subrecords[0].data)[0],1)

if __name__=='__main__':unittest.main()
