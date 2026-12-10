from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import Mock, patch
import copy,json

from raid_tactics import buff_configs, prepare, prepare_pets, prepare_phase


class PetPreparationTests(unittest.TestCase):
    def raid(self):
        actors=[{"Char":"Hunter","Class":"hunter","Spec":"marksmanship",
                 "Kit":{"Level":80,"Pet":{"Entry":7432}}},
                {"Char":"Warlock","Class":"warlock","Spec":"affliction","Kit":{"Level":80}},
                {"Char":"Mage","Class":"mage","Spec":"frost","Kit":{"Level":80}}]
        pet={"guid":"pet","level":80,"health":{"current":100,"max":100},"spells":[{"id":1}]}
        return SimpleNamespace(actors=actors,lua=Mock(return_value=pet))

    def test_required_permanent_companions_use_the_owned_phase_not_buff_casts(self):
        raid=self.raid()
        with tempfile.TemporaryDirectory() as root, patch("raid_tactics.prepare_phase") as phase:
            observed=prepare_pets(raid,Path(root))
        self.assertEqual(set(observed),{"Hunter","Warlock"})
        args=phase.call_args
        self.assertEqual(set(args.args[1]),{"Hunter","Warlock"})
        self.assertEqual(args.args[1]["Hunter"]["entry"],7432)
        self.assertEqual(args.args[1]["Warlock"]["entry"],417)
        self.assertEqual(args.kwargs["driver"],"raid_pet_prepare.lua")

    def test_missing_saved_pet_policy_fails_before_any_character_action(self):
        raid=self.raid();raid.actors[0]["Kit"]["Pet"]=None
        with tempfile.TemporaryDirectory() as root, patch("raid_tactics.prepare_phase") as phase:
            with self.assertRaisesRegex(RuntimeError,"no pet was manufactured"):
                prepare_pets(raid,Path(root))
            phase.assert_not_called()
            raid.lua.assert_not_called()

    def test_post_phase_pet_observation_is_required(self):
        raid=self.raid();raid.lua.return_value=None
        with tempfile.TemporaryDirectory() as root, patch("raid_tactics.prepare_phase"):
            with self.assertRaisesRegex(RuntimeError,"readiness was not observed"):
                prepare_pets(raid,Path(root))

    def test_player_buffs_do_not_repeat_permanent_pet_summons(self):
        raid=self.raid()
        roster={a["Char"]:{"guid":a["Char"],"class":a["Class"],"auras":[]} for a in raid.actors}
        raid.each=lambda fn:roster
        raid.lua.side_effect=lambda name,code:{"guid":name,"spells":{
            "Aspect of the Dragonhawk":61847,"Trueshot Aura":19506,"Fel Armor":47893,
            "Ice Armor":43008,"Arcane Brilliance":43002}}
        names={b["name"] for c in buff_configs(raid).values() for b in c["buffs"]}
        self.assertFalse({"Call Pet","Summon Felhunter"}&names)
        self.assertIn("Trueshot Aura",names)

    def test_later_same_pet_max_health_increase_gets_one_owned_healing_phase(self):
        raid=self.raid();raid.actors=raid.actors[:1]
        before=copy.deepcopy(raid.lua.return_value);injured=copy.deepcopy(before);injured['health']={'current':110,'max':120}
        full=copy.deepcopy(injured);full['health']['current']=120
        raid.lua.side_effect=[injured,full]
        with tempfile.TemporaryDirectory() as root,patch('raid_tactics.prepare_phase') as phase:
            Path(root,'pet-actions.json').write_text(json.dumps({'Hunter':{'state':{'after':before}}}))
            observed=prepare_pets(raid,Path(root))
            self.assertTrue(Path(root,'pet-actions-late-stat-ready.json').exists())
        self.assertEqual(phase.call_count,2);self.assertEqual(phase.call_args.args[3],'pet-actions-late-stat')
        self.assertEqual(observed['Hunter']['health']['current'],120)

    def test_same_max_damage_or_changed_identity_does_not_authorize_retry(self):
        for changed in ('damage','identity','missing-proof'):
            with self.subTest(changed):
                raid=self.raid();raid.actors=raid.actors[:1];before=copy.deepcopy(raid.lua.return_value)
                later=copy.deepcopy(before);later['health']={'current':90,'max':100 if changed=='damage' else 120}
                if changed=='identity':later['guid']='different'
                raid.lua.return_value=later
                with tempfile.TemporaryDirectory() as root,patch('raid_tactics.prepare_phase') as phase:
                    if changed!='missing-proof':Path(root,'pet-actions.json').write_text(json.dumps({'Hunter':{'state':{'after':before}}}))
                    with self.assertRaisesRegex(RuntimeError,'readiness was not observed'):prepare_pets(raid,Path(root))
                    phase.assert_called_once()

    def test_a_second_late_stat_change_remains_failure(self):
        raid=self.raid();raid.actors=raid.actors[:1];before=copy.deepcopy(raid.lua.return_value)
        injured=copy.deepcopy(before);injured['health']={'current':110,'max':120};raid.lua.return_value=injured
        with tempfile.TemporaryDirectory() as root,patch('raid_tactics.prepare_phase') as phase:
            Path(root,'pet-actions.json').write_text(json.dumps({'Hunter':{'state':{'after':before}}}))
            with self.assertRaisesRegex(RuntimeError,'readiness was not observed'):prepare_pets(raid,Path(root))
            self.assertEqual(phase.call_count,2)

    def test_driver_is_not_an_arbitrary_path_option(self):
        with self.assertRaisesRegex(ValueError,"code-owned"):
            prepare_phase(self.raid(),{},Path("unused"),"pets",driver="../other.lua")

    def test_stamina_buff_health_increase_is_healed_before_final_player_rest(self):
        raid=self.raid()
        pet={"current":100,"max":100}
        mana={"current":100,"max":100}
        def companions(*args,**kwargs):
            if pet["current"]<pet["max"]:
                pet["current"]=pet["max"]
                mana["current"]-=10
        def phase(raid,configs,directory,label,**kwargs):
            if label=="rest-actions": mana["current"]=mana["max"]
        def buffs(*args,**kwargs):
            self.assertTrue(kwargs["long_blessings"])
            pet["max"]=150
        observed={"Hunter":{"alive":True,"combat":False,"health":{"current":100,"max":100},
                            "power":{"type":"mana",**mana}}}
        with tempfile.TemporaryDirectory() as root, patch("raid_tactics.prepare_builds"), \
                patch("raid_tactics.prepare_pets",side_effect=companions), \
                patch("raid_tactics.prepare_phase",side_effect=phase), \
                patch("raid_tactics.prepare_buffs",side_effect=buffs), \
                patch("raid_tactics.build_preflight",return_value=observed):
            prepare(raid,Path(root))
        self.assertEqual(pet["current"],150)
        self.assertEqual(mana["current"],100)


if __name__=="__main__":
    unittest.main()
