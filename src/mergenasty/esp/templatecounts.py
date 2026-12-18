import struct

def repair_template_counts(plugin):
    changes=[]
    for record in plugin.iter_records():
        counts=[s for s in record.subrecords if s.code==b'OBTE']
        actual=sum(s.code==b'OBTS' for s in record.subrecords)
        if len(counts)!=1 or len(counts[0].data)!=4 or not actual:continue
        if record.type not in (b'ARMO',b'WEAP',b'NPC_',b'FURN'):continue
        before=struct.unpack('<I',counts[0].data)[0]
        if before==actual:continue
        counts[0].data=struct.pack('<I',actual)
        changes.append({'record':f'{record.form_id:08X}','type':record.type.decode(),'before':before,'after':actual})
    return changes
