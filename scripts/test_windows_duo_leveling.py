import unittest
import tempfile
import json
import re
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch, call

from duo_leveling import WAR, MAGE, Duo, StopRequested, RecoveryInterrupted, LevelGoalReached, RoadValidationFailed, active_attackers, camp_approach, choose_camp_blocker, choose_redridge_blocker, choose_target, eligible_target, field_patrol_clear, gather_blockers, quest_progressed, main, route_stops, supply_offer_matches, westfall_route_side, reviewed_target, redridge_patrol_clear, REDRIDGE_PATROLS
from duo_leveling import westfall_spawn_clear, WESTFALL_PATROLS, WESTFALL_EXTENSION_CAMPS, HIGHER_FIELD_CAMPS


def mob(guid="one", **extra):
    value = dict(guid=guid, alive=True, attackable=True, level=3, entry=6,
                 reaction="neutral", distance=10, path_distance=10, type="humanoid",reachable=True,in_sight=True)
    value.update(extra)
    return value


def party(war, mage=None, level=3):
    return {WAR: {"level": level, "nearby": war}, MAGE: {"level": level, "nearby": war if mage is None else mage}}


class TargetSelectionTests(unittest.TestCase):
    def test_westfall_hostile_spawn_center_and_crossing_segments_are_excluded(self):
        h=WESTFALL_PATROLS['spawn_envelopes'][0];x,y,r=h['x'],h['y'],h['radius']
        self.assertFalse(westfall_spawn_clear([(x,y,0)]))
        self.assertFalse(westfall_spawn_clear([(x-r-1,y,0),(x+r+1,y,0)]))
        self.assertTrue(westfall_spawn_clear([(0,0,0),(1,1,0)]))

    def test_westfall_exposure_refusal_cannot_walk_a_clear_prefix(self):
        h=WESTFALL_PATROLS['spawn_envelopes'][0]
        runner=object.__new__(Duo);runner.both=Mock();runner.defend=Mock()
        with self.assertRaisesRegex(RuntimeError,'Westfall hostile spawn'):
            runner.follow_route([{'x':h['x']-h['radius']-1,'y':h['y'],'z':0,'map':0},
                                 {'x':h['x'],'y':h['y'],'z':0,'map':0}])
        runner.both.assert_not_called();runner.defend.assert_not_called()

    def test_all_eleven_reviewed_westfall_spawn_centers_clear_the_guards(self):
        self.assertEqual(len(WESTFALL_PATROLS['target_regions']),11)
        self.assertTrue(all(westfall_spawn_clear([(v['x'],v['y'],v['z'])])for v in WESTFALL_PATROLS['target_regions']))

    def test_westfall_extension_uses_only_reviewed_higher_beasts(self):
        runner=object.__new__(Duo);runner.goal=20;runner.grind=Mock()
        runner.westfall_extended_fields()
        runner.grind.assert_called_once_with(20,(154,547),HIGHER_FIELD_CAMPS+WESTFALL_EXTENSION_CAMPS)
        self.assertEqual(runner.camp_max_pack,1)
        self.assertEqual((runner.rest_health_trigger,runner.rest_mana_trigger),(.95,.75))
        self.assertEqual(runner.camp_target_regions,WESTFALL_PATROLS['target_regions'])

    def test_unreviewed_higher_beast_cannot_be_pulled_from_extended_fields(self):
        v=WESTFALL_PATROLS['target_regions'][0]
        target=mob('boar',entry=v['entry'],level=17,x=v['x']+50,y=v['y'],z=v['z'])
        self.assertIsNone(choose_target(party([target],level=19),(154,547),regions=WESTFALL_PATROLS['target_regions'],max_pack=1))
        target.update(x=v['x'],y=v['y'],z=v['z'])
        self.assertEqual(choose_target(party([target],level=19),(154,547),regions=WESTFALL_PATROLS['target_regions'],max_pack=1)['guid'],'boar')

    def test_extended_camp_uses_verified_native_floor_prefix(self):
        camp=WESTFALL_EXTENSION_CAMPS[0]
        points=[{'x':camp[0]-n,'y':camp[1],'z':camp[2],'map':0}for n in (60,40,20,0)]
        runner=object.__new__(Duo);runner.camp_standoff=28;runner.hub='sentinel_hill'
        runner.observe=Mock(return_value=points[0]);runner.defend=Mock();runner.record=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'waypoints':points}}})
        runner.follow_route=Mock();runner.road_move=Mock()
        runner.move_to_camp(camp)
        runner.follow_route.assert_called_once_with(points[:2],stop_before_hostiles=32)
        runner.road_move.assert_not_called()

    def test_eastern_extension_approach_verifies_northern_link_and_final_camp_together(self):
        camp=WESTFALL_EXTENSION_CAMPS[0]
        runner=object.__new__(Duo);runner.camp_standoff=28;runner.hub='sentinel_hill'
        runner.observe=Mock(return_value={'map':0,'x':-10660,'y':995,'z':33})
        runner.defend=Mock();runner.record=Mock();runner.follow_route=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'waypoints':[{'x':camp[0],'y':camp[1],'z':camp[2]}]}}})
        runner.move_to_camp(camp)
        query=runner.step.call_args.args[1][WAR]
        self.assertIn('world.route',query);self.assertIn('1030',query);self.assertIn(str(camp[0]),query)

    def test_unverified_eastern_extension_link_cannot_walk_a_partial_prefix(self):
        runner=object.__new__(Duo);runner.camp_standoff=28;runner.hub='sentinel_hill'
        runner.observe=Mock(return_value={'map':0,'x':-10660,'y':995,'z':33})
        runner.defend=Mock();runner.record=Mock();runner.follow_route=Mock()
        runner.step=Mock(return_value={WAR:{'ok':False,'error':{'code':'route_unreachable'},'data':{'waypoints':[{'x':-10700,'y':1000,'z':35}]}}})
        with self.assertRaises(RuntimeError):runner.move_to_camp(WESTFALL_EXTENSION_CAMPS[0])
        runner.follow_route.assert_not_called()

    def test_saved18_pair_uses_reviewed_westfall_continuation(self):
        runner=object.__new__(Duo);runner.goal=20
        runner.training=Mock();runner.snapshots=Mock(return_value=party([],level=18))
        runner.westfall_extended_fields=Mock();runner.redridge_fields=Mock();runner.quest_at=Mock()
        runner.westfall()
        runner.westfall_extended_fields.assert_called_once()
        runner.redridge_fields.assert_not_called();runner.quest_at.assert_not_called()

    def test_exact_isolated_whelp_blocker_can_be_selected_outside_the_farming_pockets(self):
        whelp=mob('blocker',entry=441,level=18,reaction='hostile',x=-9695.26,y=-2620.16,z=63.9601)
        states=party([whelp],level=18)
        self.assertEqual(choose_redridge_blocker(states,{'blocker'})['guid'],'blocker')
        self.assertIsNone(choose_redridge_blocker(states,set()))

    def test_observed_whelp_blocker_still_rejects_a_pack_or_rare_exclusion(self):
        whelp=mob('blocker',entry=441,level=18,reaction='hostile',x=-9695.26,y=-2620.16,z=63.9601)
        neighbour=dict(whelp,guid='neighbour',x=-9690)
        self.assertIsNone(choose_redridge_blocker(party([whelp,neighbour],level=18),{'blocker'}))
        whelp.update(x=-9619.51,y=-2639.92,z=58.2455)
        self.assertIsNone(choose_redridge_blocker(party([whelp],level=18),{'blocker'}))

    def test_one_unverified_actor_approach_cannot_admit_an_observed_blocker(self):
        whelp=mob('blocker',entry=441,level=18,reaction='hostile',x=-9695.26,y=-2620.16,z=63.9601)
        runner=object.__new__(Duo);runner.camp_blockers={'blocker'};runner.skipped={};runner.record=Mock()
        runner.both=Mock(return_value={WAR:{'ok':False,'error':{'code':'route_unreachable'}},MAGE:{'ok':True}})
        self.assertIsNone(runner.guarded_redridge_blocker(party([whelp],level=18)))
        self.assertIn('blocker',runner.skipped)

    def test_single_pull_mode_rejects_a_normal_two_creature_pack(self):
        target=mob('bird',entry=428,level=18,reaction='hostile',x=100,y=200,z=10)
        neighbour=mob('whelp',entry=441,level=17,reaction='hostile',x=112,y=200,z=10)
        states=party([target,neighbour],level=18)
        self.assertEqual(choose_target(states,(428,))['guid'],'bird')
        self.assertIsNone(choose_target(states,(428,),max_pack=1))

    def test_single_pull_mode_still_defends_against_an_existing_pack(self):
        attacker=mob('bird',entry=428,level=18,in_combat=True,x=100,y=200,z=10)
        neighbour=mob('whelp',entry=441,level=17,x=112,y=200,z=10)
        states=party([attacker,neighbour],level=18)
        states[WAR].update(combat=True,engaged=[attacker])
        self.assertEqual(choose_target(states,max_pack=1)['guid'],'bird')

    def test_uncleared_party_combat_cannot_start_an_unrelated_pull(self):
        states=party([mob('new',level=18)],level=18)
        states[WAR]['combat']=True
        self.assertIsNone(choose_target(states))
    def test_reviewed_regions_reject_unreviewed_spawn_pockets(self):
        region={'entry':428,'x':100,'y':200,'z':10,'radius':13}
        inside=mob('reviewed',entry=428,level=18,x=100,y=201,z=10)
        outside=mob('outside',entry=428,level=19,x=140,y=200,z=10)
        self.assertEqual(choose_target(party([inside,outside],level=18),regions=[region])['guid'],'reviewed')
        self.assertIsNone(choose_target(party([outside],level=18),regions=[region]))

    def test_reviewed_regions_reject_unknown_position_wrong_floor_and_species(self):
        r={'entry':428,'x':100,'y':200,'z':10,'radius':13}
        for changes in ({'entry':441},{'z':25},{'x':None},{'x':float('nan')},{'x':True}):
            with self.subTest(changes=changes):
                self.assertFalse(reviewed_target(dict(entry=428,x=100,y=200,z=10,**{})|changes,[r]))
        self.assertTrue(reviewed_target({'entry':428,'x':113,'y':200,'z':10},[r]))

    def test_reviewed_whelp_blocker_can_be_cleared_without_admitting_other_pockets(self):
        region={'entry':441,'x':100,'y':200,'z':10,'radius':13}
        whelp=mob('blocker',entry=441,level=18,x=100,y=201,z=10)
        self.assertEqual(choose_camp_blocker(party([whelp],level=18),{'blocker'},regions=[region])['guid'],'blocker')
        whelp['x']=150
        self.assertIsNone(choose_camp_blocker(party([whelp],level=18),{'blocker'},regions=[region]))

    def test_known_patrol_crossing_is_rejected_even_when_endpoints_are_clear(self):
        x,y=REDRIDGE_PATROLS['paths'][0]['points'][0]
        self.assertFalse(redridge_patrol_clear([(x-100,y,0),(x+100,y,0)]))
        self.assertTrue(redridge_patrol_clear([(-9800,-2500,50),(-9800,-2900,50)]))

    def test_native_patrol_crossing_never_starts_walking(self):
        runner=object.__new__(Duo);runner.both=Mock();runner.defend=Mock()
        x,y=REDRIDGE_PATROLS['paths'][0]['points'][0]
        points=[{'x':x-100,'y':y,'z':50,'map':0},{'x':x+100,'y':y,'z':50,'map':0}]
        with self.assertRaisesRegex(RuntimeError,'Redridge threat'):
            runner.follow_route(points)
        runner.both.assert_not_called();runner.defend.assert_not_called()

    def test_redridge_detour_rechecks_reverse_floors_before_walking(self):
        runner=object.__new__(Duo);runner.defend=Mock();runner.follow_route=Mock()
        verified=[{'x':-9620,'y':-1930,'z':61.860954}]
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'verified','waypoints':verified}}})
        runner.redridge_journey(to_lakeshire=False)
        body=runner.step.call_args.args[1][WAR]
        self.assertLess(body.index('-9400,-2110,62.873558'),body.index('-9620,-1930,61.860954'))
        self.assertIn('-9469,-1355,47',body)
        runner.follow_route.assert_called_once_with(verified)

    def test_redridge_detour_rejected_prefix_never_starts_walking(self):
        runner=object.__new__(Duo);runner.defend=Mock();runner.follow_route=Mock()
        runner.step=Mock(return_value={WAR:{'ok':False,'error':{'code':'route_limit'},'data':{'waypoints':[{'x':1,'y':2,'z':3}]}}})
        with self.assertRaisesRegex(RuntimeError,'Action was not confirmed'):
            runner.redridge_journey(to_lakeshire=True)
        runner.follow_route.assert_not_called()

    def test_checkpoint_trainer_uses_indoor_floors_and_restores_roads_on_error(self):
        runner=object.__new__(Duo);runner.goal=20;runner.hub='goldshire';runner.prefer_roads=True
        runner.snapshots=Mock(return_value={c:{'level':20} for c in (WAR,MAGE)})
        runner.defend=Mock();runner.rest=Mock();runner.train_earned_talents=Mock();runner.move=Mock()
        def interrupted_training():
            self.assertFalse(runner.prefer_roads)
            raise RuntimeError('trainer unavailable')
        runner.training=Mock(side_effect=interrupted_training)
        with self.assertRaisesRegex(RuntimeError,'trainer unavailable'):
            runner.finish_checkpoint()
        self.assertTrue(runner.prefer_roads)

    def test_redridge_field_return_uses_the_reviewed_corridor(self):
        runner=object.__new__(Duo);runner.hub='lakeshire'
        runner.lua=Mock(return_value={'map':0,'x':-9680,'y':-2800,'z':52})
        runner.redridge_field_journey=Mock();runner.step=Mock();runner.road_move=Mock()
        runner.move(-9234.49,-2158.75,64.4407)
        runner.redridge_field_journey.assert_called_once_with(to_field=False)
        runner.step.assert_not_called();runner.road_move.assert_not_called()

    def test_redridge_continuation_resumes_in_field_without_forcing_a_town_trip(self):
        runner=object.__new__(Duo);runner.goal=20
        runner.snapshots=Mock(return_value={c:{'position':{'map':0,'x':-9680,'y':-2800}} for c in (WAR,MAGE)})
        runner.move=Mock();runner.redridge_journey=Mock();runner.maintenance=Mock();runner.grind=Mock()
        runner.redridge_fields()
        runner.move.assert_not_called();runner.redridge_journey.assert_not_called()
        self.assertFalse(runner.maintenance.call_args.kwargs['force'])
        self.assertEqual(runner.grind.call_args.args[:2],(20,(428,441)))

    def test_redridge_field_detour_rejects_unverified_results_before_walking(self):
        runner=object.__new__(Duo);runner.defend=Mock();runner.follow_route=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'partial','waypoints':[{'x':1,'y':2,'z':3}]}}})
        with self.assertRaisesRegex(RuntimeError,'not fully verified'):
            runner.redridge_field_journey(to_field=True)
        runner.follow_route.assert_not_called()

    def test_western_camp_detour_cannot_accept_a_partial_connected_path(self):
        runner=object.__new__(Duo);runner.record=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'partial','waypoints':[{'x':1,'y':2,'z':3}]}}})
        with self.assertRaisesRegex(RuntimeError,'not fully verified'):
            runner.redridge_camp_detour((-9686,-2770,53))

    def test_western_camp_detour_still_rejects_a_connected_patrol_crossing(self):
        runner=object.__new__(Duo);runner.observe=Mock(side_effect=[{'map':0,'x':-9700,'y':-2590,'z':60},68,65])
        runner.record=Mock();x,y=REDRIDGE_PATROLS['paths'][0]['points'][0]
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'verified','waypoints':[
            {'x':x-100,'y':y,'z':60},{'x':x+100,'y':y,'z':60}]}}})
        with self.assertRaisesRegex(RuntimeError,'still enters.*Redridge threat'):
            runner.redridge_camp_detour((-9686,-2770,53))

    def maintenance_runner(self):
        runner=object.__new__(Duo);runner.hub='sentinel_hill'
        runner.move=Mock();runner.reserve_space=Mock(return_value=True);runner.equip_upgrades=Mock();runner.record=Mock()
        runner.both=Mock(return_value={c:{'ok':True} for c in (WAR,MAGE)})
        runner.observe=Mock(return_value=8)
        return runner

    def maintenance_states(self,free=3,repair=False):
        return {c:{'free_slots':free,'repair_needed':repair,'position':{'x':-9800,'y':1100}} for c in (WAR,MAGE)}

    def test_far_sentinel_route_can_free_gray_space_without_another_vendor_trip(self):
        runner=self.maintenance_runner()
        self.assertFalse(runner.maintenance(self.maintenance_states()))
        runner.reserve_space.assert_called_once_with(4,required=False)
        runner.move.assert_not_called()

    def test_protected_full_bags_still_require_the_vendor(self):
        runner=self.maintenance_runner();runner.reserve_space.return_value=False
        self.assertTrue(runner.maintenance(self.maintenance_states()))
        runner.move.assert_called_once_with(-10658.5,996.851,32.9575)

    def test_worn_gear_requires_repair_even_with_plenty_of_bag_space(self):
        runner=self.maintenance_runner()
        self.assertTrue(runner.maintenance(self.maintenance_states(free=20,repair=True)))
        runner.reserve_space.assert_not_called();runner.move.assert_called_once()

    def test_vendor_without_bag_space_progress_cannot_repeat_town_trips(self):
        runner=self.maintenance_runner();runner.reserve_space.return_value=False
        runner.observe=Mock(return_value=3)
        with self.assertRaisesRegex(RuntimeError,'did not restore four free bag slots'):
            runner.maintenance(self.maintenance_states())
        runner.move.assert_called_once()
        self.assertEqual(runner.record.call_args.args[0],'maintenance_bag_space')

    def test_forced_maintenance_does_not_discard_gray_loot(self):
        runner=self.maintenance_runner()
        self.assertTrue(runner.maintenance(self.maintenance_states(free=20),force=True))
        runner.reserve_space.assert_not_called();runner.move.assert_called_once()

    def test_gray_creature_can_only_be_cleared_as_an_exact_route_blocker(self):
        gray=mob('gray',level=9)
        states=party([gray],level=13)
        self.assertIsNone(choose_target(states))
        self.assertEqual(choose_camp_blocker(states,{'gray'})['guid'],'gray')
        self.assertIsNone(choose_camp_blocker(states,{'other'}))

    def test_overlevel_normal_assistant_blocks_a_new_pull_until_both_are_ready(self):
        target=mob('target',entry=6,level=12,reaction='hostile',x=0,y=0,z=40)
        assistant=mob('assistant',entry=69,level=14,reaction='hostile',x=17,y=0,z=40)
        self.assertIsNone(choose_target(party([target,assistant],level=12),entries=(6,)))
        self.assertEqual(choose_target(party([target,assistant],level=13),entries=(6,))['guid'],'target')

    def test_goal_in_a_hunt_leaves_objective_incomplete_and_starts_no_new_approach(self):
        runner=object.__new__(Duo);runner.goal=14
        runner.snapshots=Mock(return_value=party([],level=14));runner.move_to_camp=Mock();runner.needed=Mock()
        with self.assertRaises(LevelGoalReached):runner.hunt(22,(454,),(1,2,3))
        runner.move_to_camp.assert_not_called();runner.needed.assert_not_called()

    def test_observed_level_goal_still_runs_the_healthy_checkpoint(self):
        runner=object.__new__(Duo);runner.run_route=Mock(side_effect=LevelGoalReached('levels'))
        runner.finish_checkpoint=Mock();runner.run()
        runner.finish_checkpoint.assert_called_once()

    def test_hunt_reobserves_health_after_defense_before_recovery(self):
        import time
        runner=object.__new__(Duo)
        before=party([mob(entry=6,level=12)],level=12)
        after=party([mob(entry=6,level=12)],level=12)
        for s in before.values():s.update(quests=[],health={'current':100,'max':100})
        for s in after.values():s.update(quests=[],health={'current':10,'max':100})
        defended=[False]
        runner.defend=Mock(side_effect=lambda:defended.__setitem__(0,True))
        runner.snapshots=Mock(side_effect=lambda:after if defended[0] else before)
        runner.needed=Mock(side_effect=[True,True,False]);runner.rest=Mock();runner.move_to_camp=Mock()
        runner.new_training=Mock(return_value=False);runner.maintenance=Mock(return_value=False);runner.fight=Mock()
        runner.skipped={};runner.last_progress=time.monotonic();runner.deadline=time.monotonic()+30;runner.speed=1
        runner.hunt(22,(6,),(1,2,3))
        runner.rest.assert_called_once_with(after)

    def test_grind_reobserves_health_after_defense_before_recovery(self):
        import time
        runner=object.__new__(Duo)
        before=party([mob(entry=6,level=12)],level=13)
        after=party([mob(entry=6,level=12)],level=13)
        finished=party([],level=14)
        for s in before.values():s['health']={'current':100,'max':100}
        for s in after.values():s['health']={'current':10,'max':100}
        phase=[0]
        runner.snapshots=Mock(side_effect=lambda:(before,after,finished)[phase[0]])
        runner.defend=Mock(side_effect=lambda:phase.__setitem__(0,1));runner.rest=Mock()
        runner.move_to_camp=Mock();runner.new_training=Mock(return_value=False);runner.maintenance=Mock(return_value=False)
        runner.fight=Mock(side_effect=lambda u:phase.__setitem__(0,2));runner.skipped={}
        runner.last_progress=time.monotonic();runner.deadline=time.monotonic()+30;runner.speed=1
        runner.grind(14,(6,),[(1,2,3)])
        runner.rest.assert_called_once_with(after)

    def test_grind_clears_only_its_route_blocker_then_retries_the_same_camp(self):
        import time
        runner=object.__new__(Duo)
        guard=mob('guard',level=10,entry=36)
        target=mob('watcher',level=14,entry=114)
        phases=[party([guard],level=14),party([target],level=14),party([],level=16)]
        phase=[0];runner.snapshots=Mock(side_effect=lambda:phases[phase[0]])
        runner.defend=Mock();runner.rest=Mock();runner.new_training=Mock(return_value=False)
        runner.maintenance=Mock(return_value=False);runner.move_to_camp=Mock();runner.record=Mock()
        runner.fight=Mock(side_effect=lambda u:phase.__setitem__(0,phase[0]+1))
        runner.camp_blockers={'guard'};runner.skipped={};runner.speed=1
        runner.deadline=time.monotonic()+30;runner.last_progress=time.monotonic()
        runner.grind(16,(114,),[(1,2,3)])
        self.assertEqual([c.args[0]['guid'] for c in runner.fight.call_args_list],['guard','watcher'])
        self.assertEqual(runner.move_to_camp.call_args_list,[call((1,2,3)),call((1,2,3))])

    def test_goal_reached_while_clearing_a_grind_blocker_starts_no_extra_camp_walk(self):
        import time
        runner=object.__new__(Duo);guard=mob('guard',level=12,entry=36)
        current=[party([guard],level=14)]
        runner.snapshots=Mock(side_effect=lambda:current[0]);runner.defend=Mock();runner.rest=Mock()
        runner.new_training=Mock(return_value=False);runner.maintenance=Mock(return_value=False)
        runner.move_to_camp=Mock();runner.record=Mock()
        runner.fight=Mock(side_effect=lambda u:current.__setitem__(0,party([],level=16)))
        runner.camp_blockers={'guard'};runner.skipped={};runner.speed=1
        runner.deadline=time.monotonic()+30;runner.last_progress=time.monotonic()
        runner.grind(16,(114,),[(1,2,3)])
        runner.move_to_camp.assert_called_once_with((1,2,3))

    def test_split_party_local_attacker_can_be_defended_without_a_remote_partners_sight(self):
        attacker=mob('attacker',in_combat=True,in_sight=True)
        states=party([attacker],[]);states[WAR]['engaged']=[attacker]
        self.assertEqual(choose_target(states,engaged_only=True)['guid'],'attacker')
        states[WAR]['engaged']=[]
        self.assertIsNone(choose_target(states))

    def test_defensive_action_only_includes_actors_with_native_sight_of_attacker(self):
        runner=object.__new__(Duo);runner.record=Mock();runner.skipped={};runner.errors=0
        def lua(c,code):
            if 'units.get' in code:return c==WAR
            if 'combat.log' in code:return []
            if 'now()' in code:return 100
            return True
        runner.lua=Mock(side_effect=lua)
        runner.observe=Mock(return_value={'alive':True})
        runner.step=Mock(return_value={WAR:{'alive':True,'target_dead':False}})
        runner.fight(mob(name='local attacker'),defensive=True)
        self.assertEqual(set(runner.step.call_args.args[1]),{WAR})
    def test_wider_context_counts_assistants_without_extending_pull_range(self):
        target=mob('target',level=12,reaction='hostile',distance=32,x=32,y=0,z=40)
        far=[mob(str(i),level=12,reaction='hostile',distance=x,x=x,y=0,z=40) for i,x in enumerate((43,47))]
        self.assertIsNone(choose_target(party([target]+far,level=12)))
        self.assertFalse(eligible_target(mob(distance=41),3))

    def test_engagement_keeps_fresh_death_separate_from_earlier_alive_result(self):
        runner=object.__new__(Duo);runner.record=Mock();runner.kills=0
        def lua(c,code):
            if 'combat.log' in code:return []
            if 'now()' in code:return 100
            return True
        runner.lua=Mock(side_effect=lua)
        results={c:{'alive':True,'target_dead':True} for c in (WAR,MAGE)}
        runner.step=Mock(side_effect=[results,{}])
        completion={WAR:{'alive':False,'health':{'current':0,'max':269}},MAGE:{'alive':True}}
        runner.observe=Mock(side_effect=lambda c,code:completion[c])
        self.assertTrue(runner.fight(mob(name='Smuggler')))
        event=runner.record.call_args_list[0]
        self.assertTrue(event.kwargs['results'][WAR]['alive'])
        self.assertFalse(event.kwargs['completion_observation'][WAR]['alive'])
        self.assertEqual(set(runner.step.call_args_list[1].args[1]),{MAGE})

    def test_open_field_goal_completion_does_not_start_dense_defias_quests(self):
        runner=object.__new__(Duo);runner.goal=14
        states={c:{'level':14,'position':{'x':0,'y':0}} for c in (WAR,MAGE)}
        runner.snapshots=Mock(return_value=states);runner.training=Mock();runner.quest_at=Mock()
        runner.delivery=Mock();runner.hunt=Mock();runner.gather=Mock();runner.grind=Mock()
        runner.westfall()
        quests=[c.args[0] for c in runner.hunt.call_args_list]
        self.assertIn(22,quests)
        self.assertNotIn(153,quests)
        self.assertNotIn(13,quests)
        runner.gather.assert_not_called()
        runner.grind.assert_not_called()

    def test_level14_resume_uses_field_continuation_without_repeating_old_collection(self):
        runner=object.__new__(Duo);runner.goal=16
        runner.training=Mock();runner.snapshots=Mock(return_value=party([],level=14))
        runner.westfall_fields=Mock();runner.quest_at=Mock();runner.gather=Mock()
        runner.westfall()
        runner.westfall_fields.assert_called_once();runner.quest_at.assert_not_called();runner.gather.assert_not_called()

    def test_saved16_pair_uses_higher_fields_without_repeating_watcher_quest(self):
        runner=object.__new__(Duo);runner.goal=18
        runner.training=Mock();runner.snapshots=Mock(return_value=party([],level=16))
        runner.westfall_high_fields=Mock();runner.westfall_fields=Mock();runner.quest_at=Mock()
        runner.westfall()
        runner.westfall_high_fields.assert_called_once()
        runner.westfall_fields.assert_not_called();runner.quest_at.assert_not_called()

    def test_higher_fields_keep_supported_beasts_and_requested_goal(self):
        runner=object.__new__(Duo);runner.goal=18;runner.grind=Mock()
        runner.westfall_high_fields()
        self.assertEqual(runner.hub,'sentinel_hill')
        self.assertEqual(runner.grind.call_args.args[:2],(18,(154,547,157)))

    def test_higher_fields_prefer_current_level_but_can_use_green_overflow(self):
        high=mob('higher',entry=547,level=17)
        overflow=mob('overflow',entry=157,level=14)
        self.assertEqual(choose_target(party([high,overflow],level=17),(154,547,157))['guid'],'higher')
        self.assertEqual(choose_target(party([overflow],level=17),(154,547,157))['guid'],'overflow')

    def test_field_continuation_requires_actual_watcher_quest_completion(self):
        runner=object.__new__(Duo);runner.goal=16;runner.quest_at=Mock()
        runner.rewarded=Mock(return_value=False);runner.hunt=Mock();runner.snapshots=Mock(return_value={})
        runner.needed=Mock(return_value=True);runner.grind=Mock()
        with self.assertRaisesRegex(RuntimeError,'still incomplete'):runner.westfall_fields()
        self.assertEqual(runner.quest_at.call_args_list,[call('accept',9)])
        runner.grind.assert_not_called()

    def test_rewarded_watcher_quest_goes_directly_to_level_appropriate_fields(self):
        runner=object.__new__(Duo);runner.goal=16;runner.quest_at=Mock()
        runner.rewarded=Mock(return_value=True);runner.hunt=Mock();runner.grind=Mock()
        runner.westfall_fields()
        runner.hunt.assert_not_called()
        self.assertEqual(runner.grind.call_args.args[:2],(16,(114,157)))

    def test_route_blocker_can_be_cleared_without_being_a_quest_target(self):
        blocker=mob('blocker',entry=199,level=10)
        irrelevant=mob('closer',entry=199,level=12,distance=2,path_distance=2)
        states=party([blocker,irrelevant],level=12)
        self.assertEqual(choose_camp_blocker(states,{'blocker'})['guid'],'blocker')
        self.assertIsNone(choose_camp_blocker(states,set()))
        self.assertIsNone(choose_camp_blocker(states,{'blocker'},{'blocker'}))

    def test_route_blocker_requires_shared_visible_reachable_safe_normal_target(self):
        for change in ({'elite':True},{'rank':'rare'},{'in_sight':False},
                       {'reachable':False},{'level':15},{'reaction':'friendly'}):
            with self.subTest(change=change):
                blocker=mob('blocker',level=12);blocker.update(change)
                self.assertIsNone(choose_camp_blocker(party([blocker],level=12),{'blocker'}))
        self.assertIsNone(choose_camp_blocker(party([mob('blocker')],[]),{'blocker'}))

    def test_blocker_filter_does_not_hide_neighbor_pack_density(self):
        pack=[mob(str(i),level=12,reaction='hostile',x=i*4,y=0,z=40) for i in range(3)]
        self.assertIsNone(choose_camp_blocker(party(pack,level=12),{'0'}))

    def test_quest_hunt_clears_blocker_then_retries_same_camp_with_quest_pending(self):
        import time
        runner=object.__new__(Duo)
        blocker=mob('blocker',entry=199,level=10)
        states=party([blocker],level=12)
        for s in states.values():s['quests']=[{'id':153,'objectives':[]}]
        runner.snapshots=Mock(return_value=states);runner.needed=Mock(side_effect=[True,True,False])
        runner.defend=Mock();runner.rest=Mock();runner.new_training=Mock(return_value=False)
        runner.maintenance=Mock(return_value=False);runner.move_to_camp=Mock();runner.fight=Mock();runner.record=Mock()
        runner.skipped={};runner.camp_blockers={'blocker'};runner.speed=1
        runner.deadline=time.monotonic()+30;runner.last_progress=time.monotonic()
        runner.hunt(153,(95,504),(1,2,3),camps=[(1,2,3),(4,5,6)])
        runner.fight.assert_called_once_with(blocker)
        self.assertEqual(runner.move_to_camp.call_args_list,[call((1,2,3)),call((1,2,3))])
        runner.record.assert_called_once_with('camp_blocker_cleared_or_attempted',quest=153,target=blocker)

    def test_new_route_replaces_blocker_identity_and_normal_route_clears_it(self):
        runner=object.__new__(Duo);runner.camp_blockers={'old'}
        runner.defend=Mock();runner.record=Mock();runner.observe=Mock(return_value={'x':0,'y':0,'z':0})
        runner.both=Mock(return_value={WAR:{'ok':True,'data':{'camp_staged':True,'unit':{'guid':'new'}}},
                                       MAGE:{'ok':True}})
        runner.follow_route([{'x':1,'y':0,'z':0}],stop_before_hostiles=32)
        self.assertEqual(runner.camp_blockers,{'new'})
        runner.both.return_value={WAR:{'ok':True},MAGE:{'ok':True}}
        runner.follow_route([{'x':1,'y':0,'z':0}])
        self.assertEqual(runner.camp_blockers,set())

    def test_humanoid_center_is_rejected_but_an_outer_pair_can_be_pulled(self):
        center=mob('center',entry=6,level=12,reaction='hostile',x=0,y=0,z=40)
        edges=[mob(str(i),entry=69,level=12,reaction='hostile',x=x,y=y,z=40)
               for i,(x,y) in enumerate(((18,0),(0,18)))]
        states=party([center]+edges,level=12)
        self.assertIsNone(choose_target(states,entries=(6,)))
        self.assertIsNotNone(choose_target(states,entries=(69,)))

    def test_stew_hunting_stops_for_the_completed_ingredient(self):
        runner=object.__new__(Duo)
        states={c:{'quests':[{'id':38,'complete':False,'objectives':[
            {'kind':'item','entry':732,'done':True},{'kind':'item','entry':730,'done':c==WAR}]}]}
            for c in (WAR,MAGE)}
        self.assertTrue(runner.needed(states,38))
        self.assertFalse(runner.needed(states,38,(732,)))
        self.assertTrue(runner.needed(states,38,(730,)))

    def test_missing_ingredient_observation_for_either_actor_is_not_completion(self):
        runner=object.__new__(Duo)
        states={WAR:{'quests':[{'id':38,'complete':False,'objectives':[
            {'kind':'item','entry':732,'done':True}]}]},
            MAGE:{'quests':[{'id':38,'complete':False,'objectives':[]}]}}
        with self.assertRaisesRegex(RuntimeError,'objective was not observed'):
            runner.needed(states,38,(732,))

    def test_idle_evaded_threat_is_not_chased_as_a_defensive_target(self):
        stale=mob('evaded',in_combat=False,target=None,distance=104,on_threat=['2'])
        states=party([stale])
        for s in states.values():s['engaged']=[stale];s['combat']=False
        self.assertEqual(active_attackers(states[WAR]),[])
        self.assertIsNone(choose_target(states,engaged_only=True))

    def test_current_target_and_unknown_combat_state_remain_conservative(self):
        for attacker in (mob('target',in_combat=False,target='2'),mob('unknown')):
            states=party([attacker]);states[WAR]['engaged']=[attacker]
            self.assertEqual(choose_target(states,engaged_only=True)['guid'],attacker['guid'])

    def test_defense_ignores_an_explicitly_idle_threat_cache(self):
        runner=object.__new__(Duo)
        stale=mob('evaded',in_combat=False,target=None,on_threat=['2'])
        runner.lua=Mock(return_value={'alive':True,'engaged':[stale]})
        runner.snapshots=Mock();runner.fight=Mock()
        runner.defend()
        runner.snapshots.assert_not_called()
        runner.fight.assert_not_called()

    def test_rare_rank_is_not_an_ordinary_new_pull_even_without_the_elite_flag(self):
        rare=mob('gruff',entry=100,level=12,rank='rare')
        states=party([rare],level=11)
        self.assertIsNone(choose_target(states))
        states[WAR]['engaged']=[rare]
        self.assertEqual(choose_target(states,engaged_only=True)['guid'],'gruff')

    def test_a_normal_pull_refuses_a_nearby_rare_assistant(self):
        normal=mob('runt',entry=97,level=9,x=0,y=0,z=38,reaction='hostile')
        rare=mob('gruff',entry=100,level=12,rank='rare',x=17,y=0,z=38,reaction='hostile')
        self.assertIsNone(choose_target(party([normal,rare],level=11),entries=(97,)))

    def test_normal_social_pulls_are_limited_to_two_nearby_hostiles(self):
        pack=[mob(str(i),level=10,x=i*3,y=0,z=38,reaction='hostile') for i in range(3)]
        self.assertIsNone(choose_target(party(pack,level=11)))

    def test_survivor_does_not_start_a_new_pull_while_partner_is_dead(self):
        states=party([mob()])
        states[MAGE]['alive']=False
        self.assertIsNone(choose_target(states))

    def test_only_the_scoped_quest_elite_can_be_selected(self):
        boss=mob('hogger',entry=448,level=11,elite=True,x=0,y=0,z=38,reaction='hostile')
        states=party([boss],level=11)
        self.assertIsNone(choose_target(states))
        self.assertEqual(choose_target(states,allowed_elites=(448,))['guid'],'hogger')
        boss['entry']=999
        self.assertIsNone(choose_target(states,allowed_elites=(448,)))

    def test_the_quest_elite_must_be_isolated_before_a_new_pull(self):
        boss=mob('hogger',entry=448,level=11,elite=True,x=0,y=0,z=38,reaction='hostile')
        add=mob('add',entry=97,level=9,x=8,y=0,z=38,reaction='hostile')
        states=party([boss,add],level=11)
        self.assertIsNone(choose_target(states,entries=(448,),allowed_elites=(448,)))
        states[WAR]['engaged']=[boss]
        self.assertEqual(choose_target(states,engaged_only=True,allowed_elites=(448,))['guid'],'hogger')

    def test_refuses_elites_critters_tapped_or_friendly_units(self):
        for change in ({"elite": True}, {"type": "critter"}, {"tapped_by_other": True},
                       {"reaction": "friendly"}, {"roles": ["vendor"]}, {"in_combat": True}):
            with self.subTest(change=change):
                self.assertFalse(eligible_target(mob(**change), 3))

    def test_uses_the_lower_party_level_for_safety(self):
        states = party([mob(level=5)])
        states[MAGE]["level"] = 6
        self.assertIsNone(choose_target(states))

    def test_refuses_gray_mobs_that_would_stall_xp(self):
        self.assertFalse(eligible_target(mob(level=1), 5))

    def test_requires_both_characters_to_observe_the_target(self):
        self.assertIsNone(choose_target(party([mob()], [])))

    def test_survivor_can_defend_without_the_dead_partners_visibility(self):
        attacker=mob(in_combat=True)
        states=party([attacker],[])
        states[WAR]['engaged']=[attacker]
        states[MAGE]['alive']=False
        self.assertEqual(choose_target(states,engaged_only=True)['guid'],'one')
        states[WAR]['alive']=False
        self.assertIsNone(choose_target(states,engaged_only=True))

    def test_refuses_a_dense_social_pack_before_pulling(self):
        pack=[mob(str(i),level=7,reaction='hostile',x=i,y=0,z=60) for i in range(4)]
        states=party(pack,level=7)
        self.assertIsNone(choose_target(states))
        isolated=mob('patrol',level=7,reaction='hostile',x=30,y=0,z=60)
        states=party(pack+[isolated],level=7)
        self.assertEqual(choose_target(states)['guid'],'patrol')

    def test_defense_does_not_start_a_new_pull_after_threat_clears(self):
        self.assertIsNone(choose_target(party([mob()]),engaged_only=True))

    def test_an_existing_ambush_uses_a_different_limit_from_starting_a_pull(self):
        bear=mob('bear',level=6,in_combat=True)
        states=party([bear],level=3)
        self.assertIsNone(choose_target(states))
        states[MAGE]['engaged']=[bear]
        self.assertEqual(choose_target(states,engaged_only=True)['guid'],'bear')
        bear['elite']=True
        self.assertIsNone(choose_target(states,engaged_only=True))

    def test_unknown_route_or_blocked_sight_does_not_authorize_a_pull(self):
        for change in ({'reachable':None},{'reachable':False},{'in_sight':False},{'in_sight':None}):
            self.assertFalse(eligible_target(mob(**change),3))

    def test_quest_entry_and_failure_blacklist_are_respected(self):
        states = party([mob("wrong", entry=69), mob("failed"), mob("right", distance=20)])
        self.assertEqual(choose_target(states, (6,), ("failed",))["guid"], "right")

    def test_prefers_a_short_walk_over_a_nearby_unit_behind_a_detour(self):
        states = party([mob("detour", distance=3, path_distance=50), mob("clear", distance=12, path_distance=12)])
        self.assertEqual(choose_target(states)["guid"], "clear")

    def test_prefers_level_appropriate_xp_over_trivial_nearby_creatures(self):
        states = party([mob("trivial", level=1, distance=3), mob("useful", level=3, distance=20)],level=4)
        self.assertEqual(choose_target(states)["guid"],"useful")

    def test_finishes_party_attackers_before_pulling_a_quest_target(self):
        states=party([mob("quest"),mob("attacker",entry=69,in_combat=True)])
        states[WAR]["engaged"]=[mob("attacker",entry=69,in_combat=True)]
        self.assertEqual(choose_target(states,(6,))["guid"],"attacker")


class QuestArrivalTests(unittest.TestCase):
    def test_class_quest_endpoint_and_reward_check_only_use_requested_actor(self):
        runner=object.__new__(Duo)
        runner.guids={WAR:1,MAGE:2}
        runner.metadata=Mock(return_value={'starts_at':[
            {'entry':1,'kind':'npc','spawns':{'points':[{'map':0,'x':100,'y':0,'z':0}]}},
            {'entry':2,'kind':'npc','spawns':{'points':[{'map':0,'x':0,'y':0,'z':0}]}}]})
        runner.lua=Mock(return_value={'x':99,'y':0,'z':0});runner.quest=Mock()
        runner.quest_at('accept',1638,characters=(WAR,))
        runner.lua.assert_called_once_with(WAR,'return me.position()')
        runner.quest.assert_called_once_with('accept',1638,1,(100,0,0),kind='npc',characters=(WAR,))
        with patch('duo_leveling.lab.sql',return_value='1638') as sql:
            self.assertTrue(runner.rewarded(1638,characters=(WAR,)))
        self.assertEqual(sql.call_count,1)
        self.assertIn('guid=1',sql.call_args.args[0])

    def test_class_delivery_preserves_character_scope_at_both_ends(self):
        runner=object.__new__(Duo);runner.quest_at=Mock()
        runner.delivery(1638,characters=(WAR,))
        self.assertEqual(runner.quest_at.call_args_list,
                         [call('accept',1638,characters=(WAR,)),call('turn_in',1638,characters=(WAR,))])

    def test_optional_item_quest_is_not_partially_started_when_a_partner_lacks_it(self):
        runner=object.__new__(Duo)
        runner.guids={WAR:1,MAGE:2};runner.record=Mock();runner.step=Mock()
        runner.lua=Mock(side_effect=lambda c,code:[] if 'quests.log()' in code or c==MAGE else [{'entry':1972}])
        with patch('duo_leveling.lab.sql',return_value=''):
            self.assertFalse(runner.quest_from_item(184))
        runner.step.assert_not_called()
        runner.record.assert_called_once()

    def test_known_item_quest_does_not_consume_a_starter_again(self):
        runner=object.__new__(Duo)
        runner.guids={WAR:1,MAGE:2};runner.step=Mock()
        runner.lua=Mock(return_value=[{'id':184}])
        with patch('duo_leveling.lab.sql',return_value=''):
            self.assertTrue(runner.quest_from_item(184))
        runner.step.assert_not_called()

    def test_world_object_endpoint_uses_its_quest_giver_kind(self):
        runner=object.__new__(Duo)
        runner.metadata=Mock(return_value={'ends_at':[{'entry':55,'kind':'object','spawns':{'points':[{'map':0,'x':1,'y':2,'z':3}]}}]})
        runner.quest=Mock()
        runner.quest_at('turn_in',37)
        runner.quest.assert_called_once_with('turn_in',37,55,(1,2,3),kind='object')

    def test_multiple_quest_givers_use_the_nearest_local_endpoint(self):
        runner=object.__new__(Duo)
        runner.metadata=Mock(return_value={'starts_at':[
            {'entry':1,'kind':'npc','spawns':{'points':[{'map':1,'x':0,'y':0,'z':0}]}},
            {'entry':2,'kind':'npc','spawns':{'points':[{'map':0,'x':100,'y':0,'z':0}]}},
            {'entry':3,'kind':'npc','spawns':{'points':[{'map':0,'x':2,'y':0,'z':0}]}}]})
        runner.lua=Mock(return_value={'x':0,'y':0,'z':0})
        runner.quest=Mock()
        runner.quest_at('accept',109)
        runner.quest.assert_called_once_with('accept',109,3,(2,0,0),kind='npc')

    def test_missing_supported_quest_endpoint_fails_before_an_interaction(self):
        runner=object.__new__(Duo)
        runner.metadata=Mock(return_value={'starts_at':[]})
        runner.quest=Mock()
        with self.assertRaisesRegex(RuntimeError,'No supported local endpoint'):
            runner.quest_at('accept',184)
        runner.quest.assert_not_called()

    def runner(self, distance):
        runner=object.__new__(Duo)
        runner.guids={WAR:1,MAGE:2}
        runner.move=Mock()
        runner.reserve_space=Mock(return_value=True)
        runner.equip_upgrades=Mock()
        runner.lua=Mock(side_effect=lambda char,code: [] if 'quests.log' in code else {'distance':distance,'in_sight':True})
        failed={c:{'ok':False,'error':{'code':'unreachable'}} for c in (WAR,MAGE)}
        runner.step=Mock(side_effect=[failed,{c:{'ok':True} for c in (WAR,MAGE)}])
        return runner

    def test_nearby_npc_requires_a_new_acknowledged_interaction(self):
        runner=self.runner(3.3)
        with patch('duo_leveling.lab.sql',return_value=''):
            runner.quest('accept',33,196,(0,0,0))
        self.assertEqual(runner.step.call_count,2)

    def test_out_of_range_walk_failure_is_not_relabelled_as_success(self):
        runner=self.runner(6)
        with patch('duo_leveling.lab.sql',return_value=''):
            with self.assertRaisesRegex(RuntimeError,'not confirmed'):
                runner.quest('accept',33,196,(0,0,0))
        self.assertEqual(runner.step.call_count,1)

    def test_already_on_refusal_needs_fresh_quest_log_evidence(self):
        runner=self.runner(3)
        runner.step=Mock(return_value={c:{'ok':False,'error':{'code':'already_on'}} for c in (WAR,MAGE)})
        runner.lua=Mock(side_effect=[[],[],[{'id':33}],[{'id':33}]])
        runner.record=Mock()
        with patch('duo_leveling.lab.sql',return_value=''):
            runner.quest('accept',33,196,(0,0,0))
        self.assertEqual(runner.record.call_count,2)

    def test_already_on_without_observed_log_entry_remains_failure(self):
        runner=self.runner(3)
        runner.step=Mock(return_value={c:{'ok':False,'error':{'code':'already_on'}} for c in (WAR,MAGE)})
        with patch('duo_leveling.lab.sql',return_value=''):
            with self.assertRaisesRegex(RuntimeError,'not confirmed'):
                runner.quest('accept',33,196,(0,0,0))

    def test_timed_out_turn_in_retries_only_with_fresh_completed_quest(self):
        for complete in (True,False):
            with self.subTest(complete=complete):
                runner=self.runner(2)
                runner.lua=Mock(side_effect=lambda c,code: [{'id':33,'complete':True}] if 'quests.log' in code else {'distance':2,'in_sight':True})
                runner.observe=Mock(return_value=[{'id':33,'complete':complete}])
                runner.step=Mock(side_effect=[{c:{'ok':False,'error':{'code':'timeout'}} for c in (WAR,MAGE)},
                                              {c:{'ok':True} for c in (WAR,MAGE)}])
                with patch('duo_leveling.lab.sql',return_value=''):
                    if complete:
                        runner.quest('turn_in',33,196,(0,0,0))
                        self.assertEqual(runner.step.call_count,2)
                    else:
                        with self.assertRaisesRegex(RuntimeError,'not confirmed'):
                            runner.quest('turn_in',33,196,(0,0,0))
                        self.assertEqual(runner.step.call_count,1)

    def test_shared_npc_reward_scenes_finish_before_the_second_player_turns_in(self):
        for quest,scene_s in ((112,7.1),(114,22.4)):
            with self.subTest(quest=quest):
                runner=self.runner(2)
                runner.lua=Mock(side_effect=lambda c,code: [{'id':quest,'complete':True}] if 'quests.log' in code else {'distance':2,'in_sight':True})
                clock=[0.0]
                available=[0.0]
                accepted=[]
                def world_step(label,bodies,timeout):
                    if label.startswith('Wait for the shared NPC scene'):
                        # Execute the driver's actual wait against this fake
                        # shared NPC clock, rather than sleeping in the test.
                        import re
                        clock[0]+=float(re.search(r'wait\((\d+)\)',next(iter(bodies.values()))).group(1))
                        return {c:{'ok':True} for c in bodies}
                    results={}
                    for c in bodies:
                        if clock[0]<available[0]:
                            results[c]={'ok':False,'error':{'code':'timeout'}}
                            clock[0]+=5
                        else:
                            accepted.append(c)
                            available[0]=clock[0]+scene_s
                            results[c]={'ok':True}
                    return results
                runner.step=Mock(side_effect=world_step)
                with patch('duo_leveling.lab.sql',return_value=''):
                    runner.quest('turn_in',quest,253,(0,0,0))
                self.assertEqual(accepted,[WAR,MAGE])

    def test_timed_out_reward_needs_saved_server_state_and_a_fresh_empty_log(self):
        for saved in ('87',''):
            with self.subTest(saved=bool(saved)):
                runner=self.runner(2)
                runner.lua=Mock(side_effect=lambda c,code:[{'id':87,'complete':True}] if 'quests.log' in code else {'distance':2,'in_sight':True})
                runner.observe=Mock(side_effect=[[],[],{'quests':[],'level':8,'xp':{}},{'quests':[],'level':8,'xp':{}}])
                runner.step=Mock(return_value={c:{'ok':False,'error':{'code':'timeout'}} for c in (WAR,MAGE)})
                runner.record=Mock()
                with patch('duo_leveling.lab.sql',side_effect=['','',saved,saved]):
                    if saved:
                        runner.quest('turn_in',87,246,(0,0,0))
                        self.assertEqual(runner.record.call_count,2)
                        self.assertFalse(runner.record.call_args.kwargs['attempt']['ok'])
                        runner.equip_upgrades.assert_called_once()
                    else:
                        with self.assertRaisesRegex(RuntimeError,'not confirmed'):
                            runner.quest('turn_in',87,246,(0,0,0))
                        runner.equip_upgrades.assert_not_called()


class GatheringTests(unittest.TestCase):
    def test_westfall_camp_crosses_the_known_bridge_before_planning_a_local_prefix(self):
        runner=object.__new__(Duo);runner.camp_standoff=28
        runner.observe=Mock(return_value={'map':0,'x':-9466,'y':74,'z':57})
        runner.move=Mock();runner.defend=Mock();runner.record=Mock();runner.require_ok=Mock()
        camp=(-9839.89,948.362,29.1304)
        def plan(*args):
            runner.move.assert_called_once_with(-9848.84375,917.684326171875,30.760650634765625)
            return {WAR:{'ok':True,'data':{'waypoints':[dict(zip(('x','y','z'),camp))]}}}
        runner.step=Mock(side_effect=plan)
        runner.move_to_camp(camp)

    def test_westfall_camp_does_not_repeat_the_bridge_after_arrival(self):
        runner=object.__new__(Duo);runner.camp_standoff=28
        runner.observe=Mock(return_value={'map':0,'x':-9849,'y':917,'z':31})
        runner.move=Mock();runner.defend=Mock();runner.record=Mock();runner.require_ok=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'waypoints':[{'x':-9839,'y':948,'z':29}]}}})
        runner.move_to_camp((-9839,948,29));runner.move.assert_not_called()

    def test_wrong_map_does_not_use_westfall_bank_coordinates(self):
        runner=object.__new__(Duo);runner.camp_standoff=28
        runner.observe=Mock(return_value={'map':1,'x':-9466,'y':74,'z':57});runner.move=Mock()
        with self.assertRaisesRegex(RuntimeError,'map0 origin'):runner.move_to_camp((-9839,948,29))
        runner.move.assert_not_called()

    def object_runner(self,after=None):
        runner=object.__new__(Duo)
        states=party([],level=14)
        for s in states.values():s.update(alive=True,combat=False,position={'x':0,'y':0,'z':0})
        obj=dict(guid='object',entry=2724,x=10,y=0,z=0,reachable=True,in_sight=True,state='closed')
        runner.snapshots=Mock(return_value=states)
        runner.lua=Mock(side_effect=lambda c,code:[obj] if 'objects.nearby' in code else after or self.log(2))
        runner.record=Mock();runner.follow_route=Mock();runner.require_ok=Mock();runner.fight=Mock()
        runner.step=Mock(side_effect=lambda label,bodies,timeout:
                         {WAR:{'ok':True,'data':{'waypoints':[{'x':0,'y':0,'z':0},{'x':10,'y':0,'z':0}]}}}
                         if label=='Validate exact quest object approach' else {c:{'ok':True} for c in bodies})
        return runner,states,obj

    @staticmethod
    def log(have=2,**changes):
        return [dict(id=151,complete=False,objectives=[{'kind':'item','entry':814,'have':have,'need':8}],**changes)]

    def test_opening_ack_without_matching_quest_progress_is_not_collection_success(self):
        runner,_,_=self.object_runner()
        self.assertFalse(runner.gather_one(WAR,151,2724,self.log(2)))
        self.assertFalse(runner.record.call_args.kwargs['progress_observed'])

    def test_matching_item_count_delta_confirms_collection(self):
        runner,_,_=self.object_runner(self.log(3))
        self.assertTrue(runner.gather_one(WAR,151,2724,self.log(2)))
        runner.follow_route.assert_called_once_with(
            [{'x':0,'y':0,'z':0},{'x':10,'y':0,'z':0}],stop_before_hostiles=32)

    def test_late_quest_progress_keeps_the_failed_activation_acknowledgement(self):
        runner,_,_=self.object_runner(self.log(3))
        old=runner.step.side_effect
        runner.step.side_effect=lambda label,bodies,timeout:old(label,bodies,timeout) if 'Validate' in label else {
            WAR:{'ok':False,'error':{'code':'timeout'}}}
        self.assertTrue(runner.gather_one(WAR,151,2724,self.log(2)))
        self.assertFalse(runner.record.call_args.kwargs['result']['ok'])

    def test_partner_only_visibility_loss_prevents_the_shared_object_approach(self):
        runner,_,obj=self.object_runner()
        runner.lua.side_effect=lambda c,code:[dict(obj,in_sight=False)] if c==MAGE else [obj]
        self.assertFalse(runner.gather_one(WAR,151,2724,self.log(2)))
        runner.step.assert_not_called();runner.follow_route.assert_not_called()

    def test_new_hostile_after_the_route_prevents_object_use(self):
        runner,states,_=self.object_runner(self.log(3))
        def patrol(*args,**kwargs):
            states[MAGE]['nearby']=[mob('patrol',level=14,reaction='hostile',x=10,y=0,z=0)]
        runner.follow_route.side_effect=patrol
        self.assertFalse(runner.gather_one(WAR,151,2724,self.log(2)))
        self.assertEqual(runner.step.call_count,1)

    def test_dense_object_guards_are_not_walked_into_or_pulled(self):
        runner,states,_=self.object_runner()
        for s in states.values():
            s['nearby']=[mob(str(i),level=14,reaction='hostile',x=10+i,y=0,z=0) for i in range(3)]
        self.assertFalse(runner.gather_one(WAR,151,2724,self.log(2)))
        runner.step.assert_not_called();runner.follow_route.assert_not_called();runner.fight.assert_not_called()

    def test_one_supported_object_guard_is_cleared_before_any_object_walk(self):
        runner,states,_=self.object_runner()
        for s in states.values():s['nearby']=[mob('guard',level=14,reaction='hostile',x=10,y=0,z=0)]
        self.assertFalse(runner.gather_one(WAR,151,2724,self.log(2)))
        runner.fight.assert_called_once();runner.follow_route.assert_not_called();runner.step.assert_not_called()

    def test_fallen_partner_prevents_collection_and_approach(self):
        runner,states,_=self.object_runner();states[MAGE]['alive']=False
        self.assertFalse(runner.gather_one(WAR,151,2724,self.log(2)))
        runner.lua.assert_not_called();runner.step.assert_not_called()

    def test_unshared_or_unreachable_object_does_not_start_a_walk(self):
        for missing in ('shared','reachable','in_sight'):
            with self.subTest(missing=missing):
                runner,_,obj=self.object_runner()
                if missing=='shared':runner.lua.side_effect=lambda c,code:[] if c==MAGE else [obj]
                else:obj[missing]=False
                self.assertFalse(runner.gather_one(WAR,151,2724,self.log(2)))
                runner.step.assert_not_called()

    def test_known_small_aggro_boundary_allows_a_distant_object(self):
        states=party([mob('guard',reaction='hostile',x=20,y=0,z=0,aggro_radius=5)])
        for s in states.values():s['position']={'x':0,'y':0,'z':0}
        self.assertFalse(gather_blockers(states,{'x':0,'y':0,'z':0}))
        states[MAGE]['nearby'][0]['aggro_radius']=None
        self.assertEqual(gather_blockers(states,{'x':0,'y':0,'z':0}),{'guard'})

    def test_rare_or_elite_guard_keeps_the_conservative_boundary(self):
        for extra in ({'rank':'rare'},{'elite':True}):
            states=party([mob('guard',reaction='hostile',x=20,y=0,z=0,aggro_radius=5,**extra)])
            for s in states.values():s['position']={'x':0,'y':0,'z':0}
            self.assertEqual(gather_blockers(states,{'x':0,'y':0,'z':0}),{'guard'})

    def test_object_safety_includes_partner_position_and_both_views(self):
        states=party([], [mob('guard',reaction='hostile',x=20,y=0,z=0,aggro_radius=5)])
        states[WAR]['position']={'x':0,'y':0,'z':0};states[MAGE]['position']={'x':18,'y':0,'z':0}
        self.assertEqual(gather_blockers(states,{'x':0,'y':0,'z':0}),{'guard'})

    def test_other_floor_and_friendly_units_do_not_block_collection(self):
        states=party([mob('lower',reaction='hostile',x=0,y=0,z=-40),mob('friendly',reaction='friendly')])
        for s in states.values():s['position']={'x':0,'y':0,'z':0}
        self.assertFalse(gather_blockers(states,{'x':0,'y':0,'z':0}))

    def test_quest_removal_failure_or_unrelated_progress_is_not_success(self):
        for after in ([],self.log(3,failed=True),[{'id':9,'complete':True}],
                      [{'id':151,'objectives':[{'kind':'item','entry':999,'have':5}]}]):
            self.assertFalse(quest_progressed(self.log(2),after,151))
        self.assertTrue(quest_progressed(self.log(7),[{'id':151,'complete':True}],151))

    def test_goal_at_collection_start_does_not_walk_to_the_object_pocket(self):
        runner=object.__new__(Duo);runner.goal=14;runner.rewarded=Mock(return_value=False)
        runner.snapshots=Mock(return_value=party([],level=14));runner.move_to_camp=Mock()
        with self.assertRaises(LevelGoalReached):runner.gather(151,2724,(1,2,3))
        runner.move_to_camp.assert_not_called()

    def test_depleted_object_pocket_rotates_and_keeps_each_players_progress(self):
        runner=object.__new__(Duo)
        first,second=(1,2,3),(10,20,30)
        location=[None]; collected={c:False for c in (WAR,MAGE)}
        def quests(c):return [{'id':5545,'complete':collected[c]}]
        runner.rewarded=Mock(return_value=False)
        runner.move_to_camp=Mock(side_effect=lambda p:location.__setitem__(0,p))
        runner.snapshots=Mock(side_effect=lambda:{c:{'quests':quests(c)} for c in (WAR,MAGE)})
        runner.lua=Mock(side_effect=lambda c,code:quests(c))
        runner.defend=Mock();runner.rest=Mock();runner.record=Mock();runner.maintenance=Mock(return_value=False)
        def use(c,*args):
            if location[0]==first:return False
            collected[c]=True
            return True
        runner.gather_one=Mock(side_effect=use)
        runner.gather(5545,176793,first,camps=[first,second])
        self.assertTrue(all(collected.values()))
        self.assertEqual(runner.move_to_camp.call_args_list,[unittest.mock.call(first),unittest.mock.call(second)])
        self.assertEqual(runner.record.call_count,2)
        self.assertEqual(runner.maintenance.call_count,2)

    def test_optional_guarded_collection_preserves_an_unfinished_quest(self):
        runner=object.__new__(Duo);runner.rewarded=Mock(return_value=False)
        runner.move_to_camp=Mock();runner.snapshots=Mock(return_value={c:{'quests':self.log()} for c in (WAR,MAGE)})
        runner.defend=Mock();runner.rest=Mock();runner.maintenance=Mock(return_value=False)
        runner.lua=Mock(return_value=self.log());runner.gather_one=Mock(return_value=False);runner.record=Mock()
        self.assertFalse(runner.gather(151,2724,(1,2,3),optional=True))
        self.assertEqual(runner.record.call_args.args[0],'gather_deferred')


class RecoveryEffectsTests(unittest.TestCase):
    def test_harder_field_recovers_before_the_old_health_and_mana_thresholds(self):
        runner=object.__new__(Duo);runner.rest_health_trigger=.95;runner.rest_mana_trigger=.75
        runner.step=Mock(return_value={MAGE:{'ok':True}});runner.wait_recovery_effects=Mock()
        mage={'alive':True,'combat':False,'health':{'current':90,'max':100},
              'power':{'type':'mana','current':70,'max':100}}
        war={'alive':True,'combat':False,'health':{'current':100,'max':100},
             'power':{'type':'rage','current':0,'max':1000}}
        runner.rest({MAGE:mage,WAR:war})
        self.assertEqual(set(runner.step.call_args.args[1]),{MAGE})

    def test_low_mana_recovers_only_the_character_who_needs_it(self):
        runner=object.__new__(Duo)
        runner.step=Mock(return_value={MAGE:{'ok':True}})
        runner.wait_recovery_effects=Mock()
        state={'alive':True,'combat':False,'health':{'current':100,'max':100},
               'power':{'type':'mana','current':10,'max':100}}
        healthy={'alive':True,'combat':False,'health':{'current':100,'max':100},
                 'power':{'type':'rage','current':0,'max':1000}}
        runner.rest({MAGE:state,WAR:healthy})
        self.assertEqual(set(runner.step.call_args.args[1]),{MAGE})
        runner.step.assert_called_once()

    def test_missing_conjured_inventory_stays_a_failed_recovery(self):
        runner=object.__new__(Duo)
        runner.step=Mock(return_value={MAGE:{'ok':False,'error':{'code':'conjure_inventory_not_observed'}}})
        runner.wait_recovery_effects=Mock()
        state={'alive':True,'combat':False,'health':{'current':100,'max':100},
               'power':{'type':'mana','current':10,'max':100}}
        with self.assertRaisesRegex(RuntimeError,'conjure_inventory_not_observed'):
            runner.rest({MAGE:state})
        runner.step.assert_called_once()

    def test_native_wait_is_followed_by_a_fresh_aura_observation(self):
        runner=object.__new__(Duo)
        runner.observe=Mock(side_effect=[[{'spell':15007,'seconds_left':60}],[]])
        runner.step=Mock(return_value={WAR:{'ok':True}})
        runner.record=Mock()
        runner.wait_recovery_effects((WAR,))
        self.assertEqual(runner.observe.call_count,2)
        runner.step.assert_called_once()

    def test_unexpired_recovery_aura_timeout_remains_a_failure(self):
        runner=object.__new__(Duo)
        runner.observe=Mock(return_value=[{'spell':15007,'seconds_left':60}])
        runner.step=Mock(return_value={WAR:{'ok':False,'error':{'code':'recovery_wait_timeout'}}})
        runner.record=Mock()
        with self.assertRaisesRegex(RuntimeError,'not confirmed'):
            runner.wait_recovery_effects((WAR,))


class SupplyTradeTests(unittest.TestCase):
    def test_only_the_exact_owned_potion_offer_can_be_accepted(self):
        status={'state':'open','with':MAGE,'mine':{'money':0,'items':[]},
                'theirs':{'money':0,'items':[{'entry':858,'count':2}]}}
        self.assertTrue(supply_offer_matches(status,MAGE,858,2))
        changes=[{'with':'Someoneelse'},{'state':'complete'},
                 {'mine':{'money':1,'items':[]}},
                 {'mine':{'money':0,'items':[{'entry':858,'count':1}]}},
                 {'theirs':{'money':1,'items':[{'entry':858,'count':2}]}},
                 {'theirs':{'money':0,'items':[{'entry':118,'count':2}]}},
                 {'theirs':{'money':0,'items':[{'entry':858,'count':1}]}},
                 {'theirs':{'money':0,'items':[{'entry':858,'count':2},{'entry':118,'count':1}]}}]
        for change in changes:
            with self.subTest(change=change):
                self.assertFalse(supply_offer_matches({**status,**change},MAGE,858,2))


class SpellDataTests(unittest.TestCase):
    def test_missing_basic_spell_metadata_refuses_to_populate_name_cache(self):
        for metadata in (None,{}, {'id':1}):
            with self.subTest(metadata=metadata):
                runner=object.__new__(Duo)
                runner.lua=Mock(return_value=metadata);runner.record=Mock()
                with self.assertRaisesRegex(RuntimeError,'spell metadata unavailable.*data_dir/dbc'):
                    runner.refresh_spells()
                self.assertFalse(any('spells.find' in args[1] for args,kwargs in runner.lua.call_args_list))
                runner.record.assert_not_called()

    def test_valid_spell_data_allows_individually_unknown_class_abilities(self):
        runner=object.__new__(Duo)
        runner.lua=Mock(side_effect=lambda c,code: {'id':6603} if 'spells.info(6603)' in code else None)
        runner.record=Mock()
        runner.refresh_spells()
        self.assertEqual({args[0] for args,kwargs in runner.lua.call_args_list if 'spells.info(6603)' in args[1]}, {WAR,MAGE})
        self.assertEqual({kwargs['character'] for args,kwargs in runner.record.call_args_list}, {WAR,MAGE})
        self.assertTrue(all(not kwargs['known'] for args,kwargs in runner.record.call_args_list))


class CompletedCheckpointTests(unittest.TestCase):
    def test_level18_and19_current_ranks_avoid_duplicate_trainer_trips(self):
        for level in (18,19):
            runner=object.__new__(Duo);runner.hub='goldshire';runner.trained={}
            obsolete={284,6343,145}
            runner.lua=Mock(side_effect=lambda c,code:level if code=='return me.level()' else
                            [int(i) not in obsolete for i in re.findall(r'spells.known\((\d+)\)',code)] if 'spells.known' in code else True)
            runner.refresh_spells=Mock();runner.move=Mock();runner.step=Mock()
            runner.training()
            self.assertEqual(runner.trained,{WAR:level,MAGE:level})
            runner.move.assert_not_called();runner.step.assert_not_called()

    def test_missing_level18_fireball_still_requires_ordinary_training(self):
        runner=object.__new__(Duo);runner.hub='goldshire';runner.trained={}
        runner.lua=Mock(side_effect=lambda c,code:18 if code=='return me.level()' else
                        [int(i)!=3140 for i in re.findall(r'spells.known\((\d+)\)',code)] if 'spells.known' in code else True)
        runner.refresh_spells=Mock();runner.move=Mock();runner.record=Mock()
        runner.step=Mock(return_value={MAGE:{'ok':True}})
        runner.training()
        self.assertEqual(runner.step.call_args.args[0],'Check affordable class training for '+MAGE)
        runner.step.assert_called_once()

    def test_level16_and17_known_core_does_not_repeat_trainer_trip(self):
        for level in (16,17):
            runner=object.__new__(Duo);runner.hub='goldshire';runner.trained={}
            def book(c,code):
                if code=='return me.level()':return level
                if 'spells.known' in code:return [int(i)!=284 for i in re.findall(r'spells.known\((\d+)\)',code)]
                return True
            runner.lua=Mock(side_effect=book);runner.refresh_spells=Mock();runner.move=Mock();runner.step=Mock()
            runner.training()
            self.assertEqual(runner.trained,{WAR:level,MAGE:level})
            runner.move.assert_not_called();runner.step.assert_not_called()

    def test_missing_level16_warrior_rank_still_requires_training(self):
        runner=object.__new__(Duo);runner.hub='goldshire';runner.trained={}
        def book(c,code):
            if code=='return me.level()':return 16
            if 'spells.known' in code:return [int(i)!=285 for i in re.findall(r'spells.known\((\d+)\)',code)]
            return True
        runner.lua=Mock(side_effect=book);runner.refresh_spells=Mock();runner.move=Mock();runner.record=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True}})
        runner.training()
        self.assertEqual(runner.move.call_count,1)
        self.assertEqual(runner.step.call_args.args[0],'Check affordable class training for '+WAR)

    def test_talent_allocation_checks_each_new_native_level_once(self):
        runner=object.__new__(Duo);runner.talents_checked={}
        states={c:{'level':16,'alive':True,'combat':False} for c in (WAR,MAGE)}
        runner.step=Mock(return_value={c:{'ok':True} for c in (WAR,MAGE)});runner.record=Mock()
        runner.train_earned_talents(states);runner.train_earned_talents(states)
        self.assertEqual(runner.step.call_count,1)
        states[WAR]['level']=17
        runner.train_earned_talents(states)
        self.assertEqual(set(runner.step.call_args.args[1]),{WAR})

    def test_talent_allocation_waits_for_living_idle_characters(self):
        runner=object.__new__(Duo);runner.step=Mock();runner.record=Mock()
        runner.train_earned_talents({WAR:{'level':16,'alive':False,'combat':False},
                                    MAGE:{'level':16,'alive':True,'combat':True}})
        runner.step.assert_not_called()

    def test_sentinel_odd_level_talents_do_not_start_a_trainer_journey(self):
        runner=object.__new__(Duo);runner.goal=18;runner.hub='sentinel_hill'
        runner.train_earned_talents=Mock();runner.training=Mock();runner.move=Mock()
        states={c:{'level':17} for c in (WAR,MAGE)}
        self.assertFalse(runner.new_training(states,(1,2,3)))
        runner.train_earned_talents.assert_called_once_with(states)
        runner.training.assert_not_called();runner.move.assert_not_called()

    def test_saved_hogger_pair_resumes_into_westfall_without_repeating_elwynn(self):
        with tempfile.TemporaryDirectory() as directory,patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(14,10)
            runner.snapshots=Mock(return_value={c:{'level':12} for c in (WAR,MAGE)})
            runner.refresh_spells=Mock();runner.wait_recovery_effects=Mock();runner.rest=Mock()
            runner.defend=Mock()
            runner.lua=Mock(side_effect=lambda c,code: ('1' if c==WAR else '2') if 'me.guid()' in code else True)
            runner.rewarded=Mock(return_value=True);runner.share_healing_supplies=Mock()
            runner.westfall=Mock();runner.elwynn=Mock();runner.finish_checkpoint=Mock()
            with patch('duo_leveling.lab.rpc',return_value=[{'char':c,'status':'in_world'} for c in (WAR,MAGE)]):
                runner.run()
            runner.westfall.assert_called_once();runner.elwynn.assert_not_called()
            runner.finish_checkpoint.assert_called_once()

    def test_resume_defends_before_recovering_and_uses_a_fresh_party_sample(self):
        with tempfile.TemporaryDirectory() as directory,patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(14,10);events=[]
            baseline={WAR:{'level':12,'alive':False},MAGE:{'level':12,'alive':True,'combat':True}}
            recovered={c:{'level':12,'alive':True,'combat':False} for c in (WAR,MAGE)}
            runner.snapshots=Mock(side_effect=[baseline,recovered])
            runner.refresh_spells=Mock();runner.wait_recovery_effects=Mock()
            runner.defend=Mock(side_effect=lambda:events.append('defend'))
            runner.rest=Mock(side_effect=lambda states:events.append('rest'))
            runner.lua=Mock(side_effect=lambda c,code:('1' if c==WAR else '2') if 'me.guid()' in code else True)
            runner.rewarded=Mock(return_value=True);runner.share_healing_supplies=Mock()
            runner.westfall=Mock();runner.finish_checkpoint=Mock()
            with patch('duo_leveling.lab.rpc',return_value=[{'char':c,'status':'in_world'} for c in (WAR,MAGE)]):runner.run()
            self.assertEqual(events,['defend','rest'])
            runner.rest.assert_called_once_with(recovered)

    def test_level12_core_uses_current_ranks_without_another_trainer_trip(self):
        runner=object.__new__(Duo);runner.hub='goldshire';runner.trained={}
        obsolete={6673,143,587,772,5504}
        def book(c,code):
            if code=='return me.level()':return 12
            if 'spells.known' in code:
                return [int(i) not in obsolete for i in re.findall(r'spells.known\((\d+)\)',code)]
            return True
        runner.lua=Mock(side_effect=book);runner.refresh_spells=Mock();runner.move=Mock();runner.step=Mock()
        runner.training()
        self.assertEqual(runner.trained,{WAR:12,MAGE:12})
        runner.move.assert_not_called();runner.step.assert_not_called()

    def test_partner_at_requested_goal_does_not_trigger_an_optional_trainer_trip(self):
        runner=object.__new__(Duo)
        runner.goal=12;runner.hub='goldshire';runner.trained={WAR:10,MAGE:10}
        runner.training=Mock()
        self.assertFalse(runner.new_training({WAR:{'level':11},MAGE:{'level':12}},(1,2,3)))
        runner.training.assert_not_called()

    def test_training_trip_does_not_return_to_camp_after_both_reach_goal(self):
        runner=object.__new__(Duo)
        runner.goal=10;runner.hub='goldshire';runner.trained={WAR:6,MAGE:8}
        runner.training=Mock()
        runner.snapshots=Mock(return_value={c:{'level':10} for c in (WAR,MAGE)})
        runner.move=Mock(side_effect=AssertionError('returned to camp after completing the level goal'))
        self.assertTrue(runner.new_training({WAR:{'level':8},MAGE:{'level':9}},(1,2,3)))
        runner.move.assert_not_called()

    def test_known_core_spells_avoid_a_duplicate_trainer_trip(self):
        for level in (8,10,11,12,13):
            with self.subTest(level=level):
                runner=object.__new__(Duo)
                runner.hub='goldshire'
                runner.trained={}
                runner.lua=Mock(side_effect=lambda c,code:level if code=='return me.level()' else [True]*10 if 'spells.known' in code else True)
                runner.refresh_spells=Mock()
                runner.move=Mock(side_effect=AssertionError('unnecessary trainer journey'))
                runner.step=Mock(side_effect=AssertionError('unnecessary trainer interaction'))
                runner.training()
                self.assertEqual(runner.trained,{WAR:level,MAGE:level})
                self.assertEqual(runner.refresh_spells.call_count,2)

    def test_current_rend_rank_avoids_retraining_but_missing_core_skill_does_not(self):
        for missing in (None,122):
            with self.subTest(missing=missing):
                runner=object.__new__(Duo)
                runner.hub='goldshire';runner.trained={}
                def spellbook(c,code):
                    if code=='return me.level()':return 10
                    if 'spells.known' in code:
                        return [int(i) not in (772,missing) for i in re.findall(r'spells.known\((\d+)\)',code)]
                    return True
                runner.lua=Mock(side_effect=spellbook)
                runner.move=Mock();runner.refresh_spells=Mock();runner.record=Mock()
                runner.step=Mock(return_value={MAGE:{'ok':True}})
                runner.training()
                self.assertEqual(runner.move.call_count,int(missing is not None))
                self.assertEqual(runner.step.call_count,int(missing is not None))

    def test_rerunning_a_completed_goal_does_not_issue_game_actions(self):
        with tempfile.TemporaryDirectory() as directory, patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(5,10)
            runner.snapshots=Mock(return_value={c:{'level':5} for c in (WAR,MAGE)})
            runner.lua=Mock(side_effect=AssertionError('Completed checkpoint issued a game action'))
            with patch('duo_leveling.lab.rpc',return_value=[{'char':c,'status':'in_world'} for c in (WAR,MAGE)]):
                runner.run()
            self.assertEqual(runner.report['status'],'checkpoint_reached')
            self.assertFalse(runner.acted)


class RoadProposalTests(unittest.TestCase):
    def test_patrol_guard_checks_segment_interior_not_only_vertices(self):
        self.assertFalse(field_patrol_clear([(-10461.6,1105.06,36),(-10261.6,1105.06,36)]))

    def test_verified_eastern_field_corridor_avoids_roaming_envelope(self):
        self.assertTrue(field_patrol_clear([(-10658.5,996.851,32.9575),
            (-10260,1000,33.185265),(-10230,1070,38.45098),(-10220.3,1130.18,36.2865)]))
        self.assertFalse(field_patrol_clear([(-10380,1078,37)]))

    def test_patrol_detour_preserves_destination_and_requires_native_verification(self):
        runner=self.runner();origin={'x':-10658.5,'y':996.851,'z':32.9575,'map':0}
        runner.snapshots=Mock(return_value={c:{'level':14,'position':origin} for c in (WAR,MAGE)})
        destination=[-10220.3,1130.18,36.2865]
        safe=[origin]+[dict(zip(('x','y','z'),p)) for p in
                        [(-10260,1000,33.185265),(-10230,1070,38.45098),destination]]
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'verified','waypoints':safe}}})
        proposal=SimpleNamespace(stdout=json.dumps({'status':'unverified','validation_required':True,
            'waypoints':[[-10380,1078,37],destination]}))
        with patch('duo_leveling.lab.runtime_binary',return_value=Path('azworld.exe')), \
             patch('duo_leveling.lab.run',return_value=proposal):
            runner.road_move(*destination)
        code=runner.step.call_args.args[1][WAR]
        points=[list(map(float,v.split(','))) for v in re.findall(r'\{([0-9.,eE-]+)\}',code)]
        self.assertEqual(points[-1],destination)
        self.assertEqual(len(points),3)
        runner.follow_route.assert_called_once_with(safe)

    def test_native_detour_still_entering_patrol_is_never_walked(self):
        runner=self.runner();origin={'x':-10658.5,'y':996.851,'z':32.9575,'map':0}
        runner.snapshots=Mock(return_value={c:{'level':14,'position':origin} for c in (WAR,MAGE)})
        destination=[-10220.3,1130.18,36.2865]
        # The proposal looks clear, but its connected native route bends into
        # the patrol. A second native query must verify the detour too.
        proposal=SimpleNamespace(stdout=json.dumps({'status':'unverified','validation_required':True,
            'waypoints':[[-10260,1000,33.185265],[-10230,1070,38.45098],destination]}))
        bad=[origin,{'x':-10380,'y':1078,'z':37},dict(zip(('x','y','z'),destination))]
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'verified','waypoints':bad}}})
        with patch('duo_leveling.lab.runtime_binary',return_value=Path('azworld.exe')), \
             patch('duo_leveling.lab.run',return_value=proposal):
            with self.assertRaisesRegex(RuntimeError,'still enters.*patrol envelope'):
                runner.road_move(*destination)
        self.assertEqual(runner.step.call_count,2)
        runner.follow_route.assert_not_called()

    def test_rejected_camp_road_needs_fresh_native_success_before_walking(self):
        for revalidated in (False,True):
            with self.subTest(revalidated=revalidated):
                runner=object.__new__(Duo);runner.camp_standoff=28
                runner.defend=Mock();runner.record=Mock();runner.follow_route=Mock()
                points=[dict(x=x,y=0,z=40-.1*x) for x in range(0,101,10)]
                runner.step=Mock(side_effect=[{WAR:{'ok':True,'data':{'waypoints':points}}},
                    {WAR:{'ok':revalidated,'data':{'waypoints':points},'error':{'code':'route_blocked'}}}])
                runner.road_move=Mock(side_effect=RoadValidationFailed({WAR:{'ok':False,'error':{'code':'route_blocked'}}}))
                if revalidated:
                    runner.move_to_camp((100,0,30))
                    runner.follow_route.assert_called_once_with(points[:8],stop_before_hostiles=32)
                else:
                    with self.assertRaisesRegex(RuntimeError,'not confirmed'):runner.move_to_camp((100,0,30))
                    runner.follow_route.assert_not_called()
                self.assertEqual(runner.step.call_count,2)

    def test_camp_rpc_failure_does_not_authorize_the_prior_native_prefix(self):
        runner=object.__new__(Duo);runner.camp_standoff=28
        runner.defend=Mock();runner.record=Mock();runner.follow_route=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'waypoints':[
            dict(x=x,y=0,z=40-.1*x) for x in range(0,101,10)]}}})
        runner.road_move=Mock(side_effect=RoadValidationFailed({WAR:{'ok':False,'error':{'code':'route_timeout'}}}))
        with self.assertRaises(RoadValidationFailed):runner.move_to_camp((100,0,30))
        self.assertEqual(runner.step.call_count,1)
        runner.follow_route.assert_not_called()

    def test_below_floor_town_approach_requires_a_new_whole_route(self):
        runner=self.runner();events=[]
        failed={'ok':False,'error':{'code':'route_unreachable'},'data':{
            'blocked_leg':2,'legs':[{'index':2,'floor_valid':False}],
            'waypoints':[{'x':50,'y':0,'z':0}]}}
        proposal=SimpleNamespace(stdout=json.dumps({'status':'unverified','validation_required':True,
            'waypoints':[[0,0,0],[50,0,-5],[100,0,0]]}))
        def check(label,bodies,timeout):
            events.append('check')
            if len(events)==1:return {WAR:failed}
            self.assertNotIn('{50,0,-5}',bodies[WAR])
            self.assertIn('{100,0,0}',bodies[WAR])
            return {WAR:{'ok':True,'data':{'status':'verified','waypoints':[{'x':100,'y':0,'z':0}]}}}
        runner.step=Mock(side_effect=check)
        runner.follow_route=Mock(side_effect=lambda points:events.append('walk'))
        with patch('duo_leveling.lab.run',return_value=proposal):runner.road_move(100,0,0)
        self.assertEqual(events,['check','check','walk'])
        revision=next(c for c in runner.record.call_args_list if c.args[0]=='road_approach_revision')
        self.assertFalse(revision.kwargs['prior_result']['ok'])

    def test_unobserved_floor_failure_does_not_authorize_dropping_a_waypoint(self):
        runner=self.runner()
        runner.step=Mock(return_value={WAR:{'ok':False,'error':{'code':'route_unreachable'},'data':{
            'blocked_leg':2,'waypoints':[{'x':50,'y':0,'z':0}]}}})
        proposal=SimpleNamespace(stdout=json.dumps({'status':'unverified','validation_required':True,
            'waypoints':[[0,0,0],[50,0,-5],[100,0,0]]}))
        with patch('duo_leveling.lab.run',return_value=proposal),self.assertRaisesRegex(RuntimeError,'not confirmed'):
            runner.road_move(100,0,0)
        runner.follow_route.assert_not_called()

    def test_horizontal_town_approach_gap_still_needs_fresh_full_validation(self):
        runner=self.runner()
        failed={'ok':False,'error':{'code':'route_unreachable'},'data':{
            'blocked_leg':2,'legs':[{'index':2,'floor_valid':True,'gap':5}],
            'waypoints':[{'x':45,'y':0,'z':0}]}}
        verified={'ok':True,'data':{'status':'verified','waypoints':[{'x':100,'y':0,'z':0}]}}
        runner.step=Mock(side_effect=[{WAR:failed},{WAR:verified}])
        with patch('duo_leveling.lab.run',return_value=self.proposal()):runner.road_move(100,0,0)
        self.assertEqual(runner.step.call_count,2)
        self.assertNotIn('{50,0,0}',runner.step.call_args.args[1][WAR])
        runner.follow_route.assert_called_once_with([{'x':100,'y':0,'z':0}])

    def test_known_westfall_bank_includes_the_eastern_gnolls_and_shore(self):
        for p in ((-9733.86,1033.9),(-9639.4,1190.66),(-10049.5,817.679)):
            self.assertTrue(westfall_route_side(*p))
        for p in ((-9465.7,74.5),(-9663,694),(-10069.8,610.5),(-8990,863)):
            self.assertFalse(westfall_route_side(*p))

    def test_eastern_westfall_trip_uses_roads_without_an_elwynn_farm_detour(self):
        runner=object.__new__(Duo);runner.prefer_roads=True
        runner.lua=Mock(return_value={'map':0,'x':-9639.4,'y':1190.66,'z':7.14707})
        runner.bridge_move=Mock();runner.road_move=Mock();runner.record=Mock()
        runner.move(-10509,1045,61)
        runner.bridge_move.assert_not_called();runner.record.assert_not_called()
        runner.road_move.assert_called_once_with(-10509,1045,61)

    def test_ranged_camp_approach_preserves_native_floor_vertices(self):
        points=[dict(x=x,y=0,z=40-.1*x) for x in range(0,101,10)]
        prefix=camp_approach(points)
        self.assertEqual(prefix,points[:8])
        self.assertGreaterEqual(sum(__import__('math').dist([a[k] for k in ('x','y','z')],
            [b[k] for k in ('x','y','z')]) for a,b in zip(points[7:],points[8:])),28)

    def test_a_camp_already_inside_the_standoff_range_does_not_move_closer(self):
        runner=object.__new__(Duo);runner.camp_standoff=28
        runner.defend=Mock();runner.record=Mock();runner.move=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'waypoints':[
            {'x':0,'y':0,'z':40},{'x':20,'y':0,'z':39}]}}})
        runner.move_to_camp((20,0,39));runner.move.assert_not_called()

    def test_camp_staging_requires_a_complete_path_then_uses_its_real_floor(self):
        for ok in (False,True):
            with self.subTest(ok=ok):
                runner=object.__new__(Duo);runner.camp_standoff=28
                runner.defend=Mock();runner.record=Mock();runner.move=Mock();runner.road_move=Mock()
                runner.step=Mock(return_value={WAR:{'ok':ok,'data':{'waypoints':[
                    dict(x=x,y=0,z=40-.1*x) for x in range(0,101,10)]},'error':{'code':'route_blocked'}}})
                if ok:
                    runner.move_to_camp((100,0,30))
                    runner.road_move.assert_called_once_with(70,0,33.0,stop_before_hostiles=32)
                else:
                    with self.assertRaisesRegex(RuntimeError,'not confirmed'):runner.move_to_camp((100,0,30))
                    runner.move.assert_not_called()
                    runner.road_move.assert_not_called()

    def test_observed_camp_boundary_ends_the_trip_before_later_waypoints(self):
        runner=object.__new__(Duo);runner.defend=Mock();runner.record=Mock()
        runner.observe=Mock(return_value={'x':0,'y':0,'z':0})
        runner.both=Mock(return_value={c:{'ok':True,'data':{'camp_staged':True}} for c in (WAR,MAGE)})
        self.assertTrue(runner.follow_route([{'x':0,'y':0,'z':0},{'x':40,'y':0,'z':0},
                                             {'x':80,'y':0,'z':0}],stop_before_hostiles=32))
        self.assertEqual(runner.both.call_count,1)
        self.assertIn('duo_travel_standoff=32',runner.both.call_args.args[1])

    def test_northern_westfall_legs_do_not_cross_the_bridge_to_reach_y817(self):
        for start,dest in (((-9946.2,852.274,32.082),(-10049.5,817.679,33.4157)),
                           ((-10049.5,817.679,33.4157),(-10154.2,922.038,38.128)),
                           ((-10069.8,610.5,43.6),(-9663,694,37))):
            with self.subTest(start=start,dest=dest):
                runner=object.__new__(Duo)
                runner.lua=Mock(return_value=dict(map=0,**dict(zip(('x','y','z'),start))))
                runner.bridge_move=Mock();runner.follow_route=Mock()
                runner.step=Mock(return_value={WAR:{'ok':True,'data':{'waypoints':[dict(zip(('x','y','z'),dest))]}}})
                runner.move(*dest,_direct=True)
                runner.bridge_move.assert_not_called()
                runner.follow_route.assert_called_once()

    def test_blocked_native_path_requires_a_separate_detour(self):
        for rejected in (False,True):
            with self.subTest(rejected=rejected):
                runner=object.__new__(Duo)
                runner.lua=Mock(return_value={'map':0,'x':0,'y':0,'z':0})
                runner.step=Mock(return_value={WAR:{'ok':False,'error':{'code':'route_blocked'}}})
                runner.record=Mock();runner.follow_route=Mock()
                runner.road_move=Mock(side_effect=RuntimeError('unverified detour') if rejected else None)
                if rejected:
                    with self.assertRaisesRegex(RuntimeError,'unverified detour'):runner.move(100,0,0,_direct=True)
                else:runner.move(100,0,0,_direct=True)
                runner.road_move.assert_called_once_with(100,0,0)
                runner.follow_route.assert_not_called()
                self.assertFalse(runner.record.call_args.kwargs['attempt']['ok'])

    def test_move_selects_observed_bridge_floors_for_the_return_crossing(self):
        runner=object.__new__(Duo)
        runner.lua=Mock(return_value={'map':0,'x':-9848.8,'y':917.7,'z':30.8})
        runner.bridge_move=Mock();runner.step=Mock(side_effect=AssertionError('used the rejected direct bridge route'))
        runner.move(-9462,88,58,_direct=True)
        runner.bridge_move.assert_called_once_with(-9462,88,58,True)

    def test_bridge_preserves_deck_height_and_destination_in_both_directions(self):
        for from_westfall,dest in ((True,[-9472,34,64]),(False,[-10110.6,939.295,33.7459])):
            with self.subTest(from_westfall=from_westfall):
                runner=object.__new__(Duo);runner.record=Mock();runner.follow_route=Mock();runner.move=Mock()
                def validate(label,bodies,timeout):
                    points=[list(map(float,v.split(','))) for v in re.findall(r'\{([0-9.,eE-]+)\}',bodies[WAR])]
                    landing=[-9663,694,37] if from_westfall else [-9848.84375,917.684326171875,30.760650634765625]
                    self.assertEqual(points[-1],landing,'distant destination bypassed the bridge landing')
                    self.assertTrue(any(abs(p[2]-28.937397)<.001 for p in points))
                    self.assertFalse(any(p[2]==14.2 for p in points))
                    self.assertEqual(points[0][1]>850,from_westfall)
                    return {WAR:{'ok':True,'data':{'status':'verified','waypoints':[{'x':dest[0],'y':dest[1],'z':dest[2]}]}}}
                runner.step=Mock(side_effect=validate)
                runner.bridge_move(*dest,from_westfall)
                runner.follow_route.assert_called_once()
                self.assertEqual(runner.move.call_args_list[0].kwargs,{'_direct':True})
                self.assertEqual(runner.move.call_args_list[0].args[1]>850,from_westfall)
                self.assertEqual(runner.move.call_args,call(*dest,_direct=True))

    def test_bridge_continuation_keeps_its_failed_validation(self):
        runner=object.__new__(Duo);runner.record=Mock();runner.follow_route=Mock()
        runner.move=Mock(side_effect=[None,RuntimeError('unverified continuation')])
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'verified','waypoints':[{'x':-9663,'y':694,'z':37}]}}})
        with self.assertRaisesRegex(RuntimeError,'unverified continuation'):
            runner.bridge_move(-9472,34,64,True)
        runner.follow_route.assert_called_once()
        self.assertEqual(runner.move.call_args,call(-9472,34,64,_direct=True))

    def test_partial_bridge_validation_never_starts_walking(self):
        runner=object.__new__(Duo);runner.record=Mock();runner.follow_route=Mock();runner.move=Mock()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'partial','waypoints':[]}}})
        with self.assertRaisesRegex(RuntimeError,'not fully verified'):
            runner.bridge_move(-9663,694,37,True)
        runner.follow_route.assert_not_called()

    def runner(self):
        runner=object.__new__(Duo)
        runner.defend=Mock()
        runner.snapshots=Mock(return_value={c:{'level':7,'position':{'x':0,'y':0,'z':0,'map':0}} for c in (WAR,MAGE)})
        runner.record=Mock()
        runner.follow_route=Mock()
        return runner

    def proposal(self):
        return SimpleNamespace(stdout=json.dumps({'status':'unverified','validation_required':True,
                                                   'waypoints':[[0,0,0],[50,0,0],[100,0,0]]}))

    def test_intermediate_correction_requires_new_complete_native_validation(self):
        runner=self.runner()
        checked=[]
        def validate(label,bodies,timeout):
            points=[list(map(float,v.split(','))) for v in re.findall(r'\{([0-9.,eE-]+)\}',bodies[WAR])]
            self.assertEqual(points[-1],[100,0,0],'changed the requested destination')
            checked.append(points)
            if len(checked)==1:
                return {WAR:{'ok':False,'error':{'code':'route_unreachable'},'data':{'blocked_leg':2,
                             'waypoints':[{'x':51,'y':0,'z':0}]}}}
            return {WAR:{'ok':True,'data':{'status':'verified','waypoints':[{'x':100,'y':0,'z':0}]}}}
        runner.step=Mock(side_effect=validate)
        with patch('duo_leveling.lab.runtime_binary',return_value=Path('azworld.exe')), \
             patch('duo_leveling.lab.run',return_value=self.proposal()):
            runner.road_move(100,0,0)
        self.assertEqual([p[1] for p in checked],[[50,0,0],[51,0,0]])
        runner.follow_route.assert_called_once_with([{'x':100,'y':0,'z':0}])
        self.assertEqual(runner.record.call_args.kwargs['prior_result']['ok'],False)

    def test_partial_final_destination_is_never_corrected_or_walked(self):
        runner=self.runner()
        runner.step=Mock(return_value={WAR:{'ok':False,'error':{'code':'route_unreachable'},
                              'data':{'blocked_leg':3,'waypoints':[{'x':98,'y':0,'z':0}]}}})
        with patch('duo_leveling.lab.runtime_binary',return_value=Path('azworld.exe')), \
             patch('duo_leveling.lab.run',return_value=self.proposal()):
            with self.assertRaisesRegex(RuntimeError,'not confirmed'):
                runner.road_move(100,0,0)
        runner.follow_route.assert_not_called()
        self.assertEqual(runner.step.call_count,1)

    def test_success_without_verified_route_status_does_not_start_walking(self):
        runner=self.runner()
        runner.step=Mock(return_value={WAR:{'ok':True,'data':{'status':'partial','waypoints':[]}}})
        with patch('duo_leveling.lab.runtime_binary',return_value=Path('azworld.exe')), \
             patch('duo_leveling.lab.run',return_value=self.proposal()):
            with self.assertRaisesRegex(RuntimeError,'not fully verified'):
                runner.road_move(100,0,0)
        runner.follow_route.assert_not_called()


class TravelAndCleanupTests(unittest.TestCase):
    def test_passive_wait_watches_partner_threat_and_cleans_only_its_owned_wait(self):
        with tempfile.TemporaryDirectory() as directory, patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(14,10)
            def lua(c,code):
                if 'speed=simulation_speed()' in code:return {'now':0,'speed':1}
                if 'local own=nil' in code:return {'now':0,'step':{'token':runner.run_id+':1','done':False}}
                if 'engaged=units.engaged()' in code:return {'alive':True,'engaged':[mob(in_combat=True)] if c==WAR else []}
                return True
            runner.lua=Mock(side_effect=lua);runner.cleanup=Mock(return_value=[])
            with self.assertRaises(RecoveryInterrupted):
                runner.step('Passive sickness wait',{MAGE:'wait(120);return {ok=true}'},130,watch_party=True)
            runner.cleanup.assert_called_once_with([MAGE])
            self.assertEqual(runner.report['phase']['state'],'interrupted')

    def test_sickness_interruption_defends_then_requires_fresh_aura_observation(self):
        runner=object.__new__(Duo)
        runner.observe=Mock(side_effect=[[{'spell':15007,'seconds_left':90}],[]])
        runner.step=Mock(side_effect=RecoveryInterrupted('partner attacked'))
        runner.defend=Mock();runner.record=Mock()
        runner.wait_recovery_effects((MAGE,))
        runner.defend.assert_called_once()
        self.assertTrue(runner.step.call_args.kwargs['watch_party'])
        self.assertEqual(runner.observe.call_count,2)

    def test_fallen_pair_recovers_together_instead_of_split_corpse_waits(self):
        runner=object.__new__(Duo)
        runner.observe=Mock(return_value=False)
        runner.step=Mock(return_value={c:{'ok':True} for c in (WAR,MAGE)})
        runner.healer_recovery=Mock(return_value={c:{'ok':True} for c in (WAR,MAGE)})
        runner.rest({c:{'alive':False} for c in (WAR,MAGE)})
        runner.healer_recovery.assert_called_once_with([WAR,MAGE])

    def test_failed_safe_rest_can_defer_only_after_fresh_living_observation(self):
        for alive in (True,False):
            with self.subTest(alive=alive):
                runner=object.__new__(Duo)
                failure={'ok':False,'error':{'code':'unsafe_recovery'},'data':{'alive':True}}
                runner.step=Mock(return_value={WAR:failure})
                runner.lua=Mock(return_value=False)  # Not a ghost at a healer.
                runner.observe=Mock(return_value=alive)
                runner.record=Mock()
                if alive:
                    runner.rest({WAR:{'alive':False}})
                    self.assertFalse(runner.record.call_args.kwargs['attempt']['ok'])
                else:
                    with self.assertRaisesRegex(RuntimeError,'not confirmed'):
                        runner.rest({WAR:{'alive':False}})

    def test_stop_request_finishes_fresh_attackers_before_stopping(self):
        with tempfile.TemporaryDirectory() as directory, patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(10,10)
            (runner.directory/'stop.request').write_text('stop')
            runner.observe=Mock(return_value=True)
            runner.defend=Mock()
            runner.lua=Mock(side_effect=AssertionError('started new travel during a stop'))
            with self.assertRaises(StopRequested):
                runner.both('Travel','return true')
            runner.defend.assert_called_once()
            self.assertFalse(runner.acted)

    def test_uncertain_attacker_can_clear_before_a_fresh_observation(self):
        runner=object.__new__(Duo)
        attacker=mob('gone',in_combat=True)
        states=party([],[])
        states[WAR]['engaged']=[attacker]
        runner.lua=Mock(return_value={'alive':True,'engaged':[attacker]})
        runner.snapshots=Mock(return_value=states)
        runner.observe=Mock(side_effect=[{'alive':True,'engaged':[attacker]}]*2+
                                       [{'alive':True,'engaged':[]}]*2)
        runner.record=Mock()
        runner.fight=Mock()
        runner.defend()
        runner.fight.assert_not_called()
        self.assertEqual(runner.record.call_args.args[0],'defense_threat_cleared')

    def test_actual_attacker_outside_nearby_scan_needs_fresh_visibility(self):
        runner=object.__new__(Duo)
        attacker=mob('active',in_combat=True)
        states=party([],[])
        states[WAR]['engaged']=[attacker]
        runner.lua=Mock(return_value={'alive':True,'engaged':[attacker]})
        runner.snapshots=Mock(side_effect=[states,party([])])
        runner.observe=Mock(side_effect=[{'alive':True,'engaged':[attacker]}]*2+
                                       [{'alive':True,'engaged':[attacker]},
                                         {'alive':True,'engaged':[]},[attacker],[attacker]])
        runner.record=Mock()
        runner.fight=Mock()
        runner.rest=Mock()
        runner.defend()
        runner.fight.assert_called_once_with(attacker,defensive=True)

    def test_read_observation_retries_a_transient_eval_deadline(self):
        runner=object.__new__(Duo)
        runner.lua=Mock(side_effect=[RuntimeError('context deadline exceeded'),{'alive':True}])
        with patch('duo_leveling.time.sleep'):
            self.assertEqual(runner.observe(MAGE,'return me.alive()'),{'alive':True})
        self.assertEqual(runner.lua.call_count,2)

    def test_read_retry_does_not_hide_a_failed_lua_task(self):
        runner=object.__new__(Duo)
        runner.lua=Mock(side_effect=RuntimeError('ran 3s without waiting'))
        with self.assertRaisesRegex(RuntimeError,'ran 3s'):
            runner.observe(WAR,'return task.list()')
        self.assertEqual(runner.lua.call_count,1)

    def test_read_observation_retries_windows_socket_buffer_pressure(self):
        runner=object.__new__(Duo)
        error=OSError(10055,'socket buffer pressure')
        runner.lua=Mock(side_effect=[error,{'alive':True}])
        with patch('duo_leveling.time.sleep'):
            self.assertEqual(runner.observe(WAR,'return me.alive()'),{'alive':True})
        self.assertEqual(runner.lua.call_count,2)

    def test_persistent_socket_pressure_is_bounded_and_preserves_error(self):
        runner=object.__new__(Duo);error=OSError(10055,'socket buffer pressure')
        runner.lua=Mock(side_effect=error)
        with patch('duo_leveling.time.sleep'),self.assertRaises(OSError) as caught:
            runner.observe(MAGE,'return me.alive()')
        self.assertIs(caught.exception,error)
        self.assertEqual(runner.lua.call_count,3)

    def test_unrelated_socket_failure_is_not_retried(self):
        runner=object.__new__(Duo);runner.lua=Mock(side_effect=OSError(10061,'refused'))
        with patch('duo_leveling.time.sleep'),self.assertRaises(OSError):
            runner.observe(WAR,'return me.alive()')
        self.assertEqual(runner.lua.call_count,1)

    def test_defense_does_not_start_recovery_while_another_attacker_remains(self):
        runner=object.__new__(Duo)
        enemy=mob('attacker',in_combat=True)
        threatened=party([enemy])
        threatened[WAR]['engaged']=[enemy]
        clear=party([])
        runner.lua=Mock(side_effect=[{'alive':True,'engaged':[enemy]},{'alive':True,'engaged':[]}]*2+
                                   [{'alive':True,'engaged':[]},{'alive':True,'engaged':[]}])
        runner.snapshots=Mock(side_effect=[threatened,threatened,threatened,clear])
        runner.fight=Mock()
        runner.rest=Mock()
        runner.defend()
        self.assertEqual(runner.fight.call_count,2)
        runner.rest.assert_called_once_with(clear)

    def test_single_actor_step_does_not_query_an_unrelated_closed_session(self):
        with tempfile.TemporaryDirectory() as directory, patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(10,10)
            def lua(character,code):
                self.assertEqual(character,MAGE,'queried the closed warrior session')
                if 'task.spawn' in code:
                    return 1
                if 'speed=simulation_speed()' in code:
                    return {'now':0,'speed':1}
                if 'local own=nil' in code:
                    return {'now':0,'step':{'token':runner.run_id+':1','done':True,'result':{'ok':True}}}
                return True
            runner.lua=Mock(side_effect=lua)
            self.assertTrue(runner.step('Recover mage only',{MAGE:'return true'})[MAGE]['ok'])

    def test_capacity_check_with_enough_room_does_not_discard_items(self):
        runner=object.__new__(Duo)
        runner.lua=Mock(return_value=5)
        runner.step=Mock()
        self.assertTrue(runner.reserve_space(2))
        runner.step.assert_not_called()

    def test_protected_inventory_falls_back_to_normal_vendor(self):
        runner=object.__new__(Duo)
        runner.lua=Mock(return_value=0)
        runner.step=Mock(return_value={c:{'ok':False,'error':{'code':'no_disposable_item'}} for c in (WAR,MAGE)})
        runner.record=Mock()
        runner.snapshots=Mock(return_value={'observed':'state'})
        runner.maintenance=Mock()
        self.assertFalse(runner.reserve_space(2))
        runner.maintenance.assert_called_once_with({'observed':'state'},force=True)

    def test_cleared_threat_between_samples_does_not_start_unrelated_combat(self):
        runner=object.__new__(Duo)
        runner.lua=Mock(side_effect=[{'alive':True,'engaged':[mob()]},{'alive':True,'engaged':[]}])
        runner.snapshots=Mock(return_value=party([mob('unrelated')]))
        runner.fight=Mock()
        runner.defend()
        runner.fight.assert_not_called()

    def test_slow_world_does_not_treat_95_wall_seconds_as_90_game_seconds(self):
        with tempfile.TemporaryDirectory() as directory, patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(10,10)
            clock=[0.0]
            def lua(character,code):
                if 'task.spawn' in code:
                    return 1
                if 'speed=simulation_speed()' in code:
                    return {'now':0,'speed':.1}
                if 'local own=nil' in code:
                    done=clock[0]>0
                    return {'now':9500 if done else 0,
                            'step':{'token':runner.run_id+':1','done':done,'result':{'ok':True}}}
                return True
            runner.lua=Mock(side_effect=lua)
            with patch('duo_leveling.time.monotonic',side_effect=lambda:clock[0]), \
                 patch('duo_leveling.time.sleep',side_effect=lambda seconds:clock.__setitem__(0,clock[0]+95)):
                result=runner.both('Slow world action','return true',90)
            self.assertTrue(all(r['ok'] for r in result.values()))
            self.assertEqual(clock[0],95)

    def test_mage_attackers_are_defended_even_without_warrior_threat(self):
        states=party([mob('quest'),mob('mage-attacker',in_combat=True)])
        states[MAGE]['engaged']=[mob('mage-attacker',in_combat=True)]
        self.assertEqual(choose_target(states)['guid'],'mage-attacker')

    def test_attacker_must_also_be_visible_to_the_warrior(self):
        states=party([], [mob('mage-attacker',in_combat=True)])
        states[MAGE]['engaged']=[mob('mage-attacker',in_combat=True)]
        self.assertIsNone(choose_target(states))

    def test_long_verified_mine_segment_preserves_slope_and_party_distance(self):
        points=[dict(x=x,y=0,z=40-.3*x) for x in range(0,121,10)]
        stops=route_stops(points)
        previous=points[0]
        import math
        for point in stops:
            self.assertLessEqual(math.dist(tuple(previous.values()),tuple(point.values())),
                                 35+math.dist(tuple(points[0].values()),tuple(points[1].values())))
            self.assertIn(point,points,'invented an intermediate elevation')
            self.assertAlmostEqual(point['z'],40-.3*point['x'])
            previous=point
        self.assertEqual(stops[-1],points[-1])

    def test_sparse_steep_path_does_not_invent_an_endpoint_between_floors(self):
        points=[dict(x=0,y=0,z=85),dict(x=120,y=0,z=60)]
        self.assertEqual(route_stops(points),[points[-1]])

    def test_cleanup_failure_still_attempts_other_actor_and_retains_error(self):
        with tempfile.TemporaryDirectory() as directory, patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(10,10)
            runner.lua=Mock(side_effect=[TimeoutError('first actor unavailable'),True])
            errors=runner.cleanup((WAR,MAGE),stop_combat=True)
            self.assertEqual(runner.lua.call_count,2)
            self.assertEqual(errors[0]['character'],WAR)
            self.assertEqual(runner.report['cleanup_errors'],errors)

    def test_primary_action_failure_survives_two_cleanup_failures(self):
        with tempfile.TemporaryDirectory() as directory, patch('duo_leveling.lab.LAB',Path(directory)):
            runner=Duo(10,10)
            runner.lua=Mock(side_effect=[1,1,RuntimeError('primary clock failure'),
                                         TimeoutError('war cleanup'),TimeoutError('mage cleanup')])
            with self.assertRaisesRegex(RuntimeError,'primary clock failure'):
                runner.both('Test cleanup','return true')
            self.assertEqual(len(runner.report['cleanup_errors']),2)


class ErrorParkingTests(unittest.TestCase):
    def runner(self):
        runner=object.__new__(Duo)
        runner.hub='sentinel_hill';runner.prefer_roads=True;runner.camp_standoff=28
        runner.report={'status':'attention','error':'original route error'}
        runner.save_report=Mock();runner.record=Mock();runner.defend=Mock();runner.rest=Mock()
        runner.wait_recovery_effects=Mock();runner.move=Mock()
        runner.snapshots=Mock(return_value={c:{'alive':True,'combat':False,
            'health':{'current':100,'max':100},'position':{'x':-10636.3,'y':1127.26,'z':33.8767}}
            for c in (WAR,MAGE)})
        runner.both=Mock(return_value={c:{'ok':True} for c in (WAR,MAGE)})
        return runner

    def test_failed_parking_anchor_keeps_original_error_and_tries_another(self):
        runner=self.runner();runner.move.side_effect=[RuntimeError('first anchor rejected'),None]
        self.assertTrue(runner.park_after_error())
        self.assertEqual(runner.report['error'],'original route error')
        self.assertEqual(runner.report['status'],'attention')
        self.assertTrue(runner.report['safe_parking']['ok'])
        self.assertEqual(len(runner.report['safe_parking']['attempts']),1)
        self.assertTrue(runner.prefer_roads);self.assertEqual(runner.camp_standoff,28)

    def test_all_failed_parking_routes_do_not_report_a_successful_checkpoint(self):
        runner=self.runner();runner.move.side_effect=RuntimeError('no verified route')
        self.assertFalse(runner.park_after_error())
        self.assertEqual(runner.move.call_count,2)
        self.assertFalse(runner.report['safe_parking']['ok'])
        self.assertEqual(runner.report['error'],'original route error')
        self.assertEqual(runner.report['status'],'attention')

    def test_cli_parking_failure_does_not_mask_the_primary_error(self):
        with tempfile.TemporaryDirectory() as directory:
            runner=Mock(directory=Path(directory),acted=True,report={})
            runner.run.side_effect=RuntimeError('primary game error')
            runner.park_after_error.side_effect=RuntimeError('secondary parking error')
            runner.cleanup.return_value=[]
            with patch('duo_leveling.Duo',return_value=runner),patch('duo_leveling.lab.select_instance'), \
                 patch('duo_leveling.lab.file_lock',return_value=nullcontext()), \
                 patch('duo_leveling.sys.argv',['duo_leveling.py','run','--goal-level','14']):
                with self.assertRaisesRegex(RuntimeError,'primary game error'):main()
            runner.park_after_error.assert_called_once()
            self.assertEqual(runner.report['error'],'primary game error')

    def test_cooperative_stop_does_not_start_an_unrequested_town_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            runner=Mock(directory=Path(directory),acted=True,report={})
            runner.run.side_effect=StopRequested('handoff requested');runner.cleanup.return_value=[]
            with patch('duo_leveling.Duo',return_value=runner),patch('duo_leveling.lab.select_instance'), \
                 patch('duo_leveling.lab.file_lock',return_value=nullcontext()), \
                 patch('duo_leveling.sys.argv',['duo_leveling.py','run','--goal-level','14']):main()
            runner.park_after_error.assert_not_called()
            self.assertEqual(runner.report['status'],'stopped')


if __name__ == "__main__":
    unittest.main()
