"""Optional normal level-80 raid flasks/food; no item grants or encounter writes."""
from raid_tactics import prepare_phase,prepare_pets,build_preflight,broken_equipment
import windows_lab as lab

FLASKS={
 'tank':{'entry':46379,'aura_id':53758,'name':'Flask of Stoneblood'},
 'healer':{'entry':46378,'aura_id':54212,'name':'Flask of Pure Mojo'},
 'physical':{'entry':46377,'aura_id':53760,'name':'Flask of Endless Rage'},
 'caster':{'entry':46376,'aura_id':53755,'name':'Flask of the Frost Wyrm'},
}
FOODS={
 'physical':{'entry':42999,'aura_id':57367,'name':'Blackened Dragonfin','observe_seconds':20},
 'caster':{'entry':34767,'aura_id':57327,'name':'Firecracker Salmon','observe_seconds':20},
}
def normal_level80_plan(raid,roster):
 plan={}
 for actor in raid.actors:
  name=actor['Char'];unit=roster[name]
  if unit['level']!=80:raise ValueError('This explicit consumable profile requires level80')
  role=raid.roles[name]
  key='tank' if role=='Tank' else 'healer' if role=='Healer' else 'physical' if unit['class'] in ('rogue','hunter','warrior') else 'caster'
  food='physical' if key in ('tank','physical') else 'caster'
  plan[name]={'items':[dict(FLASKS[key]),dict(FOODS[food])]}
 return plan

def prepare_consumables(raid,directory,roster):
 plan=normal_level80_plan(raid,roster)
 lab.write_json(directory/'consumable-plan.json',plan)
 prepare_phase(raid,plan,directory,'consumable-actions',game_seconds=120,driver='raid_consumables.lua')
 # Food stamina can change companion max health after the earlier pet phase.
 prepare_pets(raid,directory,label='post-consumable-pet-actions')
 # Restore player health/mana after food stats and ordinary pet healing.
 prepare_phase(raid,{a['Char']:{'phase':'rest'} for a in raid.actors},directory,'post-consumable-rest')
 result=build_preflight(raid);lab.write_json(directory/'consumable-prepared.json',result)
 if any(broken_equipment(result).values()) or any(not u['alive'] or u['combat'] or u['health']['current']!=u['health']['max'] or u['power']['type']=='mana' and u['power']['current']<u['power']['max']*.98 for u in result.values()):
  raise RuntimeError('Consumable preparation did not finish healthy/rested with usable gear')
 return result
