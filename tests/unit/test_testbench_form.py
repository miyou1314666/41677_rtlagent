"""Task-specific forms preserve the existing compiler and independent expectations."""

from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from agent.models.base import Completion
from agent.run.events import Events
from agent.tools.testbench.assembly import expand_testbench_request, RECIPES, request_schema, ASSEMBLY_SYSTEM
from agent.tools.testbench.form import SYSTEM, complete_testbench_form, prepare_testbench_form
from agent.tools.testbench.evaluate import evaluate
from agent.tools.testbench.validate import validate_config
from agent.verification.selftest import TestbenchError
from agent.verification.selftest_config import generate_configured_testbench
from tests.unit.test_testbench_compact import request


ROWS = [('input','clk',1),('input','reset',1),('input','d',8),('output','q',8)]
SEMANTICS = '\nAt each rising edge of clk. Synchronous active-high reset. Reset value: 0.'


class FormTests(unittest.TestCase):
    def form(self, prompt, interface=''):
        return prepare_testbench_form(prompt_text=prompt, host_interface=interface, design_top='TopModule')

    def completed(self, reply, form):
        result = complete_testbench_form(reply, form)
        self.assertEqual(result.status, 'passed', result.summary)
        return result.evidence['request']

    def test_pipeline_is_one_numeric_field_with_exact_existing_request(self):
        old, prompt = request('register', {'stages':2}, ROWS, clock=True)
        form = self.form(prompt + SEMANTICS)
        self.assertEqual(list(form['templates']), ['register'])
        self.assertEqual(form['templates']['register']['fill'], {'stages':'integer'})
        self.assertEqual(self.completed({'stages':2}, form), old)

    def test_missing_clock_semantics_remain_required_even_for_rst_n(self):
        _, prompt = request('register', {'stages':2},
                            [('input','clk',1),('input','rst_n',1),('input','d',8),('output','q',8)],clock=False)
        form = self.form(prompt)
        fill = form['templates']['register']['fill']
        self.assertTrue({'edge','reset_mode','reset_polarity','reset_value'} <= set(fill))
        result = complete_testbench_form({'stages':2}, form)
        self.assertEqual(result.status,'unknown')
        self.assertFalse(result.retryable)

    def test_all_seven_templates_have_a_lossless_flat_path(self):
        cases = [
            ('truth_table', {'table':[0,1,3,2]}, [('input','a',2),('output','y',2)], False),
            ('binary', {'op':'sub'}, [('input','a',3),('input','b',3),('output','y',4)], False),
            ('segmented_carry', {'mode':10,'break_mask':6}, [('input','a',4),('input','b',4),('input','cin',1),('input','break_carry',1),('output','y',4),('output','cout',1)], False),
            ('qualified_priority', {'polarity':14,'order':[5,1,3,0,2,4],'inhibited':[3,2,0]}, [('input','req',6),('input','inhibit',1),('output','index',3),('output','valid',1),('output','multiple',1)], False),
            ('register', {'stages':2}, ROWS, True),
            ('counter', {'step':3,'direction':'down','low':0,'high':15,'on_limit':'saturate'}, [('input','clk',1),('input','reset',1),('input','enable',1),('output','q',4)], True),
            ('qualified_filter', {'decode':'nibble_swap','mode':'evidence_integrator'}, [('input','clk',1),('input','reset',1),('input','cmd',2),('input','data',8),('input','sample',1),('output','q',1),('output','streak',8)], True),
        ]
        self.assertEqual({row[0] for row in cases}, set(RECIPES))
        for kind, params, rows, clock in cases:
            with self.subTest(kind=kind):
                old,prompt = request(kind,params,rows,clock=clock)
                prompt += SEMANTICS if clock else ''
                form = self.form(prompt)
                self.assertIn(kind,form['templates'])
                reply = {'type':kind, **params}
                if kind == 'binary':
                    reply.update(a='a', b='b')
                if 'enable' in old['ports'] and 'enable' in form['templates'][kind]['fill']:
                    reply['enable'] = old['ports']['enable']
                new = self.completed(reply,form)
                self.assertEqual(new,old)
                before = expand_testbench_request(old,prompt_text=prompt,design_top='TopModule')
                after = expand_testbench_request(new,prompt_text=prompt,design_top='TopModule')
                self.assertEqual(before.status,'passed',before.summary)
                self.assertEqual(after.evidence['configuration'],before.evidence['configuration'])
                self.assertEqual(validate_config(after.evidence['configuration'],prompt).status,'passed')

    def test_subtraction_keeps_unresolved_operand_order(self):
        interface='module TopModule(input [2:0] left_word, input [2:0] right_word, output [3:0] result);'
        form = self.form('Subtract right_word from left_word.',interface)
        fill=form['templates']['binary']['fill']
        self.assertEqual(set(fill['a']), {'left_word','right_word'})
        self.assertEqual(set(fill['b']), {'left_word','right_word'})
        self.assertEqual(complete_testbench_form({'op':'sub'},form).status,'unknown')
        new=self.completed({'a':'left_word','b':'right_word','op':'sub'},form)
        self.assertEqual(new['ports'], {'a':'left_word','b':'right_word','y':'result'})

    def test_template_ambiguity_requires_explicit_selection(self):
        _, prompt = request('register',{'stages':1}, [('input','clk',1),('input','reset',1),('input','d',1),('output','q',1)],clock=True)
        form=self.form(prompt+SEMANTICS)
        self.assertEqual(set(form['templates']), {'register','counter'})
        self.assertEqual(complete_testbench_form({'stages':1},form).status,'unknown')
        self.assertEqual(self.completed({'type':'register','stages':1},form)['type'],'register')

    def test_named_binary_ports_do_not_decide_subtraction_direction(self):
        interface = 'module TopModule(input [2:0] a, input [2:0] b, output [3:0] y);'
        for expression, bindings in (('b - a', {'a':'b','b':'a'}),
                                     ('a - b', {'a':'a','b':'b'})):
            with self.subTest(expression=expression):
                prompt = 'Compute y = ' + expression + '.\n' + interface
                form = self.form(prompt)
                self.assertTrue({'a','b'} <= set(form['templates']['binary']['fill']))
                completed = self.completed({'op':'sub', **bindings}, form)
                expanded = expand_testbench_request(completed, prompt_text=prompt,
                                                   design_top='TopModule')
                self.assertEqual(expanded.status, 'passed')
                config = expanded.evidence['configuration']
                result = evaluate(config)
                target = next(check['expect']['ref'] for check in config['checks'])
                for row in result.evidence['trace']:
                    left = row['inputs'][bindings['a']]
                    right = row['inputs'][bindings['b']]
                    self.assertEqual(row['nets'][target], (left-right) & 15)

    def test_literal_priority_facts_need_no_repeated_numeric_response(self):
        old,prompt=request('qualified_priority', {'polarity':14,'order':[5,1,3,0,2,4],'inhibited':[3,2,0]}, [('input','req',6),('input','inhibit',1),('output','index',3),('output','valid',1),('output','multiple',1)])
        prompt += "\npolarity=6'b001110. priority order: [5,1,3,0,2,4]. ignore lanes [3,2,0]."
        form=self.form(prompt)
        self.assertEqual(form['templates']['qualified_priority']['fill'],{})
        self.assertEqual(self.completed({},form),old)
        self.assertEqual(complete_testbench_form({'order':[1,5,3,0,2,4]},form).status,'unknown')
        for value in ([1,'2'], [[1]], None):
            self.assertEqual(complete_testbench_form({'inhibited':value},form).status,'unknown')

    def test_conflicting_reset_facts_are_not_host_defaults(self):
        _,prompt=request('register',{'stages':2},ROWS,clock=True)
        form=self.form(prompt+SEMANTICS+'\nAn asynchronous reset is also specified. Active-low reset. Reset value: 1.')
        fill=form['templates']['register']['fill']
        self.assertTrue({'reset_mode','reset_polarity','reset_value'} <= set(fill))

    def test_host_fixed_fields_and_unknown_keys_cannot_be_overridden(self):
        _,prompt=request('register',{'stages':2},ROWS,clock=True)
        form=self.form(prompt+SEMANTICS)
        for extra in ({'reset_mode':'async'},{'reset_value':False},{'q':'d'}, {'stimulus':[]}, {'type':[]}, {'type':None}):
            with self.subTest(extra=extra):
                result=complete_testbench_form({'stages':2,**extra},form)
                self.assertEqual(result.status,'unknown')
                self.assertFalse(result.retryable)

    def test_shape_filter_never_reads_candidate_or_guess_unknown_interface(self):
        self.assertEqual(self.form('No explicit interface')['templates'],{})
        self.assertEqual(self.form('signed input', 'module TopModule(input signed a, output y);')['templates'],{})
        form=self.form('An arbitrary FSM', 'module TopModule(input clk, input reset, input a, input b, input c, output x, output y, output z, output w);')
        self.assertEqual(form['templates'],{})
        declined=complete_testbench_form({'type':'unsupported'},form)
        self.assertEqual(declined.evidence['request']['type'],'unsupported')

    def test_invalid_numeric_fields_still_reach_the_existing_gate(self):
        _,prompt=request('register',{'stages':2},ROWS,clock=True)
        prompt+=SEMANTICS
        for value in (2.0,False,0,17):
            form=self.form(prompt)
            completed=self.completed({'stages':value},form)
            result=expand_testbench_request(completed,prompt_text=prompt,design_top='TopModule')
            self.assertEqual(result.status,'unknown')

    def test_forms_and_completion_do_not_mutate_caller_input(self):
        _,prompt=request('register',{'stages':2},ROWS,clock=True)
        form=self.form(prompt+SEMANTICS)
        original=deepcopy(form)
        reply={'stages':2}
        self.completed(reply,form)
        self.assertEqual(reply,{'stages':2})
        self.assertEqual(form,original)
        self.assertEqual(form,self.form(prompt+SEMANTICS))

    def test_public_entry_freezes_only_one_number_through_all_existing_gates(self):
        _,prompt=request('register',{'stages':2},ROWS,clock=True)
        prompt+=SEMANTICS
        class Model:
            calls=0
            def complete(self,messages,**kwargs):
                self.calls+=1
                self.messages=messages
                return Completion('{"stages":2}','scripted-form','stop',100,6)
        model=Model()
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory)
            events=Events(root/'trace.jsonl')
            try:
                artifact=generate_configured_testbench(model,prompt=prompt,interface='',design_top='TopModule',archive=root,events=events,timeout=5,max_tokens=1024,context_chars=60000)
            finally:
                events.close()
            self.assertEqual(model.calls,1)
            self.assertEqual(artifact.method,'configured')
            for name in ('form-completion','expansion','validation','evaluation','build'):
                record=json.loads((root/f'selftest/{name}.json').read_text())
                self.assertEqual(record['status'],'passed',name)
            form=json.loads((root/'selftest/form.json').read_text())
            self.assertEqual(form['templates']['register']['fill'],{'stages':'integer'})
            static_old=len(ASSEMBLY_SYSTEM)+len(json.dumps(request_schema(),sort_keys=True,separators=(',',':')))
            static_new=len(SYSTEM)+len(json.dumps(form,sort_keys=True,separators=(',',':')))
            self.assertLess(static_new,static_old/4)
            self.assertNotIn('segmented_carry',str(model.messages))
            self.assertNotIn('candidate',model.messages[1]['content'])
            config=json.loads(artifact.config_path.read_text())
            result=evaluate(config)
            target=next(check['expect']['ref'] for check in config['checks'] if check['target_port']=='q')
            previous1=previous2=0
            for row in result.evidence['trace']:
                if row['inputs']['reset']:
                    previous1=previous2=0
                else:
                    previous1,previous2=row['inputs']['d'],previous1
                self.assertEqual(row['nets'][target],previous2)
