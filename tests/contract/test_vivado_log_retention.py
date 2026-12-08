"""Retained logs must not change failure/marker decisions, even for middle errors."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.tools.vivado import flow
from agent.tools.vivado.flow import run_stage
from agent.tools.execution.base import ProcessResult


class VivadoLogRetentionTests(unittest.TestCase):
    def run_log(self,content, *, stage='simulate', **options):
        with tempfile.TemporaryDirectory() as directory:
            def execute(argv,*,cwd,log,timeout):
                log.write_text(content)
                return ProcessResult(0,False,0.1,str(log))
            record=run_stage(stage,'fake',[],Path(directory),1,execute_command=execute,
                             pass_marker='FODEX_TB_PASS',max_log_bytes=1000, **options)
            return record,Path(record['log']).read_text()

    def test_middle_fatal_cannot_be_hidden_by_head_tail_truncation(self):
        record,retained=self.run_log('head\n'+'a\n'*1000+'FATAL: middle\n'+'b\n'*1000+'FODEX_TB_PASS\n')
        self.assertFalse(record['success'])
        self.assertTrue(record['marker_found'])
        self.assertTrue(record['log_truncated'])
        self.assertNotIn('FATAL: middle',retained)
        self.assertEqual(record['first_error']['text'],'FATAL: middle')
        self.assertEqual(record['retained_byte_intervals'][0][0],0)
        self.assertLessEqual(len(retained.encode()),1000)

    def test_filesystem_cause_survives_truncation_after_another_error(self):
        diagnostic = "ERROR: [Common 17-1257] Failed to create directory '/scratch/job'."
        record, retained = self.run_log(
            'ERROR: earlier diagnostic\n' + 'a\n' * 1000 + diagnostic + '\n'
            + 'b\n' * 1000 + 'FODEX_TB_PASS\n')
        self.assertFalse(record['success'])
        self.assertNotIn(diagnostic, retained)
        self.assertEqual(record['first_error']['text'], 'ERROR: earlier diagnostic')
        self.assertEqual(record['filesystem_error']['text'], diagnostic)
        self.assertEqual(record['filesystem_error']['line'], 1002)

    def test_tcl_resource_errno_survives_middle_log_truncation(self):
        context = ('FODEX_TCL_STAGE=synthesize\n'
                   'FODEX_TCL_ERRORCODE=POSIX ENOSPC {OS message}\n'
                   'FODEX_TCL_ERRORINFO_BEGIN\nstack\nFODEX_TCL_ERRORINFO_END\n')
        record, retained = self.run_log('a\n'*1000 + context + 'b\n'*1000
                                       + 'FODEX_TB_PASS\n', stage='synthesize')
        self.assertFalse(record['success'])
        self.assertNotIn('POSIX ENOSPC', retained)
        resource = record['tcl_resource_error']
        self.assertEqual(resource['stage'], 'synthesize')
        self.assertEqual(resource['error_code'], 'ENOSPC')
        self.assertEqual(resource['line'], 1002)

    def test_middle_pass_marker_is_scanned_before_retention(self):
        record,_=self.run_log('a\n'*1000+'FODEX_TB_PASS\n'+'b\n'*1000)
        self.assertTrue(record['success'])
        self.assertTrue(record['marker_found'])

    def test_embedded_marker_is_not_a_pass_line(self):
        record,_=self.run_log('prefix FODEX_TB_PASS suffix\n')
        self.assertFalse(record['marker_found'])
        self.assertFalse(record['log_truncated'])

    def test_count_mode_preserves_first_check_separately(self):
        record,_=self.run_log('a\n'*1000+'FODEX_CHECK id=test actual=1\n'+'b\n'*1000+'FATAL: aggregate\n')
        self.assertEqual(record['first_check']['text'],'FODEX_CHECK id=test actual=1')
        self.assertFalse(record['success'])

    def test_warning_summary_counts_the_full_log_before_retention(self):
        warnings = [f'WARNING: item {index}' for index in range(250)]
        record, retained = self.run_log('\n'.join(warnings) + '\nFODEX_TB_PASS\n')
        self.assertEqual(record['warning_count'], 250)
        self.assertEqual(record['warnings'], warnings[:100])
        self.assertTrue(record['warnings_truncated'])
        self.assertTrue(record['log_truncated'])
        self.assertTrue(record['marker_found'])
        self.assertLessEqual(len(retained.encode()), 1000)

    def test_small_warning_summary_does_not_claim_truncation(self):
        record, _ = self.run_log('WARNING: one\nWARNING: two\nFODEX_TB_PASS\n')
        self.assertEqual(record['warning_count'], 2)
        self.assertEqual(record['warnings'], ['WARNING: one', 'WARNING: two'])
        self.assertFalse(record['warnings_truncated'])
        self.assertFalse(record['log_truncated'])

    def test_console_handoff_contains_only_the_retained_window(self):
        record, retained = self.run_log(
            'a\n' * 1000 + 'FATAL: middle\n' + 'b\n' * 1000,
            retain_content=True)
        self.assertEqual(record['_console_content'], retained)
        self.assertLessEqual(len(record['_console_content'].encode()), 1000)
        self.assertNotIn('FATAL: middle', record['_console_content'])
        self.assertFalse(record['success'])

    def test_flow_reuses_console_handoff_without_losing_full_log_verdict(self):
        for budget in (None, 1000):
            with self.subTest(max_log_bytes=budget), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                rtl, tb = root / 'design.v', root / 'tb.sv'
                rtl.write_text('module design; endmodule\n')
                tb.write_text('module tb; endmodule\n')
                reads = []
                read_text = Path.read_text

                def count_reads(path, *args, **kwargs):
                    if path.name.endswith('.console.log'):
                        reads.append(path.name)
                    return read_text(path, *args, **kwargs)

                def execute(argv, *, cwd, log, timeout):
                    if log.name == 'preflight.console.log':
                        content = ('FODEX_VERSION=2026.1\n' + 'a\n' * 1000
                                   + 'FODEX_PREFLIGHT_PASS\n' + 'b\n' * 1000)
                    else:
                        content = 'a\n' * 1000 + 'FATAL: compile cause\n' + 'b\n' * 1000
                    log.write_text(content)
                    return ProcessResult(0, False, 0.1, str(log))

                with patch.object(flow, 'discover_tools', return_value={
                        'vivado': 'fake-vivado', 'xvlog': 'fake-xvlog'}), \
                        patch.object(Path, 'read_text', count_reads):
                    report = flow.run_flow(
                        rtl=[rtl], testbench=[tb], top='design', tb_top='tb',
                        part='test_part', required_version='2026.1',
                        use_environment=False, scratch=root / 'scratch',
                        executor=execute, max_log_bytes=budget)
                self.assertEqual(reads, ['preflight.console.log', 'compile.console.log'])
                self.assertEqual(report['vivado_version'], '2026.1')
                self.assertTrue(report['stages'][0]['success'])
                self.assertFalse(report['success'])
                self.assertEqual(report['current_stage'], 'compile')
                self.assertEqual(len(report['stages']), 2)
                self.assertTrue(all('_console_content' not in stage for stage in report['stages']))
                self.assertNotIn('_console_content', Path(report['result_file']).read_text())
                if budget is not None:
                    self.assertTrue(report['stages'][0]['marker_found'])
                    self.assertEqual(report['stages'][1]['first_error']['text'], 'FATAL: compile cause')
