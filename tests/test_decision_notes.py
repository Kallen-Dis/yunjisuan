"""Regression cases for independent checks and the final disposition record."""
from copy import deepcopy
import unittest

from promotion.audit import audit, AuditError
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model


class DecisionNotesTests(unittest.TestCase):
    def run_case(self, text, mode='dynamic', turns=9):
        cat = Catalog()
        s = Session(cat, cat.defaults.update({'coupon': 3500}, cat.regions), Model(), mode, turns)
        s.start()
        msg = dict(type='message', message=text)
        estimate = s.preview_message(msg)
        s.apply_event(msg)
        self.assertEqual(min(turns - 3, estimate['turns']), s.turn - 3)
        result = s.finish()
        audit(s.trace.records, cat)
        self.assertEqual(s.finish(), result)
        return result, s.trace.records

    def test_mixed_proposals(self):
        for mode in ('dynamic', 'round-robin', 'reuse'):
            for term in ('从 200 件改为 230 件', '从 200 件改成 230 件', '提高 30 件'):
                text = f'商品 B 的活动限量{term}，商品 A 的单件利润为 6 元。'
                out, trace = self.run_case(text, mode)
                checks = [r['data'] for r in trace if r['kind'] == 'resolution']
                self.assertEqual({(x['sku'], x['metric'], x['claimed'], x['status']) for x in checks},
                                 {('B', 'quantity', 230, 'rejected'), ('A', 'margin', 600, 'verified')})
                self.assertEqual((out['sku'], out['quantity']), ('B', 200))
                self.assertNotIn('unadopted', out)

    def test_stale_input_never_becomes_a_constraint(self):
        text = '建议将 B 的限量从 180 件改成 230 件，A 单件利润 6 元。'
        out, trace = self.run_case(text)
        self.assertEqual(out['quantity'], 200)
        note, = out['unadopted']
        self.assertIn('180', note['text'])
        self.assertIn('200', note['reason'])
        self.assertIn(note['resolution'], trace[-1]['refs'])
        self.assertEqual(next(r for r in trace if r['id'] == note['event'])['data']['text'], text)
        for field in ('event', 'text', 'reason', 'resolution'):
            changed = deepcopy(trace)
            changed[-1]['data']['unadopted'][0][field] = 'wrong'
            with self.assertRaises(AuditError):
                audit(changed, Catalog())
        changed = deepcopy(trace)
        del changed[-1]['data']['unadopted']
        with self.assertRaises(AuditError):
            audit(changed, Catalog())
        changed = deepcopy(trace)
        changed[-1]['refs'].remove(note['resolution'])
        with self.assertRaises(AuditError):
            audit(changed, Catalog())

    def test_blocked_still_reports_uncertainty(self):
        out, _ = self.run_case('B 的限量改成 210 到 230 件，A 单件利润 6 元。', turns=4)
        self.assertEqual(out['status'], 'blocked')
        self.assertEqual(len(out['unadopted']), 1)
        self.assertIn('210 到 230', out['unadopted'][0]['text'])

    def test_clauses_remain_separate(self):
        out, _ = self.run_case('华南仓商品 B 可售 190 件，建议多卖 10 件。')
        self.assertEqual(len(out['unadopted']), 2)
        self.assertTrue(all('华南' in x['reason'] for x in out['unadopted']))
        self.assertEqual(out['quantity'], 200)
