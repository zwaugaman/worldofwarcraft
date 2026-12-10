import struct,unittest,json
from pathlib import Path
from raid_glyphs import player_glyph_snapshot

def packet(specs,active=0):
    b=bytearray(struct.pack('<BIBB',0,0,len(specs),active))
    for glyphs in specs:
        b.extend(struct.pack('<BIBB',1,1666,0,len(glyphs)))
        b.extend(struct.pack('<'+'H'*len(glyphs),*glyphs))
    return bytes(b)

class NativeGlyphSnapshot(unittest.TestCase):
 def test_captured_native_tank_glyph_packets(self):
  fixtures=json.loads((Path(__file__).parent/'testdata/native_tank_glyphs.json').read_text())
  for name,row in fixtures.items():
   with self.subTest(name=name):
    observed=player_glyph_snapshot(bytes.fromhex(row['hex']));self.assertEqual(observed['active_spec'],row['active_spec'])
    self.assertEqual(observed['specs'][observed['active_spec']]['glyphs'],[row['glyph'],0,0,0,0,0])
 def test_active_and_alternate_specs_keep_their_own_slot_values(self):
  r=player_glyph_snapshot(packet([[506,0,0,0,0,0],[190,0,0,0,0,0]],1))
  self.assertTrue(r['known']);self.assertEqual(r['active_spec'],1);self.assertEqual(r['specs'][0]['glyphs'][0],506);self.assertEqual(r['specs'][1]['glyphs'][0],190)
 def test_six_observed_empty_slots_are_distinct_from_no_spec_snapshot(self):
  r=player_glyph_snapshot(packet([[0]*6]));self.assertTrue(r['known']);self.assertEqual(r['specs'][0]['slots_observed'],6)
  r=player_glyph_snapshot(packet([]));self.assertFalse(r['known']);self.assertIsNone(r['active_spec'])
 def test_every_truncated_prefix_and_trailing_data_is_rejected(self):
  raw=packet([[506,0,0,0,0,0]])
  for length in range(len(raw)):
   with self.subTest(length=length),self.assertRaises(ValueError):player_glyph_snapshot(raw[:length])
  with self.assertRaises(ValueError):player_glyph_snapshot(raw+b'\0')
 def test_pet_invalid_active_spec_and_excess_glyph_count_are_rejected(self):
  raw=packet([[0]*6])
  for value in (b'\1'+raw[1:],packet([[0]*6],1),packet([[0]*7])):
   with self.assertRaises(ValueError):player_glyph_snapshot(value)

if __name__=='__main__':unittest.main()
