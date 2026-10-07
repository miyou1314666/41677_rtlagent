"""Independent T04 review probes, with small hand-derived counterexamples."""

from copy import deepcopy
import json
from pathlib import Path
import unittest

from agent.tools.testbench.evaluate import evaluate
from tests.unit import test_testbench_evaluate_closeout as fixtures


class T04ReviewTests(unittest.TestCase):
    def test_uniform_random_drives_bits_above_bit_30(self):
        config = fixtures._stim_config([{'cycles': 1, 'assign': {
            's_d': {'kind': 'random', 'seed': 0, 'distribution': 'uniform'}}}], width=80)
        # Three successive LCG states for seed zero, high 31-bit draws packed
        # low chunk first: 167951807, 218396424, 1299921937.
        self.assertEqual(evaluate(config).evidence['trace'][0]['inputs']['d'],
                         0xcf0446823b840a02bdbf)

    def test_unknown_direction_selector_does_not_assume_up(self):
        config = fixtures._counter_config(1)
        config['components'][0]['inputs']['direction_sel'] = 'n_direction'
        config['interface']['ports'].append({'name': 'direction', 'direction': 'input',
                                            'width': 1, 'signed': False})
        config['nets'].append({'id': 'n_direction', 'width': 1, 'signed': False,
                              'driver': {'kind': 'port_input', 'port': 'direction'}})
        self.assertEqual(evaluate(config).evidence['trace'][0]['nets']['n_q'], 'x')

    def test_closed_loop_patterns_apply_only_to_their_schedule_entry(self):
        config = fixtures.StimulusNetTests()._config()
        config['constants'] = [{'id': 'c_one', 'value': 1, 'width': 8, 'signed': False}]
        config['stimulus']['schedule'] = [
            {'cycles': 1, 'assign': {'s_d': {'kind': 'const', 'value': 9}}},
            {'cycles': 2, 'assign': {'s_d': {'kind': 'net', 'ref': 'n_cnt'}}},
            {'cycles': 1, 'assign': {'s_d': {'kind': 'hold'}}},
            {'cycles': 1, 'assign': {'s_d': {'kind': 'const', 'value': 4}}},
        ]
        result = evaluate(config)
        self.assertEqual([r['inputs']['d'] for r in result.evidence['trace']], [9, 1, 2, 2, 4])
        self.assertEqual(result.status, 'passed', result.summary)

    def test_unknown_higher_priority_fsm_transition_cannot_choose_lower_true(self):
        config = fixtures.FsmTests()._config(flag_value='x')
        config['components'][0]['params']['transitions'] = [
            {'from': '*', 'to': 's1', 'priority': 1, 'when': {'op': 'flag', 'net': 'n_flag'}},
            {'from': '*', 'to': 's2', 'priority': 2, 'when': {'op': 'true'}},
        ]
        result = evaluate(config)
        self.assertEqual(result.evidence['trace'][0]['nets']['n_state'], 'x')
        self.assertEqual(result.evidence['trace'][0]['nets']['n_leave1'], 'x')

    def test_fsm_state_export_honors_explicit_prior_timing(self):
        config = fixtures.FsmTests()._config()
        config['components'][0]['outputs'][0]['timing'] = 'prior'
        result = evaluate(config)
        self.assertEqual(result.evidence['trace'][0]['nets']['n_state'], 0)

    def test_disabled_memory_write_with_unknown_address_does_not_poison_storage(self):
        config = fixtures.MemoryTests()._config(read_latency=1)
        config['stimulus']['schedule'][1]['assign']['s_wa']['value'] = 'x'
        result = evaluate(config)
        self.assertEqual(result.evidence['trace'][1]['nets']['n_q'], 0xAB)

    def test_out_of_range_memory_collision_is_reported_without_index_error(self):
        config = fixtures.MemoryTests()._config(read_latency=1)
        config['components'][0]['params']['depth'] = 2
        result = evaluate(config)
        self.assertEqual(result.evidence['trace'][2]['nets']['n_q'], 'x')

    def test_initial_reset_defines_unknown_register_before_schedule_zero(self):
        config = fixtures._reg_config([])
        config['components'][0]['initial'] = 'x'
        config['constants'] = [{'id': 'c_disabled', 'value': 0, 'width': 1, 'signed': False}]
        config['nets'].append({'id': 'n_disabled', 'width': 1, 'signed': False,
                              'driver': {'kind': 'const', 'constant': 'c_disabled'}})
        config['components'][0]['inputs']['enable'] = 'n_disabled'
        config['stimulus']['schedule'] = [{'cycles': 1, 'assign': {
            's_d': {'kind': 'const', 'value': 99}, 's_en': {'kind': 'const', 'value': 0}}}]
        result = evaluate(config)
        self.assertEqual(result.evidence['trace'][0]['nets']['n_q'], 0)

    def test_mixed_delayed_and_undelayed_bindings_do_not_bind_by_list_order(self):
        root = Path(__file__).resolve().parents[2]
        config = json.loads(next((root / 'tests/fixtures/testbench_config/positive').glob('ex2_*.json')).read_text())
        original = config['checks'][0]
        delayed = deepcopy(original)
        delayed['id'] = 'delayed_alias'
        delayed['latency_cycles'] = 1
        config['checks'].append(delayed)
        self.assertNotIn('q1', evaluate(config).evidence['port_bindings'])

    def test_timer_zero_length_stop_clears_busy_immediately(self):
        config = fixtures.TimerTests()._config(reload_value=0, on_done='stop')
        result = evaluate(config)
        self.assertEqual(result.evidence['trace'][0]['nets']['n_b'], 0)

    def test_timer_up_mode_reload_starts_again_from_zero(self):
        config = fixtures.TimerTests()._config(reload_value=3)
        config['components'][0]['params']['mode'] = 'up'
        result = evaluate(config)
        self.assertEqual([r['nets']['n_v'] for r in result.evidence['trace']], [0, 1, 2, 3, 0, 1, 2, 3])

    def test_timer_completion_does_not_wrap_on_step_overshoot(self):
        config = fixtures.TimerTests()._config(reload_value=3, on_done='stop')
        config['components'][0]['params']['step'] = 5
        result = evaluate(config)
        self.assertEqual(result.evidence['trace'][1]['nets']['n_v'], 0)

    def test_timer_count_priority_alias_and_finite_done_pulse(self):
        config = fixtures.TimerTests()._config(reload_value=1, on_done='hold', pulse=2)
        config['components'][0]['priority'] = ['reset', 'start', 'pause', 'count', 'hold']
        result = evaluate(config)
        self.assertEqual([r['nets']['n_d'] for r in result.evidence['trace']], [0, 1, 1, 0, 0, 0, 0, 0])

    def test_drain_holds_inputs_but_advances_model_state(self):
        config = fixtures.StimulusNetTests()._config()
        config['constants'] = [{'id': 'c_one', 'value': 1, 'width': 8, 'signed': False}]
        config['stimulus']['schedule'] = [{'cycles': 1, 'assign': {'s_d': {'kind': 'const', 'value': 9}}}]
        config['stimulus']['drain_cycles'] = 2
        result = evaluate(config)
        self.assertEqual(result.evidence['cycles'], 1)
        self.assertEqual([r['nets']['n_cnt'] for r in result.evidence['drain_trace']], [2, 3])
        self.assertEqual([r['inputs']['d'] for r in result.evidence['drain_trace']], [9, 9])

    def test_sparse_memory_does_not_enumerate_declared_depth(self):
        config = fixtures.MemoryTests()._config(read_latency=1)
        config['components'][0]['params']['depth'] = 100_000_000
        self.assertEqual(evaluate(config).evidence['trace'][1]['nets']['n_q'], 0xAB)

    def test_register_unknown_enable_does_not_optimistically_hold(self):
        config = fixtures._reg_config([])
        config['components'][0]['inputs']['enable'] = 'n_enable'
        config['interface']['ports'].append({'name':'en','direction':'input','width':1,'signed':False})
        config['nets'].append({'id':'n_enable','width':1,'signed':False,'driver':{'kind':'port_input','port':'en'}})
        self.assertEqual(evaluate(config).evidence['trace'][0]['nets']['n_q'], 'x')

    def test_fsm_transition_pulse_clears_on_a_following_hold(self):
        config = fixtures.FsmTests()._config()
        config['stimulus']['schedule'] = config['stimulus']['schedule'][:2]
        config['stimulus']['schedule'].append({'cycles':1,'assign':config['stimulus']['schedule'][1]['assign']})
        result=evaluate(config)
        self.assertEqual([row['nets']['n_enter2'] for row in result.evidence['trace']], [0, 1, 0])

    def test_signed_literal_compares_as_a_port_width_bit_pattern(self):
        config=fixtures._reg_config([])
        config['interface']['ports'].append({'name':'q','direction':'output','width':8,'signed':True})
        config['stimulus']['schedule']=[{'cycles':1,'assign':{'s_d':{'kind':'const','value':255}}}]
        config['checks']=[{'id':'binding','kind':'output_equals','target_port':'q',
                          'expect':{'kind':'net','ref':'n_q'},'when':{'every_cycle':True},'latency_cycles':0},
                         {'id':'signed_literal','kind':'output_equals','target_port':'q',
                          'expect':{'kind':'literal','value':-1},'when':{'at_cycle':0},'latency_cycles':0}]
        result=evaluate(config)
        self.assertEqual(result.status,'passed',result.summary)

    def test_timer_reload_trigger_is_ordered_and_restarts(self):
        config = fixtures.TimerTests()._config(reload_value=3)
        config['components'][0]['inputs']['reload_trigger'] = 'n_pause'
        config['components'][0]['priority'] = ['reset', 'load', 'start', 'pause', 'tick', 'hold']
        config['stimulus']['schedule'] = [
            {'cycles': 1, 'assign': {'s_start': {'kind': 'const', 'value': 1}, 's_pause': {'kind': 'const', 'value': 0}}},
            {'cycles': 1, 'assign': {'s_start': {'kind': 'const', 'value': 0}, 's_pause': {'kind': 'const', 'value': 0}}},
            {'cycles': 1, 'assign': {'s_start': {'kind': 'const', 'value': 0}, 's_pause': {'kind': 'const', 'value': 1}}},
        ]
        self.assertEqual([r['nets']['n_v'] for r in evaluate(config).evidence['trace']], [3, 2, 3])

    def test_queue_delayed_enqueue_captures_data_and_reset_flushes_pending(self):
        root = Path(__file__).resolve().parents[2]
        config = json.loads(next((root / 'tests/fixtures/testbench_config/positive').glob('ex4_*.json')).read_text())
        config['checks'] = []
        config['components'][-1]['params']['enq_latency'] = 1
        config['stimulus']['schedule'] = [
            {'cycles': 1, 'assign': {'s_cmd': {'kind': 'const', 'value': 2}, 's_data': {'kind': 'const', 'value': 11}}},
            {'cycles': 1, 'assign': {'s_cmd': {'kind': 'const', 'value': 0}, 's_data': {'kind': 'const', 'value': 22}}},
            {'cycles': 1, 'assign': {'s_cmd': {'kind': 'const', 'value': 3}, 's_data': {'kind': 'const', 'value': 33}}},
        ]
        result = evaluate(config)
        self.assertEqual(result.status, 'passed', result.summary)
        self.assertEqual([r['nets']['n_count'] for r in result.evidence['trace']], [0, 1, 0])
        self.assertEqual(result.evidence['trace'][2]['states']['u_queue']['dout'], 11)
        config['stimulus']['reset_pulses'] = [{'at_cycle': 1, 'cycles': 1}]
        self.assertEqual([r['nets']['n_count'] for r in evaluate(config).evidence['trace']], [0, 0, 0])


if __name__ == '__main__':
    unittest.main()
