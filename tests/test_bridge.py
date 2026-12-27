import unittest
import json
from unittest.mock import patch
from engine.bridge import ROOT, verify, screen

class TestBridge(unittest.TestCase):
    def setUp(self):
        self.direct,self.seg,self.rent=json.loads((ROOT/'data/bridge_evidence.json').read_text())

    def test_amounts(self):
        self.assertEqual(verify(14269,9912,self.direct),('direct',0))
        self.assertEqual(verify(30805,25586,self.seg),('eliminations',1270))
        self.assertEqual(verify(4919,3341,self.rent),('rental',2))

    def test_inconsistent_or_unsupported(self):
        for change in [dict(after=2963),dict(disposed=6488),dict(unit='USD'),dict(source=''),
                       dict(inter_after=[2191,533,156,14,0,68])]:
            self.assertIsNone(verify(30805,25586,self.seg|change))
        for change in [dict(explicit_note=False),dict(support=''),dict(after=[1068,1064,1065]),
                       dict(services_after=144)]:
            self.assertIsNone(verify(4919,3341,self.rent|change))
        self.assertIsNone(verify(14269,9913,self.direct))

    def test_scope(self):
        v=self.seg
        row=['2023-12-31','','',16,17,16,30805,25586,v['old'],v['new'],v['start'],v['end']]
        with patch('engine.bridge.candidates',return_value=[(1,'TEST',v['new'],v['as_of'],'2025-09-30','',row)]):
            for ev in [[],[v,v],[v|dict(as_of='2025-11-01')],[v|dict(old='wrong')],[v|dict(start='2023-01-01')]]:
                self.assertFalse(next(screen(None,ev))['method'])
            self.assertEqual(next(screen(None,[v]))['method'],'eliminations')
            row[3]=14.99
            self.assertFalse(next(screen(None,[v]))['method'])
