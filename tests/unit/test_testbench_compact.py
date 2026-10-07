"""Assembly compiler: independent numeric oracles and real validate/evaluate/build gates."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from agent.models.base import Completion
from agent.run.events import Events
from agent.tools.testbench.assembly import expand_testbench_request, request_schema
from agent.tools.testbench.validate import validate_config
from agent.tools.testbench.evaluate import evaluate
from agent.tools.testbench.build import build_testbench
from agent.verification.selftest_config import generate_configured_testbench
from agent.verification.selftest import TESTBENCH_TOP


def specification(port_rows):
    return ('Unsigned bit vectors. Test specification.\n' + '\n'.join(
        ' - %s %s (%d bits)' % row for row in port_rows) + '\nBehavior is stated by the test case.')


def request(kind, params, rows, clock=False, enable=False):
    r = {'type': kind, 'params': params, 'ports': {row[1]: row[1] for row in rows if row[1] not in ('clk','reset')}}
    if clock:
        r['clock'] = {'port':'clk','edge':'posedge','reset':'reset','polarity':'active_high','mode':'sync','value':0}
    return r, specification(rows)


def trace_outputs(c, e):
    binding = {chk['target_port']: chk['expect']['ref'] for chk in c['checks']}
    return [(row['inputs'], {p: row['nets'][n] for p,n in binding.items()}) for row in e.evidence['trace']]


class Assemblies(unittest.TestCase):
    def compile(self, r, p):
        x = expand_testbench_request(r, prompt_text=p, design_top='TopModule')
        self.assertEqual(x.status, 'passed', x.summary)
        c = x.evidence['configuration']
        v = validate_config(c, p)
        self.assertEqual(v.status, 'passed', v.evidence.get('findings'))
        e = evaluate(c)
        self.assertEqual(e.status, 'passed', e.summary)
        b = build_testbench(c, e, tb_top=TESTBENCH_TOP)
        self.assertEqual(b.status, 'passed', b.summary)
        self.assertIn('FODEX_CHECK', b.evidence['source'])
        return c, e

    def test_segmented_carries_against_stage_by_stage_integer_oracle(self):
        for mode, mask in ((10,6),(0,0),(15,15)):
            r,p = request('segmented_carry',{'mode':mode,'break_mask':mask},
                          [('input','a',4),('input','b',4),('input','cin',1),('input','break_carry',1),('output','y',4),('output','cout',1)])
            c,e = self.compile(r,p)
            for inputs, actual in trace_outputs(c,e):
                carry=inputs['cin']; y=0
                for i in range(4):
                    total=((inputs['a']>>i)&1)+(((inputs['b']^mode)>>i)&1)+carry
                    y |= (total & 1)<<i
                    carry=0 if inputs['break_carry'] and ((mask>>i)&1) else total>>1
                self.assertEqual(actual, {'y':y,'cout':carry})
            self.assertEqual(e.evidence['cycles'],256)

    def test_priority_permutation_polarity_inhibition_and_multiple_exhaustive(self):
        r,p = request('qualified_priority',{'polarity':14,'order':[5,1,3,0,2,4],'inhibited':[3,2,0]},
                        [('input','req',6),('input','inhibit',1),('output','index',3),('output','valid',1),('output','multiple',1)])
        c,e=self.compile(r,p)
        seen=set()
        for inputs,actual in trace_outputs(c,e):
            seen.add((inputs['req'],inputs['inhibit']))
            active=[i for i in r['params']['order'] if ((inputs['req']^14)>>i)&1
                    and not (inputs['inhibit'] and i in (3,2,0))]
            self.assertEqual(actual,{'index':active[0] if active else 0,'valid':int(bool(active)),'multiple':int(len(active)>=2)})
        self.assertEqual(len(seen),128)

    def test_register_chain_samples_prior_not_committed_and_holds(self):
        for stages in (1,2,4):
            r,p=request('register',{'stages':stages},[('input','clk',1),('input','reset',1),('input','d',8),('input','enable',1),('output','q',8)],clock=True)
            c,e=self.compile(r,p); values=[0]*stages
            for inputs,actual in trace_outputs(c,e):
                if inputs['reset']:values=[0]*stages
                elif inputs['enable']:values=[inputs['d']]+values[:-1]
                self.assertEqual(actual['q'],values[-1])
            states=c['components']
            self.assertNotEqual(states[0]['outputs'][0]['timing'], states[0]['outputs'][1]['timing'])

    def test_counter_wrap_hold_and_saturate_limits(self):
        for direction in ('up','down'):
            for policy in ('wrap','hold','saturate'):
                r,p=request('counter',{'step':3,'direction':direction,'low':0,'high':15,'on_limit':policy},[('input','clk',1),('input','reset',1),('input','enable',1),('output','q',4)],clock=True)
                c,e=self.compile(r,p); q=0
                for inputs,actual in trace_outputs(c,e):
                    if inputs['reset']:q=0
                    elif inputs['enable']:
                        n=q+(3 if direction=='up' else -3)
                        if 0<=n<=15:q=n
                        elif policy=='wrap':q=n%16
                        elif policy=='saturate':q=max(0,min(15,n))
                    self.assertEqual(actual['q'],q,(direction,policy,inputs))

    def test_truth_table_and_binary_all_input_combinations(self):
        r,p=request('truth_table',{'table':[2,7,12,0,11,6,8,5]},[('input','a',3),('output','y',4)])
        c,e=self.compile(r,p)
        self.assertEqual([o['y'] for _,o in trace_outputs(c,e)],r['params']['table'])
        for op in ('add','sub','and','or','xor'):
            r,p=request('binary',{'op':op},[('input','a',3),('input','b',3),('output','y',4)])
            c,e=self.compile(r,p)
            for i,o in trace_outputs(c,e):
                aa,bb=i['a'],i['b']
                expected={'add':aa+bb,'sub':aa-bb,'and':aa&bb,'or':aa|bb,'xor':aa^bb}[op]&15
                self.assertEqual(o['y'],expected)

    def test_filter_thresholds_decode_modes_commands_reset_and_long_boundary(self):
        distinct={}
        for decode in ('binary','gray_decode','gray_encode','bit_reverse','nibble_swap'):
            for mode in ('symmetric','rising_qualified','sticky_high','evidence_integrator'):
                r,p=request('qualified_filter',{'decode':decode,'mode':mode},[('input','clk',1),('input','reset',1),('input','cmd',2),('input','data',8),('input','sample',1),('output','q',1),('output','streak',8)],clock=True)
                c,e=self.compile(r,p); q=streak=limit=0; reached_255=False
                for i,o in trace_outputs(c,e):
                    value=i['data']
                    if decode=='gray_decode':
                        value=0; running=0
                        for bit in range(7,-1,-1):
                            running ^= (i['data']>>bit)&1; value |= running<<bit
                    elif decode=='gray_encode':value ^= value>>1
                    elif decode=='bit_reverse':value=sum(((value>>b)&1)<<(7-b) for b in range(8))
                    elif decode=='nibble_swap':value=((value&15)<<4)|(value>>4)
                    if i['reset']:q=streak=limit=0
                    elif i['cmd']==1:limit=value; q=streak=0
                    elif i['cmd']==3:q=i['sample'];streak=0
                    elif i['cmd']==2:
                        if mode=='rising_qualified' and not i['sample']:q=streak=0
                        elif mode=='sticky_high' and q:streak=0
                        elif i['sample']==q:streak=max(0,streak-1) if mode=='evidence_integrator' else 0
                        else:
                            streak=(streak+1)&255
                            if streak>=max(1,limit):
                                reached_255 |= limit==255
                                q=i['sample'];streak=0
                    self.assertEqual(o,{'q':q,'streak':streak},(decode,mode,i))
                self.assertTrue(reached_255, 'The long run must actually reach the threshold, not be reset/truncated')
                if decode=='binary':distinct[mode]=tuple((o['q'],o['streak']) for _,o in trace_outputs(c,e))
        self.assertEqual(len(set(distinct.values())),4,'Input vectors must distinguish all four rules')

    def test_invalid_requests_are_unknown_and_have_locators(self):
        r,p=request('register',{'stages':2},[('input','clk',1),('input','reset',1),('input','d',8),('output','q',8)],clock=True)
        mutations=[lambda x:x.pop('clock'),lambda x:x['clock'].pop('mode'),lambda x:x['params'].update(stages=True),
                   lambda x:x['clock'].update(reset='clk'),lambda x:x['ports'].update(q='d'),
                   lambda x:x.update(extra=0),lambda x:x.update(evidence='invented quote'),lambda x:x['ports'].update(d='absent')]
        for mutate in mutations:
            broken=deepcopy(r);mutate(broken)
            result=expand_testbench_request(broken,prompt_text=p,design_top='TopModule')
            self.assertEqual(result.status,'unknown');self.assertFalse(result.retryable)
            self.assertIsInstance(result.evidence['findings'][0]['path'],list)
        self.assertEqual(expand_testbench_request({'type':'unsupported','reason':'unavailable semantics'},prompt_text=p,design_top='TopModule').status,'unknown')

    def test_additional_interface_output_cannot_be_silently_omitted(self):
        r,p=request('binary',{'op':'add'},[('input','a',3),('input','b',3),('output','y',3),('output','other',1)])
        r['ports'].pop('other')
        self.assertEqual(expand_testbench_request(r,prompt_text=p,design_top='TopModule').status,'unknown')

    def test_real_public_generation_freezes_same_backend_once(self):
        r,p=request('qualified_priority',{'polarity':14,'order':[5,1,3,0,2,4],'inhibited':[3,2,0]},
                    [('input','req',6),('input','inhibit',1),('output','index',3),('output','valid',1),('output','multiple',1)])
        class Model:
            calls=0
            def complete(self,messages,**kwargs):
                self.calls+=1
                self.messages=messages
                return Completion(json.dumps(r),'scripted-assembly','stop',1500,100)
        model=Model()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);events=Events(root/'events.jsonl')
            try:
                artifact=generate_configured_testbench(model,prompt=p,interface='',design_top='TopModule',archive=root,events=events,timeout=5,max_tokens=1024,context_chars=60000)
            finally:events.close()
            self.assertEqual(model.calls,1)
            self.assertEqual(artifact.method,'configured');self.assertEqual(artifact.origin,'model')
            self.assertTrue((root/'selftest/request.json').exists())
            self.assertTrue((root/'selftest/config.json').exists())
            self.assertNotIn('component_output',str(model.messages))
            self.assertNotIn('R-VAL-',str(model.messages))
            for phase in ('validation','evaluation','build'):
                self.assertEqual(json.loads((root/f'selftest/{phase}.json').read_text())['status'],'passed')

    def test_schema_has_no_model_owned_net_graph_or_stimulus(self):
        self.assertNotIn('components',json.dumps(request_schema()))
        self.assertNotIn('stimulus',json.dumps(request_schema()))

    def test_previous_graph_request_is_refused_without_bypassing_backend(self):
        graph={'requirements':{},'model':{},'stimulus':[],'checks':{}}
        result=expand_testbench_request(graph,prompt_text='original specification',design_top='TopModule')
        self.assertEqual(result.status,'unknown')

    def test_signed_prose_interface_is_not_assumed_unsigned(self):
        r,p=request('binary',{'op':'add'},[('input','a',3),('input','b',3),('output','y',4)])
        self.assertEqual(expand_testbench_request(r,prompt_text=p+'\na is signed.',design_top='TopModule').status,'unknown')

    def test_integral_floats_are_refused_before_python_integer_operations(self):
        r,p=request('register',{'stages':2.0},[('input','clk',1),('input','reset',1),('input','d',8),('output','q',8)],clock=True)
        result=expand_testbench_request(r,prompt_text=p,design_top='TopModule')
        self.assertEqual(result.status,'unknown')
        self.assertEqual(result.evidence['findings'][0]['path'],['params','stages'])

    def test_unsupported_port_width_is_refused_before_constructing_vectors(self):
        r,p=request('binary',{'op':'add'},[('input','a',100000000),('input','b',3),('output','y',4)])
        self.assertEqual(expand_testbench_request(r,prompt_text=p,design_top='TopModule').status,'unknown')

    def test_model_cannot_override_known_literal_or_filter_modifier(self):
        r,p=request('qualified_filter',{'decode':'binary','mode':'symmetric'},[('input','clk',1),('input','reset',1),('input','cmd',2),('input','data',8),('input','sample',1),('output','q',1),('output','streak',8)],clock=True)
        p += '\nOn a matching sample decrement streak toward zero.'
        result=expand_testbench_request(r,prompt_text=p,design_top='TopModule')
        self.assertEqual(result.status,'unknown')
        self.assertEqual(result.evidence['findings'][0]['path'],['params','mode'])
        r['params']['mode']='evidence_integrator';self.compile(r,p)

    def test_inhibited_membership_is_a_set_but_priority_is_ordered(self):
        r,p=request('qualified_priority',{'polarity':14,'order':[5,1,3,0,2,4],'inhibited':[0,2,3]},
                    [('input','req',6),('input','inhibit',1),('output','index',3),('output','valid',1),('output','multiple',1)])
        p += "\npolarity=6'b001110. When inhibit=1 ignore lanes [3, 2, 0]. priority order: [5, 1, 3, 0, 2, 4]."
        self.compile(r,p)
        r['params']['inhibited']=[0,2,4]
        self.assertEqual(expand_testbench_request(r,prompt_text=p,design_top='TopModule').status,'unknown')
        r['params']['inhibited']=[3,2,0];r['params']['order']=[1,5,3,0,2,4]
        self.assertEqual(expand_testbench_request(r,prompt_text=p,design_top='TopModule').status,'unknown')
