from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
from pathlib import Path
import tempfile
import unittest
import progress_budget


class ProgressBudgetTests(unittest.TestCase):
    def setUp(self):
        self.scope = tempfile.TemporaryDirectory()
        self.addCleanup(self.scope.cleanup)
        self.root = Path(self.scope.name)
        self.runtime = self.root / 'actual-runtime'
        self.runtime.mkdir()
        self.path = self.root / 'selected.json'
        self.start = 1800000000000
        stamp = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()
        self.budget = {'selection': 'selected-one', 'actual_start': stamp(self.start),
                       'closing_cutoff': stamp(self.start + 420000), 'deadline': stamp(self.start + 720000),
                       'inclusive_seconds': 720, 'attempt_limit': 1, 'game_seconds_limit': 1800,
                       'state': 'starting', 'source_sha256': 'c' * 64}
        self.write()

    def write(self):
        self.path.write_text(json.dumps(self.budget))

    def begin(self, **options):
        return progress_budget.begin(self.runtime, self.path, 1800, 'c' * 64,
                                     wall_ms=options.get('wall_ms', self.start + 10000))

    def test_control_is_bound_to_actual_runtime_and_old_expired_hold_is_replaced(self):
        control = self.runtime / 'sanctum-control.json'
        control.write_text(json.dumps({'hold': True, 'hold_after_wall_ms': self.start - 1}))
        result = self.begin()
        self.assertEqual(Path(result['runtime_control']), control.resolve())
        self.assertFalse(json.loads(control.read_text())['hold'])
        self.assertFalse((self.root / 'sanctum-control.json').exists())

    def test_cutoff_refuses_before_any_control_or_claim_write(self):
        with self.assertRaises(ValueError):
            self.begin(wall_ms=self.start + 420000)
        self.assertFalse((self.runtime / 'sanctum-control.json').exists())
        self.assertFalse(self.path.with_suffix('.json.claim').exists())

    def test_unexpired_hold_is_preserved(self):
        control = self.runtime / 'sanctum-control.json'
        control.write_text('{"hold":true}')
        with self.assertRaises(ValueError):
            self.begin()
        self.assertEqual(control.read_text(), '{"hold":true}')

    def test_consumed_budget_cannot_start_again(self):
        self.begin()
        with self.assertRaises(ValueError):
            self.begin()

    def test_concurrent_commands_claim_only_one_window(self):
        def attempt(_):
            try:
                self.begin()
                return True
            except (ValueError, FileExistsError):
                return False
        with ThreadPoolExecutor(max_workers=2) as workers:
            self.assertEqual(sum(workers.map(attempt, range(2))), 1)

    def test_source_change_is_refused(self):
        self.budget['source_sha256'] = 'd' * 64
        self.write()
        with self.assertRaises(ValueError):
            self.begin()

    def test_closing_allowance_is_required(self):
        self.budget['deadline'] = self.budget['closing_cutoff']
        self.write()
        with self.assertRaises(ValueError):
            self.begin()

    def test_game_time_cannot_exceed_selection(self):
        self.budget['game_seconds_limit'] = 300
        self.write()
        with self.assertRaises(ValueError):
            self.begin()


if __name__ == '__main__':
    unittest.main()
