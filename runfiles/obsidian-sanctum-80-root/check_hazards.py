import argparse,hashlib,json,struct
import manage
from fixture_runtime import execute,seal
p=argparse.ArgumentParser();p.add_argument('--offline',action='store_true');args=p.parse_args()
d=None if args.offline else manage.initialize();source=(manage.HERE/"party.lua").read_text()
def invoke(code):return execute(code) if args.offline else d.lua("Ascot",seal(code))
old=manage.lab.read_json(manage.HERE/"wave-fixture-payload.json")["code"]
_,end=json.JSONDecoder().raw_decode(old[len("local source="):])
wave="local source="+json.dumps(source)+old[len("local source=")+end:]
wave_result=invoke(wave)
def packet(mode):
 b=bytes([1,13,1,13,1])+struct.pack("<III",57579,0,0)
 b+=bytes([1 if mode=="hit" else 0])
 if mode=="hit":b+=struct.pack("<Q",13)
 b+=bytes([0])+struct.pack("<I",64 if mode=="destination" else 2 if mode=="unit" else 0)
 if mode=="unit":b+=bytes([1,13])
 if mode=="destination":b+=bytes([0])+struct.pack("<fff",3246,500,58.6)
 return b.hex()
fixtures=[{"side":mode,"hex":packet(mode),"expected":492} for mode in ("destination","hit","unit")]
body=wave[wave.index("for _,test in ipairs(fixtures) do"):]
body=body.replace("e.events={seq=function() return 0 end}","e.events={seq=function() return 0 end,query=function() return {} end}")
body=body.replace("opcode=221,hex=test.hex","opcode=306,hex=test.hex")
body=body.replace("e.units={observe=function() return",'e.world={ground_z=function(x,y,z) return z end};e.units={observe=function(id) if id=="13" then return {position={x=3246,y=500,z=58.6}} end;return')
body=body.replace('assert(e.sanctum_state.packet_wave_side==test.side,"wrong native side decode")','assert(e.sanctum_state.fissure_warnings==1,"fissure warning was not decoded")')
body=body.replace('"wrong native packet gap selection"','"fissure escape did not leave the observed target pose"')
body=body.replace('full controller with native-format MonsterMove fixture','full controller with native-format SpellGo destination/hit/unit fixtures')
code="local source="+json.dumps(source)+";local fixtures="+manage.prep.lua_value(fixtures)+";local results={}\n"+body
code=seal(code)
manage.lab.write_json(manage.HERE/"fissure-fixture-payload.json",{"code":code})
result=invoke(code)
manage.lab.write_json(manage.HERE/("hazard-fixture-offline-result.json" if args.offline else "hazard-fixture-result.json"),{"source_sha256":hashlib.sha256(source.encode()).hexdigest(),"engine":"offline Lua5.1" if args.offline else "native SDK Lua with fake actors","waves":wave_result,"fissures":result})
print(json.dumps({"waves":wave_result,"fissures":result}))
