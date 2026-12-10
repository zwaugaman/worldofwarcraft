import unittest
from supply_policy import refill_delta


class SupplyPolicyTests(unittest.TestCase):
    def test_single_existing_tool_never_emits_zero_quantity_request(self):self.assertEqual(refill_delta(1,1),0)
    def test_surplus_does_not_emit_removal(self):self.assertEqual(refill_delta(2,1),0)
    def test_missing_reagent_restores_declared_stock(self):self.assertEqual(refill_delta(0,40),40)
    def test_low_food_uses_only_observed_deficit(self):self.assertEqual(refill_delta(9,40),31)
    def test_sufficient_supply_does_not_mutate(self):self.assertEqual(refill_delta(10,40),0)
    def test_unknown_quantity_fails_before_mutation(self):
        with self.assertRaises(ValueError):refill_delta(None,40)


if __name__=='__main__':unittest.main()
