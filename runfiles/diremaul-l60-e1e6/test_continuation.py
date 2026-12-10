"""Offline regressions for stale corpses and a repeated native Pusillin event."""
import copy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import manage as m
from focus import choose_focus,anchored_melee_focus,prison_combat_scope
from key_recovery import reset_reply
from recovery import known_instance_entry


class ContinuationTests(unittest.TestCase):
    def tank(self):
        return {'now_ms':100000,'position':{'x':0,'y':0,'z':0},'in_combat':False,'nearby':[],
                'objects':{'objects':[],'items':[],'keys':{}},'driver':{}}

    def route(self,layout,record,tank):
        with patch.object(m.lab,'read_json',return_value=layout):
            return m.route(None,record,tank)

    def record(self):
        return {'checkpoints':{'14354':{},'13280':{}},'native_state_checked_ms':100000}

    def test_repeated_pusillin_remains_pending_after_gossip_ack_and_old_kill(self):
        layout=json.loads((m.HERE/'layout-key-recovery.json').read_text(encoding='utf-8'))
        record=self.record();record['route_passed']=[p['name'] for p in layout['phases'][:4]]
        tank=self.tank();tank['position']=dict(layout['phases'][-1]['point'])
        tank['driver']['interaction']={'key':layout['phases'][-1]['interaction']['key'],'result':{'ok':True}}
        goal,point,interaction=self.route(layout,record,tank)
        self.assertEqual(goal,layout['phases'][-1]['name'])
        self.assertEqual(interaction['kind'],'gossip_or_loot')
        tank['objects']['keys']['crescent_key']=1
        self.assertEqual(self.route(layout,record,tank)[0],'wing_complete')

    def test_key_never_skips_from_a_successful_loot_ack_alone(self):
        phase={'name':'mandatory key','point':{'x':0,'y':0,'z':0},'owned_key':'inner_key',
               'started_by':'loot_key','interaction':{'kind':'loot','entry':14326,'key':'loot_key'}}
        tank=self.tank();tank['driver']['interaction']={'key':'loot_key','result':{'ok':True}}
        goal,_,_=self.route({'phases':[phase],'required_bosses':[]},self.record(),tank)
        self.assertEqual(goal,'mandatory key')

    def test_absent_optional_corpse_requires_nearby_observation_and_grace(self):
        phase={'name':'optional Hydrospawn loot','point':{'x':0,'y':0,'z':0},'optional_loot':True,
               'interaction':{'kind':'loot','entry':13280,'key':'loot_hydro'}}
        layout={'phases':[phase],'required_bosses':[]};record=self.record();tank=self.tank()
        tank['position']['x']=50
        self.assertEqual(self.route(layout,record,tank)[0],phase['name'])
        self.assertNotIn('optional_loot_missing_since',record)
        tank['position']['x']=0
        self.assertEqual(self.route(layout,record,tank)[0],phase['name'])
        tank['now_ms']+=10001;record['native_state_checked_ms']=tank['now_ms']
        self.assertEqual(self.route(layout,record,tank)[0],'wing_complete')
        self.assertEqual(len(record['unavailable_optional_loot']),1)

    def test_current_living_guid_overrides_prior_instance_kill(self):
        living={'guid':'reused','alive':True,'health':500,'max_health':500,'attackable':True,'distance':3}
        self.assertEqual(choose_focus('reused',{'reused':living},{'reused':living},{'reused'},{'reused'}),'reused')
        dead=dict(living,alive=False,health=0)
        self.assertIsNone(choose_focus('reused',{'reused':dead},{},{'reused'},{'reused'}))

    def test_pylon_walks_to_remaining_guard_until_native_bit_is_observed(self):
        phase={'name':'pylon','point':{'x':0,'y':0,'z':0},'pylon_bit':2}
        layout={'phases':[phase],'required_bosses':[]};record=self.record();tank=self.tank()
        guard={'guid':'guard','entry':11483,'alive':True,'attackable':True,'reachable':True,'path_distance':15,'x':15,'y':0,'z':0}
        tank['nearby']=[guard]
        goal,point,_=self.route(layout,record,tank)
        self.assertEqual(goal,'pylon');self.assertEqual(point['x'],15)
        self.assertNotIn('pylon',record.get('route_passed',[]))
        record['native_instance_state']={'states':[0,0,2]}
        self.assertEqual(self.route(layout,record,tank)[0],'wing_complete')
        self.assertIn('pylon',record['route_passed'])

    def test_reset_needs_exact_server_map_and_retains_refusal(self):
        self.assertTrue(reset_reply({'opcode':0x31e,'hex':'ad010000'}))
        self.assertFalse(reset_reply({'opcode':0x31e,'hex':'24000000'}))
        self.assertFalse(reset_reply({'opcode':0x31e,'hex':''}))
        self.assertFalse(reset_reply({'opcode':0x7a,'hex':'ad010000'}))
        with self.assertRaisesRegex(RuntimeError,'refused'):
            reset_reply({'opcode':0x31f,'hex':'ad010000'})

    def test_melee_does_not_follow_a_caster_into_another_pack(self):
        anchor={'x':60,'y':720,'z':-24.6}
        near={'guid':'near','alive':True,'attackable':True,'health':1000,'x':68,'y':726,'z':-24.6}
        far={'guid':'caster','alive':True,'attackable':True,'health':200,'casting':{'name':'Arcane Bolt'},'x':30,'y':730,'z':-24.6}
        units={'near':near,'caster':far}
        self.assertEqual(anchored_melee_focus('caster',units,units,anchor),'near')
        self.assertIsNone(anchored_melee_focus('caster',{'caster':far},{'caster':far},anchor))

    def test_melee_area_never_acquires_an_undeclared_enemy(self):
        anchor={'x':0,'y':0,'z':0}
        free={'guid':'unpulled','alive':True,'attackable':True,'health':1,'x':1,'y':0,'z':0}
        active={'guid':'engaged','alive':True,'attackable':True,'health':2000,'x':10,'y':0,'z':0}
        self.assertEqual(anchored_melee_focus(None,{'unpulled':free,'engaged':active},{'engaged':active},anchor),'engaged')
        self.assertIsNone(anchored_melee_focus(None,{'unpulled':free},{},anchor))

    def test_initial_declared_pull_is_allowed_before_threat_arrives(self):
        target={'guid':'pull','alive':True,'attackable':True,'x':9,'y':0,'z':0}
        self.assertEqual(anchored_melee_focus('pull',{'pull':target},{},{'x':0,'y':0,'z':0}),'pull')
        self.assertIsNone(anchored_melee_focus('pull',{'pull':dict(target,z=20)},{},{'x':0,'y':0,'z':0}))

    def test_pull_area_persists_until_encounter_ends_even_if_pylon_turns_off(self):
        record={};start={'x':60,'y':720,'z':-24.6}
        mode,anchor=prison_combat_scope(record,True,False,start)
        self.assertTrue(mode);self.assertEqual(anchor,start)
        mode,anchor=prison_combat_scope(record,False,False,{'x':80,'y':740,'z':-24.6})
        self.assertTrue(mode);self.assertEqual(anchor,start)
        self.assertEqual(prison_combat_scope(record,False,True,start),(False,None))

    def portal_record(self):
        names=['tank','healer'];owner='owned'
        stage={'map':1,'x':-3828,'y':1250,'z':160}
        receipt={'arrival_observed':True,'trigger':{'map':1,'x':-3837,'y':1250,'z':160},'destination':{'map':429,'x':-63,'y':160,'z':-3.5},'before':{n:{'owner':owner,'p':dict(stage)} for n in names},'after':{n:{'owner':owner,'alive':True} for n in names}}
        return names,{'owner':owner,'native_wing_portals':[receipt]}

    def test_corpse_route_uses_only_a_confirmed_owned_entry(self):
        names,record=self.portal_record()
        record['native_wing_portals'].append({'arrival_observed':True,'trigger':{'map':429},'destination':{'map':1}})
        self.assertEqual(known_instance_entry(record,names)['destination']['map'],429)

    def test_corpse_route_rejects_foreign_actor_receipts(self):
        names,record=self.portal_record();record['native_wing_portals'][0]['after']['healer']['owner']='foreign'
        with self.assertRaisesRegex(RuntimeError,'owner-verified'):known_instance_entry(record,names)

    def test_corpse_route_requires_actual_arrival_and_finite_floor(self):
        names,record=self.portal_record();record['native_wing_portals'][0]['arrival_observed']=False
        with self.assertRaises(RuntimeError):known_instance_entry(record,names)
        names,record=self.portal_record();record['native_wing_portals'][0]['before']['tank']['p']['z']=float('nan')
        with self.assertRaises(RuntimeError):known_instance_entry(record,names)


if __name__=='__main__':
    unittest.main(verbosity=2)
