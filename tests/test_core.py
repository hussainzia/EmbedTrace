import unittest
from embedtrace.core import *
from embedtrace.benchmark import evaluate

class TestRecorder(unittest.TestCase):
    def test_uart(self):
        for byte in range(256):
            frame=[0]+[(byte>>i)&1 for i in range(8)]+[1]
            self.assertEqual(uart_receive(frame),(byte,False))
            frame[-1]=0
            self.assertEqual(uart_receive(frame),(byte,True))
    def test_buffer(self):
        trace,event=scenario('power_dip',42)
        captured=triggered(iter(trace))
        self.assertEqual(len(captured),64)
        self.assertEqual(captured[0].tick,event-24)
        self.assertEqual(captured[-1].tick,event+39)
    def test_budget_and_determinism(self):
        for cause in CAUSES:
            trace,_=scenario(cause,42)
            self.assertEqual(trace,scenario(cause,42)[0])
            self.assertEqual(len(periodic(trace)),64)
            self.assertLessEqual(len(triggered(iter(trace))),64)
    def test_diagnosis(self):
        for cause in CAUSES:
            for seed in range(10):
                trace,_=scenario(cause,seed)
                expected='healthy_or_unobserved' if cause=='healthy' else cause
                self.assertEqual(diagnose(triggered(trace))[0],expected)
    def test_sparse_not_stall(self):
        rows=[Sample(0,3400,0,0),Sample(8,3400,0,0),Sample(16,3400,0,RESET)]
        self.assertEqual(diagnose(rows)[0],'unknown_reset')
    def test_short_and_no_trigger(self):
        self.assertEqual(triggered([]),[])
        rows=[Sample(i,3400,0,0) for i in range(100)]
        self.assertEqual(len(triggered(rows)),25)
    def test_missing_trigger(self):
        _,summary=evaluate(10,miss_every=5)
        self.assertAlmostEqual(summary[2]['fault_recall'],0.8)
    def test_benchmark(self):
        rec,summary=evaluate(4)
        self.assertEqual(len(rec),128)
        self.assertEqual(summary[2]['fault_recall'],1)
        self.assertEqual(summary[2]['max_samples'],64)

if __name__=='__main__': unittest.main()
