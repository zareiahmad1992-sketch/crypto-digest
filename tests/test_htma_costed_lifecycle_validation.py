import unittest
from htma_costed_lifecycle_validation import summarize, funding_cost_r

class CostedLifecycleTests(unittest.TestCase):
    def test_open_positions_excluded_from_closed_performance(self):
        rows=[
            {"net_r":1.0,"gross_r":1.2,"tp1":True,"tp2":False,"tp3":False,"direction":"LONG"},
            {"net_r":None,"gross_r":None,"tp1":False,"tp2":False,"tp3":False,"direction":"SHORT"},
        ]
        m=summarize(rows)
        self.assertEqual(m["trades"],2)
        self.assertEqual(m["closed"],1)
        self.assertEqual(m["open_at_window_end"],1)
        self.assertEqual(m["net_r"],1.0)

    def test_funding_sign_is_side_aware(self):
        events=[{"time":200,"rate":0.001},{"time":300,"rate":-0.0005}]
        self.assertAlmostEqual(funding_cost_r(events,100,300,"LONG",100,2),0.025)
        self.assertAlmostEqual(funding_cost_r(events,100,300,"SHORT",100,2),-0.025)

    def test_funding_excludes_entry_and_after_exit(self):
        events=[{"time":100,"rate":0.01},{"time":200,"rate":0.001},{"time":301,"rate":0.02}]
        self.assertAlmostEqual(funding_cost_r(events,100,300,"LONG",100,2),0.05)

if __name__=="__main__": unittest.main()
