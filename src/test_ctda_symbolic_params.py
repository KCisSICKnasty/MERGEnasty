import struct
import sys
sys.path.insert(0,'.')
from mergenasty.esp import fieldmap
from mergenasty.esp.binary import Group,Record,Subrecord
from mergenasty.esp.merge import MergeEngine
from test_positional_merge_and_cell_fields import make_plugin

def condition(func,p1=0x01000805,p2=0x01000805,flags=0,run_on=0):
    return struct.pack('<B3sIHHIIIII',flags,b'\0\0\0',0x01000805,func,0,p1,p2,run_on,0x01000805,0xffffffff)

def test_parameter_semantics():
    rows=[(74,0,0,[12]),(67,0,0,[12]),(310,0,0,[12]),(563,0,0,[12]),(59,0,0,[12]),(60,0,0,[12,16]),(60,2,0,[12]),(1,2,0,[]),(1,8,0,[]),(161,2,0,[]),(161,2,5,[12]),(161,10,5,[12]),(407,0,0,[]),(65535,0,0,[]),(74,4,2,[4,12,24])]
    for func,flags,run_on,expected in rows:
        data=condition(func,flags=flags,run_on=run_on)
        assert fieldmap.ctda_formid_offsets(data)==expected,(func,flags,run_on)
        actual=fieldmap.fix_ctda(data,lambda v:v+0x01000000)
        for offset in (4,12,16,24,28):
            before=struct.unpack_from('<I',data,offset)[0];after=struct.unpack_from('<I',actual,offset)[0]
            assert after==(before+0x01000000 if offset in expected else before),(func,offset)
    print('PASS:15 typed, global, alias, package-data, quest-stage and VATS cases')

def test_merge_preserves_integer_collision():
    kw=Record(b'KYWD',0,0x01000805,0,44,0,[Subrecord(b'EDID',b'Key\0')])
    a=make_plugin(['Fallout4.esm'],[Group(b'KYWD',0,0,0,0,[kw])],'A.esp')
    item=Record(b'MISC',0,0x02000901,0,44,0,[Subrecord(b'EDID',b'Item\0'),Subrecord(b'CTDA',condition(59)),Subrecord(b'CTDA',condition(1,flags=2))])
    b=make_plugin(['Fallout4.esm','A.esp'],[Group(b'MISC',0,0,0,0,[item])],'B.esp')
    out=MergeEngine('Merged.esp').merge([('A.esp',a),('B.esp',b)])
    records={r.find(b'EDID'):r for r in out.iter_records()};key=records[b'Key\0'].form_id
    first,second=[s.data for s in records[b'Item\0'].subrecords if s.code==b'CTDA']
    assert struct.unpack_from('<I',first,12)[0]==key
    assert struct.unpack_from('<I',first,16)[0]==0x01000805
    assert struct.unpack_from('<I',second,12)[0]==0x01000805
    print('PASS:actual merge preserves stage/alias integers that collide with a consumed FormID')

if __name__=='__main__':
    test_parameter_semantics()
    test_merge_preserves_integer_collision()
