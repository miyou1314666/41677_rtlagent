"""Software contract for T05; simulator-dependent acceptance is integration scope."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest

from agent.tools.testbench.build import build_testbench
from agent.tools.testbench.evaluate import evaluate
from agent.tools.types import ToolResult
from agent.verification.selftest import parse_testbench

ROOT = Path(__file__).resolve().parents[2]
CONFIGS = ROOT / 'tests/fixtures/testbench_config/positive'


def config(key):
    return json.loads(next(CONFIGS.glob(key+'_*.json')).read_text())


def build(value):
    return build_testbench(value, evaluate(value), tb_top='tb_fodex')


class TestbenchBuildTests(unittest.TestCase):
    def test_six_examples_preserve_existing_testbench_invariants(self):
        for key in ('ex1','ex2','ex3','ex4','ex5','ex6'):
            with self.subTest(key=key):
                value = config(key)
                result = build(value)
                self.assertEqual(result.status,'passed',result.summary)
                requirements = [{"id":r['id'],"requirement":r['text'],
                                 "checks":[c['id'] for c in value['checks'] if c['requirement_id']==r['id']]}
                                for r in value['requirements'] if r['evidence_kind']=='runtime_check']
                source,_ = parse_testbench(json.dumps({'requirements':requirements,'testbench':result.evidence['source']}),design_top='TopModule')
                self.assertEqual(result.evidence['sha256'],hashlib.sha256(source.encode()).hexdigest())
                self.assertNotIn('assert property',source)
                self.assertNotIn('task ',source)

    def test_unknown_reference_never_produces_source(self):
        result = build_testbench(config('ex1'),ToolResult('unknown','unproven'),tb_top='tb_fodex')
        self.assertEqual(result.status,'unknown')
        self.assertNotIn('source',result.evidence)

    def test_unknown_stability_gate_is_not_silently_skipped(self):
        value = json.loads((CONFIGS/'t05_properties/config.json').read_text())
        value['checks'] = [c for c in value['checks'] if c['id']=='stable']
        value['checks'][0]['while'] = {'op':'flag','net':'n_req'}
        value['stimulus']['schedule'][0]['assign']['s_req']['values'][3] = 'x'
        evaluated = evaluate(value)
        self.assertEqual(evaluated.status, 'passed', evaluated.summary)
        result = build_testbench(value, evaluated, tb_top='tb_fodex')
        self.assertEqual(result.status, 'unknown')
        self.assertIn('stability gate contains X', result.summary)

    def test_configuration_mutation_invalidates_evaluation(self):
        value = config('ex1')
        evaluated = evaluate(value)
        value['checks'][0]['id'] = 'edited'
        result = build_testbench(value,evaluated,tb_top='tb_fodex')
        self.assertEqual(result.status,'unknown')
        self.assertEqual(result.evidence['findings'][0]['error_code'],'build_defect:config_identity')

    def test_generation_does_not_mutate_config_or_reference(self):
        value = config('ex4'); evaluated = evaluate(value)
        before = deepcopy((value,evaluated.evidence))
        build_testbench(value,evaluated,tb_top='tb_fodex')
        self.assertEqual((value,evaluated.evidence),before)

    def test_source_budget_is_a_build_problem(self):
        value=config('ex2'); value['budgets']['max_source_chars']=1000
        result=build(value)
        self.assertEqual(result.status,'unknown')
        self.assertEqual(result.evidence['findings'][0]['error_code'],'budget_exceeded:max_source_chars')
        self.assertFalse(result.retryable)

    def test_sequence_without_observable_binding_is_not_an_empty_assertion(self):
        value=config('ex3')
        value['checks']=[{'id':'sequence','requirement_id':'R1','kind':'sequence_next',
                         'start_event':{'op':'true'},'test_net':'n_q','num_cks':1,
                         'overlapping':True,'when':{'at_cycle':0},'latency_cycles':0,
                         'in_flight_cycles':1,'on_fail':'fatal','message':'test'}]
        result=build(value)
        self.assertEqual(result.status,'unknown')
        self.assertIn('observable',result.summary)

    def test_final_value_occurs_after_drain(self):
        value=config('ex4')
        check=next(c for c in value['checks'] if c['id']=='chk_final_count')
        check.update(kind='final_value',target_kind='port',target='count',expect={'kind':'literal','value':3})
        for key in ('target_port','when','latency_cycles','in_flight_cycles'):check.pop(key,None)
        result=build(value)
        self.assertEqual(result.status,'passed',result.summary)
        plan=next(p for p in result.evidence['check_plans'] if p['check_id']==check['id'])
        self.assertEqual(plan['sample_cycles'],[19])

    def test_mandatory_event_that_never_occurs_is_uncovered_not_a_dut_failure(self):
        value=config('ex1'); value['checks']=value['checks'][:1]
        value['checks'][0]['when']={'on_event':{'op':'false'}}
        result=build(value)
        self.assertEqual(result.status,'unknown')
        self.assertTrue(result.evidence['findings'][0]['error_code'].startswith('requirement_uncovered:'))

    def test_delayed_value_stays_at_source_cycle(self):
        value=config('ex2')
        value['checks']=value['checks'][:1]
        value['checks'][0]['latency_cycles']=1
        value['requirements']=[r for r in value['requirements'] if r['id']==value['checks'][0]['requirement_id']]
        result=build(value)
        self.assertEqual(result.status,'passed',result.summary)
        source=result.evidence['source']
        # The independent ex2 stimulus/trace sets source c1 q1 to 0xA2.
        self.assertIn('cycle=1 compare_cycle=2',source)
        self.assertIn("8'ha2",source)


if __name__=='__main__':
    unittest.main()
