"""Apply LEEROY's small, checked clock adaptation to an AzerothCore source checkout.

Run before building the worldserver. Repeated runs are safe; an incompatible
upstream edit fails before any file is changed.
"""
from pathlib import Path
import argparse
import os
import tempfile
import time

HERE = Path(__file__).resolve().parent


def prepare(root: Path):
    changes = {}

    def edit(path, replacements, include=False):
        target = root / path
        source = target.read_text(encoding="utf-8")
        for before, after in replacements:
            if after in source:
                continue
            if source.count(before) != 1:
                raise RuntimeError(f"AzerothCore changed: expected one clock hook in {path}: {before!r}")
            source = source.replace(before, after, 1)
        if include and '#include "SimulationClock.h"' not in source:
            at = source.index('#include ')
            source = source[:at] + '#include "SimulationClock.h"\n' + source[at:]
        changes[target] = source

    edit("src/common/Utilities/Timer.h", [
        ("static const TimePoint ApplicationStartTime = steady_clock::now();", "static const TimePoint ApplicationStartTime = SimulationClock::SteadyNow();"),
        ("return duration_cast<milliseconds>(steady_clock::now() - GetApplicationStartTime());", "auto start = GetApplicationStartTime();\n    return duration_cast<milliseconds>(SimulationClock::SteadyNow() - start);"),
        ("return uint32(duration_cast<milliseconds>(steady_clock::now() - GetApplicationStartTime()).count());", "return uint32(GetTimeMS().count());"),
        ("return duration_cast<Seconds>(system_clock::now().time_since_epoch());", "return duration_cast<Seconds>(SimulationClock::SystemNow().time_since_epoch());"),
    ], include=True)
    edit("src/server/game/Time/GameTime.cpp", [
        ("TimePoint const StartSteadyPoint = steady_clock::now();", "TimePoint const StartSteadyPoint = SimulationClock::SteadyNow();"),
        ("GameTimeSystemPoint = system_clock::now();", "GameTimeSystemPoint = SimulationClock::SystemNow();"),
        ("GameTimeSteadyPoint = steady_clock::now();", "GameTimeSteadyPoint = SimulationClock::SteadyNow();"),
    ], include=True)
    main = "src/server/apps/worldserver/Main.cpp"
    source = (root / main).read_text(encoding="utf-8")
    tick_before = "        sWorld->Update(diff);\n        realPrevTime = realCurrTime;"
    tick_legacy = '''        sWorld->Update(diff);
        try { SimulationClock::Checkpoint(); }
        catch (std::exception const& error)
        {
            LOG_ERROR("server.worldserver", "{}", error.what());
            World::StopNow(SHUTDOWN_EXIT_CODE);
        }
        realPrevTime = realCurrTime;'''
    final_legacy = '''    try { SimulationClock::Checkpoint(true); }
    catch (std::exception const& error) { LOG_ERROR("server.worldserver", "{}", error.what()); }
    sScriptMgr->OnDatabaseWarnAboutSyncQueries(false);'''
    edit(main, [
        ("_lastChangeMsTime(getMSTime())", "_lastChangeMsTime(uint32(SimulationClock::RealMilliseconds()))"),
        ("std::this_thread::sleep_for(Milliseconds(sleepTime));", "std::this_thread::sleep_for(SimulationClock::RealSleep(Milliseconds(sleepTime)));"),
        ("void WorldUpdateLoop()\n{", 'void WorldUpdateLoop()\n{\n    LOG_INFO("server.worldserver", "LEEROY simulation speed: {}x", SimulationClock::Speed());'),
        (tick_legacy if tick_legacy in source else tick_before, '''        sWorld->Update(diff);
        try { SimulationClock::Checkpoint(); }
        catch (std::exception const& error)
        {
            LOG_ERROR("server.worldserver", "{}", error.what());
            World::StopNow(ERROR_EXIT_CODE);
        }
        realPrevTime = realCurrTime;'''),
        (final_legacy if final_legacy in source else "    sScriptMgr->OnDatabaseWarnAboutSyncQueries(false);", '''    try { SimulationClock::Checkpoint(true); }
    catch (std::exception const& error)
    {
        LOG_ERROR("server.worldserver", "{}", error.what());
        World::StopNow(ERROR_EXIT_CODE);
    }
    sScriptMgr->OnDatabaseWarnAboutSyncQueries(false);'''),
        ("uint32 curtime = getMSTime();", "uint32 curtime = uint32(SimulationClock::RealMilliseconds());"),
    ], include=True)
    # Gameplay paths that bypass the usual Timer/GameTime helpers.
    for path in [
        "src/server/game/World/WorldState.cpp",
        "src/server/game/Entities/Unit/Unit.cpp",
        "src/server/game/Entities/Player/Player.cpp",
        "src/server/game/Spells/Auras/SpellAuras.cpp",
        "src/server/game/Entities/Transport/Transport.cpp",
        "src/server/game/Events/GameEventMgr.cpp",
        "src/server/scripts/World/scourge_invasion.cpp",
        "src/server/scripts/Spells/spell_paladin.cpp",
    ]:
        target = root / path
        source = target.read_text(encoding="utf-8")
        for before, after in [("std::chrono::steady_clock::now()", "SimulationClock::SteadyNow()"),
                              ("std::chrono::system_clock::now()", "SimulationClock::SystemNow()")]:
            source = source.replace(before, after)
        if '#include "SimulationClock.h"' not in source:
            at = source.index('#include ')
            source = source[:at] + '#include "SimulationClock.h"\n' + source[at:]
        changes[target] = source
    edit("src/server/scripts/Events/midsummer.cpp", [
        ("time(nullptr) - GetApplyTime()", "std::chrono::duration_cast<std::chrono::seconds>(SimulationClock::SystemNow().time_since_epoch()).count() - GetApplyTime()"),
    ], include=True)
    # Log envelopes and file rotation belong to real time, just like SDK recordings.
    real_epoch = "std::chrono::duration_cast<Seconds>(std::chrono::system_clock::now().time_since_epoch())"
    for path, count in [("src/common/Logging/LogMessage.cpp", 2),
                        ("src/common/Logging/Log.cpp", 1),
                        ("src/common/Logging/AppenderFile.cpp", 1)]:
        target = root / path
        source = target.read_text(encoding="utf-8")
        if source.count("GetEpochTime()") not in (0, count):
            raise RuntimeError(f"AzerothCore changed: expected {count} real log clocks in {path}")
        source = source.replace("GetEpochTime()", real_epoch)
        changes[target] = source
    changes[root / "src/common/Utilities/SimulationClock.h"] = (HERE / "simulation/SimulationClock.h").read_text(encoding="utf-8")
    for target, source in changes.items():
        if not target.exists() or target.read_text(encoding="utf-8") != source:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=target.parent, delete=False) as out:
                out.write(source)
                temporary = Path(out.name)
            try:
                for attempt in range(30):
                    try:
                        os.replace(temporary, target)
                        break
                    except PermissionError:
                        if attempt == 29:
                            raise
                        time.sleep(0.1)
            finally:
                temporary.unlink(missing_ok=True)
    print("AzerothCore simulation clock prepared.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", nargs="?", type=Path, default=HERE / "azerothcore")
    prepare(parser.parse_args().checkout)
