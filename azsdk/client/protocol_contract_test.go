package client

import (
	"strings"
	"testing"
)

// Compare opcode constants with AzerothCore's definitions, including session-level opcodes and abbreviated names.
// A standalone SDK checkout can run the rest of the tests without downloading the server source.
func TestAzerothCoreOpcodeValues(t *testing.T) {
	server := azerothCoreFile(t, "src/server/game/Server/Protocol/Opcodes.h")
	upstream := map[string]uint64{}
	for name, value := range azerothCoreConstants(t, server) {
		upstream[strings.ReplaceAll(name, "_", "")] = value
	}
	aliases := map[string]string{
		"CmsgGameObjectUse":         "CMSG_GAMEOBJ_USE",
		"SmsgCompressedUpdate":      "SMSG_COMPRESSED_UPDATE_OBJECT",
		"SmsgMoveTeleport":          "MSG_MOVE_TELEPORT",
		"SmsgTradeStatusExt":        "SMSG_TRADE_STATUS_EXTENDED",
		"cmsgCancelAutoRepeat":      "CMSG_CANCEL_AUTO_REPEAT_SPELL",
		"cmsgCastSpellOp":           "CMSG_CAST_SPELL",
		"cmsgInspectAchieves":       "CMSG_QUERY_INSPECT_ACHIEVEMENTS",
		"cmsgItemQuery":             "CMSG_ITEM_QUERY_SINGLE",
		"cmsgQuestRequestRew":       "CMSG_QUESTGIVER_REQUEST_REWARD",
		"cmsgQuestgiverStatusMulti": "CMSG_QUESTGIVER_STATUS_MULTIPLE_QUERY",
		"cmsgSpiritHealerAct":       "CMSG_SPIRIT_HEALER_ACTIVATE",
		"cmsgTaxiQueryAvailable":    "CMSG_TAXIQUERYAVAILABLENODES",
		"smsgAttackerState":         "SMSG_ATTACKERSTATEUPDATE",
		"smsgChatNotFound":          "SMSG_CHAT_PLAYER_NOT_FOUND",
		"smsgCorpseReclaimWait":     "SMSG_CORPSE_RECLAIM_DELAY",
		"smsgCreatureQueryResp":     "SMSG_CREATURE_QUERY_RESPONSE",
		"smsgDamageShield":          "SMSG_SPELLDAMAGESHIELD",
		"smsgDispelLog":             "SMSG_SPELLDISPELLOG",
		"smsgEnvironmentalDmg":      "SMSG_ENVIRONMENTAL_DAMAGE_LOG",
		"smsgGameObjectQueryResp":   "SMSG_GAMEOBJECT_QUERY_RESPONSE",
		"smsgHealLog":               "SMSG_SPELLHEALLOG",
		"smsgHighestThreat":         "SMSG_HIGHEST_THREAT_UPDATE",
		"smsgInitFactions":          "SMSG_INITIALIZE_FACTIONS",
		"smsgInspectAchieves":       "SMSG_RESPOND_INSPECT_ACHIEVEMENTS",
		"smsgInstakillLog":          "SMSG_SPELLINSTAKILLLOG",
		"smsgInvChangeFail":         "SMSG_INVENTORY_CHANGE_FAILURE",
		"smsgItemQuery":             "SMSG_ITEM_QUERY_SINGLE_RESPONSE",
		"smsgNameQueryResp":         "SMSG_NAME_QUERY_RESPONSE",
		"smsgPartyResult":           "SMSG_PARTY_COMMAND_RESULT",
		"smsgPeriodicAura":          "SMSG_PERIODICAURALOG",
		"smsgQuestComplete":         "SMSG_QUESTGIVER_QUEST_COMPLETE",
		"smsgQuestDetails":          "SMSG_QUESTGIVER_QUEST_DETAILS",
		"smsgQuestFailed":           "SMSG_QUESTGIVER_QUEST_FAILED",
		"smsgQuestFailedTimer":      "SMSG_QUESTUPDATE_FAILEDTIMER",
		"smsgQuestInvalid":          "SMSG_QUESTGIVER_QUEST_INVALID",
		"smsgQuestList":             "SMSG_QUESTGIVER_QUEST_LIST",
		"smsgQuestQueryResp":        "SMSG_QUEST_QUERY_RESPONSE",
		"smsgQuestUpdateDone":       "SMSG_QUESTUPDATE_COMPLETE",
		"smsgQuestgiverStatusMulti": "SMSG_QUESTGIVER_STATUS_MULTIPLE",
		"smsgSetFlatSpellMod":       "SMSG_SET_FLAT_SPELL_MODIFIER",
		"smsgSetPctSpellMod":        "SMSG_SET_PCT_SPELL_MODIFIER",
		"smsgSpellDmgLog":           "SMSG_SPELLNONMELEEDAMAGELOG",
		"smsgSpellImmune":           "SMSG_SPELLORDAMAGE_IMMUNE",
		"smsgStealLog":              "SMSG_SPELLSTEALLOG",
	}
	checked := map[string]bool{}
	isOpcode := func(name string) bool {
		name = strings.ToUpper(name)
		return strings.HasPrefix(name, "CMSG") || strings.HasPrefix(name, "SMSG") || strings.HasPrefix(name, "MSG")
	}
	for _, sdk := range sdkContractConstants(t, isOpcode) {
		name := sdk.name
		if canonical, ok := aliases[name]; ok {
			name = canonical
		}
		name = strings.ReplaceAll(strings.ToUpper(name), "_", "")
		want, ok := upstream[name]
		if !ok {
			t.Errorf("%s: opcode %s needs an AzerothCore name mapping", sdk.file, sdk.name)
			continue
		}
		checked[name] = true
		if sdk.value != want {
			t.Errorf("%s: %s = %#x, AzerothCore expects %#x", sdk.file, sdk.name, sdk.value, want)
		}
	}
	if len(checked) == 0 {
		t.Fatal("no matching opcode definitions found")
	}
	t.Logf("checked %d distinct opcodes against AzerothCore", len(checked))
}
