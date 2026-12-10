import unittest
from naxxramas import parse_instance,audit_bindings,ENCOUNTERS

class SavedProgressTests(unittest.TestCase):
    def fixture(self):
        states=['0']*15;states[6]='3';data='N A X '+' '.join(states)+' 0 1 '
        return [[str(i+3),'Player'+chr(65+i),str(i+4),'1','1','533','0',data if i<9 else data.rstrip()] for i in range(10)]
    def audit(self,rows):return audit_bindings(rows,[r[1] for r in self.fixture()],{r[1]:int(r[2]) for r in self.fixture()})
    def test_native_anub_checkpoint_survives_sql_output_trailing_whitespace(self):
        result=self.audit(self.fixture())
        self.assertEqual((result['completed'],result['next'],result['bound_instance']),(1,'faerlina',1))
        self.assertTrue(result['encounters']['anubrekhan']['done'])
    def test_all_fifteen_bosses_are_required_for_completion(self):
        result=parse_instance('N A X '+' '.join(['3']*15)+' 0 0')
        self.assertEqual(len(result),15);self.assertTrue(all(r['done'] for r in result.values()))
        self.assertEqual(len(result['horsemen']['entries']),4)
    def test_invalid_header_layout_and_states_are_rejected(self):
        for value in ('NAX '+'0 '*15,'N A X '+'0 '*14,'N A X '+'0 '*14+'99','N A X '+'0 '*14+'unknown'):
            with self.subTest(value=value),self.assertRaises(ValueError):parse_instance(value)
    def test_wrong_account_instance_map_difficulty_or_permanence_is_rejected(self):
        for field,value in ((2,'999'),(3,'2'),(4,'0'),(5,'615'),(6,'1')):
            rows=self.fixture();rows[0][field]=value
            with self.subTest(field=field),self.assertRaises(RuntimeError):self.audit(rows)
    def test_missing_duplicate_or_conflicting_binding_is_rejected(self):
        for change in ('missing','duplicate','save'):
            rows=self.fixture()
            if change=='missing':rows.pop()
            elif change=='duplicate':rows[-1]=rows[0]
            else:rows[0][7]='N A X '+'0 '*15
            with self.subTest(change=change),self.assertRaises(RuntimeError):self.audit(rows)

if __name__=='__main__':unittest.main()
