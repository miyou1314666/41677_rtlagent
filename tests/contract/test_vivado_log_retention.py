"""Retained logs must not change failure/marker decisions, even for middle errors."""
from pathlib import Path
import tempfile
import unittest

from agent.tools.vivado.flow import run_stage
from agent.tools.execution.base import ProcessResult


class VivadoLogRetentionTests(unittest.TestCase):
    def run_log(self,content):
        with tempfile.TemporaryDirectory() as directory:
            def execute(argv,*,cwd,log,timeout):
                log.write_text(content)
                return ProcessResult(0,False,0.1,str(log))
            record=run_stage('simulate','fake',[],Path(directory),1,execute_command=execute,
                             pass_marker='FODEX_TB_PASS',max_log_bytes=1000)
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
