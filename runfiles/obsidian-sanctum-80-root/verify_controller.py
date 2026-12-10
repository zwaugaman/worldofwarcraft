"""Verify one frozen controller revision; default is entirely offline.

--native uses sealed fake gameplay APIs in the already-running owned SDK.
It does not launch a realm. Use it only in the owner's aligned native window.
Actual encounter acceptance remains a separate step.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs():
    return {p.name: digest(p) for p in sorted(HERE.iterdir())
            if p.is_file() and p.suffix in ('.py', '.lua')}


def snapshot(d, manage):
    records = manage.lab.records()
    record = records.get(d.service, {})
    listener = manage.lab.listener_pid(d.state['rpc_port'])
    if not manage.lab.owned(d.service, records) or listener != record.get('pid'):
        raise RuntimeError('Owned SDK identity/listener is unconfirmed')
    code = ('return {guid=me.guid(),level=me.level(),alive=me.alive(),auras=units.auras(me.guid()),health=me.health(),'
            'position=me.position(),combat=me.in_combat(),moving=me.moving(),'
            'casting=me.casting(),speed=simulation_speed(),owner=sanctum_owner,tasks=task.list()}')
    actors = d.each(lambda name: d.observe_readonly(name, code)[0])
    for name, a in actors.items():
        active = [t for t in a['tasks'] if t['state'] not in ('done', 'failed', 'stopped')]
        if not (manage.combat_life(a)=='ordinary_living' and a['level'] == 80 and a['speed'] == 8 and a['position']['map'] == 615
                and not a['combat'] and not a['moving'] and not a.get('casting') and not active):
            raise RuntimeError(name + ': fixtures require the living quiet owned roster with no active controller')
    return {'sdk_sha256': manage.SDK_HASH, 'pid': record['pid'], 'listener_pid': listener,
            'record_sha256': hashlib.sha256(json.dumps(record, sort_keys=True).encode()).hexdigest(),
            'actors': actors}


def parity(before, after):
    for field in ('sdk_sha256', 'pid', 'listener_pid', 'record_sha256'):
        if before[field] != after[field]:
            raise RuntimeError('Native fixture process identity changed: ' + field)
    for name, a in before['actors'].items():
        b = after['actors'][name]
        for field in ('guid', 'level', 'owner'):
            if a.get(field) != b.get(field):
                raise RuntimeError(name + ': native fixture state changed: ' + field)
        task_identity = lambda tasks: [(t['id'], t['name'], t['state']) for t in tasks]
        if task_identity(a['tasks']) != task_identity(b['tasks']):
            raise RuntimeError(name + ': native fixture task identity/state changed')
        if math.dist([a['position'][k] for k in ('x', 'y', 'z')],
                     [b['position'][k] for k in ('x', 'y', 'z')]) > .1:
            raise RuntimeError(name + ': native fixture position changed')
        # Natural stamina/shout expiry may clamp current health to a lower max.
        if b['health']['current'] < min(a['health']['current'],b['health']['max']):
            raise RuntimeError(name + ': native fixture health decreased')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--native', action='store_true')
    args = parser.parse_args()
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S-%f')
    mode = 'native' if args.native else 'offline'
    directory = HERE / (mode + '-checks-' + stamp)
    directory.mkdir()
    source = (HERE / 'party.lua').read_text()
    source_sha = hashlib.sha256(source.encode()).hexdigest()
    archive = HERE / 'controller-sources' / (source_sha + '.lua')
    if archive.exists():
        if archive.read_bytes() != source.encode():
            raise RuntimeError('Frozen controller source changed')
    else:
        archive.write_bytes(source.encode())
    start_inputs = inputs()
    external_inputs = {str(ROOT/'scripts/raid_life_state.py'): digest(ROOT/'scripts/raid_life_state.py')}
    jobs = [('python', ['-m', 'unittest', 'discover', '-s', str(HERE), '-p', 'test_*.py'], None)]
    for label, script, offline_args, native_args, offline_file, native_file in [
        ('combat', 'check_combat.py', ['--offline'], [], 'combat-fixture-offline-result.json', 'combat-fixture-result.json'),
        ('tank-rescue', 'check_tank_rescue.py', [], ['--native'], 'tank-rescue-fixture-offline-result.json', 'tank-rescue-fixture-native-result.json'),
        ('hazards', 'check_hazards.py', ['--offline'], [], 'hazard-fixture-offline-result.json', 'hazard-fixture-result.json'),
        ('orbs', 'check_orbs.py', ['--offline'], [], 'orb-fixture-offline-result.json', 'orb-fixture-result.json'),
        ('wave-interrupts', 'check_wave_interrupts.py', [], ['--native'], 'wave-interrupt-offline-result.json', 'wave-interrupt-native-result.json'),
        ('orb-preemptions', 'check_orb_interrupts.py', [], ['--native'], 'orb-preempt-offline-result.json', 'orb-preempt-native-result.json'),
    ]:
        jobs.append((label, [str(HERE / script)] + (native_args if args.native else offline_args),
                     native_file if args.native else offline_file))
    report = {'recorded_at': datetime.now(timezone.utc).isoformat(), 'mode': mode, 'passed': False,
              'runtime_lua_source_sha256': source_sha, 'on_disk_file_sha256': digest(HERE / 'party.lua'),
              'source_archive': str(archive), 'implementation_sha256': start_inputs,
              'external_input_sha256': external_inputs,
              'normalization': 'Python read_text normalizes CRLF to LF before Lua evaluation',
              'runs': [], 'results': [], 'errors': [], 'native_gameplay_acceptance_pending': True}
    d = None
    try:
        if args.native:
            import manage
            d = manage.initialize()
            report['native_before'] = snapshot(d, manage)
        for label, arguments, result_file in jobs:
            command = [sys.executable] + arguments
            completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=45)
            log = directory / (label + '.log')
            log.write_text(completed.stdout + completed.stderr)
            report['runs'].append({'label': label, 'command': command, 'returncode': completed.returncode,
                                   'log': str(log), 'log_sha256': digest(log)})
            if completed.returncode:
                raise RuntimeError(label + ': check failed; see ' + str(log))
            if result_file:
                path = HERE / result_file
                value = json.loads(path.read_text())
                if value['source_sha256'] != source_sha:
                    raise RuntimeError(label + ': fixture source mismatch')
                if 'waves' in value:
                    assert value['waves']['passed'] and value['fissures']['passed']
                    count = len(value['waves']['cases']) + len(value['fissures']['cases'])
                else:
                    assert value['passed']
                    count = len(value['cases'])
                report['results'].append({'path': result_file, 'cases': count, 'sha256': digest(path)})
        report['inputs_unchanged'] = inputs() == start_inputs and all(digest(Path(p))==h for p,h in external_inputs.items())
        if not report['inputs_unchanged']:
            raise RuntimeError('Private implementation changed during checks')
        report['passed'] = True
    except Exception as error:
        report['errors'].append(str(error))
    finally:
        if d is not None:
            try:
                report['native_after'] = snapshot(d, manage)
                if 'native_before' in report:
                    parity(report['native_before'], report['native_after'])
            except Exception as error:
                report['errors'].append('native postconditions: ' + str(error))
                report['passed'] = False
            finally:
                d.close_transport()
        report['controller_cases'] = sum(r['cases'] for r in report['results'])
        import re
        log = directory / 'python.log'
        count = re.search(r'Ran (\d+) tests?', log.read_text()) if log.exists() else None
        report['python_regressions'] = int(count.group(1)) if count else None
        report['native_acceptance_pending'] = not (args.native and report['passed'])
        report['scope'] = 'Sealed fake gameplay APIs; native encounter/effect acceptance remains separate'
        (directory / 'receipt.json').write_text(json.dumps(report, indent=2))
        if report['passed']:
            (HERE / ('native-controller-acceptance.json' if args.native else 'next-window-source.json')).write_text(json.dumps(report, indent=2))
        print(json.dumps({'passed': report['passed'], 'mode': mode, 'source_sha256': source_sha,
                          'controller_cases': report['controller_cases'], 'python_regressions': report['python_regressions'],
                          'receipt': str(directory / 'receipt.json'), 'errors': report['errors']}))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
