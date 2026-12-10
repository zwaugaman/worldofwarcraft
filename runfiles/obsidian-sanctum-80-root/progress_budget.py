"""Bind one selected progress window to its actual runtime control directory."""
from datetime import datetime, timezone
import json
from pathlib import Path
import time
import uuid


def _milliseconds(value):
    date = datetime.fromisoformat(value)
    if date.utcoffset() is None:
        raise ValueError('Budget timestamps require an explicit timezone')
    return date.timestamp() * 1000


def _write(path, value):
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temporary.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')
    temporary.replace(path)


def begin(runtime_directory, budget_path, game_seconds, source_sha256, *, wall_ms=None):
    runtime_directory, budget_path = Path(runtime_directory), Path(budget_path)
    budget = json.loads(budget_path.read_text(encoding='utf-8-sig'))
    now = time.time() * 1000 if wall_ms is None else wall_ms
    start, cutoff, deadline = (_milliseconds(budget[k]) for k in ('actual_start', 'closing_cutoff', 'deadline'))
    if not start <= now < cutoff < deadline:
        raise ValueError('Selected progress budget is not open to new pulls')
    if abs(deadline - start - budget['inclusive_seconds'] * 1000) > 1 or deadline - cutoff < 300000:
        raise ValueError('Budget does not preserve its inclusive limit and five-minute closing allowance')
    if budget.get('state') != 'starting' or budget.get('consumed_progress_windows', 0) != 0 or budget['attempt_limit'] != 1:
        raise ValueError('Selected progress window is already consumed or invalid')
    if not 0 < game_seconds <= budget['game_seconds_limit'] <= 1800:
        raise ValueError('Requested game-time limit exceeds the selected progress window')
    if budget.get('source_sha256') != source_sha256:
        raise ValueError('Selected controller source differs from the prepared budget')
    if not budget.get('selection') or not runtime_directory.is_dir():
        raise ValueError('Selected budget or runtime directory is missing')
    control_path = runtime_directory / 'sanctum-control.json'
    previous = json.loads(control_path.read_text(encoding='utf-8-sig')) if control_path.exists() else {}
    if previous.get('hold') and previous.get('hold_after_wall_ms', float('inf')) > now:
        raise ValueError('An unexpired runtime hold must not be cleared by a progress start')
    # Claim before changing the runtime control. Concurrent launch commands may
    # not each pass the earlier read of the same unconsumed budget.
    with budget_path.with_suffix(budget_path.suffix + '.claim').open('x', encoding='utf-8') as claim:
        claim.write(json.dumps({'selection': budget['selection'], 'started_wall_ms': now}) + '\n')
    budget.update(state='progress_started', consumed_progress_windows=1,
                  progress_started_at=datetime.fromtimestamp(now / 1000, timezone.utc).isoformat(),
                  runtime_control=str(control_path.resolve()))
    _write(budget_path, budget)
    control = {'hold': False, 'hold_after_wall_ms': cutoff, 'selection': budget['selection']}
    _write(control_path, control)
    return {'runtime_control': str(control_path.resolve()), 'selection': budget['selection'],
            'closing_cutoff': budget['closing_cutoff'], 'deadline': budget['deadline']}
