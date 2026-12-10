"""Read glyph allocations from a native player SMSG_TALENTS_INFO payload.

Glyph effects are not ordinary allocated talents or a guaranteed learned
spellbook row. Keep an absent snapshot distinct from six observed empty slots.
This module reads bytes; it sends no packets and changes no player state.
"""
from __future__ import annotations
import struct


def player_glyph_snapshot(data: bytes) -> dict:
    if not isinstance(data,bytes) or len(data)<7 or data[0]!=0:
        raise ValueError('Complete native player talent payload required')
    points,count,active=struct.unpack_from('<IBB',data,1)
    if count>2 or active>=max(1,count):
        raise ValueError('Invalid native talent-spec header')
    offset=7;specs=[]
    for index in range(count):
        if offset>=len(data):raise ValueError('Truncated talent count')
        talents=data[offset];offset+=1
        if len(data)-offset<talents*5+1:raise ValueError('Truncated talent allocation')
        seen=set()
        for _ in range(talents):
            talent,rank=struct.unpack_from('<IB',data,offset);offset+=5
            if not talent or rank>4 or talent in seen:raise ValueError('Invalid native talent allocation')
            seen.add(talent)
        glyph_count=data[offset];offset+=1
        if glyph_count>6 or len(data)-offset<glyph_count*2:raise ValueError('Invalid or truncated glyph allocation')
        glyphs=list(struct.unpack_from('<'+'H'*glyph_count,data,offset));offset+=glyph_count*2
        specs.append({'index':index,'glyphs':glyphs,'slots_observed':glyph_count})
    if offset!=len(data):raise ValueError('Trailing native talent bytes')
    return {'known':count>0,'free_points':points,'active_spec':active if count else None,
            'specs':specs,'source':'native_player_talent_info'}
