"""Entrypoint de CARGA: sem POST, sem relancamento, so DEMO dry-dispatch."""
import re
import unittest
from pathlib import Path

SRC = (Path(__file__).resolve().parent.parent / 'scripts'
       / 'evidencia_harness' / 'carga_flag_runner.ps1').read_text(
    encoding='utf-8')


class T(unittest.TestCase):
    def test_sempre_dry_dispatch(self):
        self.assertIn("'--dry-dispatch'", SRC)

    def test_sem_post_nem_controlador_nem_relancamento(self):
        for k in ('controlador-ensaio1', 'supervisor_producao',
                  'ensaio1-evidencia', 'Etapa', 'MaxAttempts',
                  'Stop-Process', 'taskkill', '-Force -Id'):
            self.assertNotIn(k, SRC)

    def test_flag_exclusiva_so_por_env(self):
        self.assertIn("ValidateSet('PRE_TREINO','GRAFICO','NUMERICO')", SRC)
        self.assertNotIn('_PERFIL_ENV_FIXA', SRC)
        self.assertEqual(len(re.findall(
            r"SetEnvironmentVariable\(\$flagEnv,'1'", SRC)), 1)

    def test_guard_95_92_e_credenciais_so_por_env(self):
        self.assertIn('[double]$AvisoPct = 92', SRC)
        self.assertIn('[double]$GuardPct = 95', SRC)
        self.assertIn('ram_guard_amostrador.ps1', SRC)
        self.assertNotRegex(SRC, r"ODT_CFG_PIN\s*=\s*'")
        self.assertIn('CONFIG_AUSENTE', SRC)

    def test_um_motor_por_vez(self):
        self.assertIn('OUTRO_MOTOR_ATIVO', SRC)

    def test_exitcode_lido_apos_handle_e_waitforexit(self):
        i_h = SRC.index('$null=$p.Handle')
        i_w = SRC.index('$p.WaitForExit();$p.Refresh()')
        i_c = SRC.index('$codigo=$p.ExitCode')
        i_s = SRC.index('Start-Process')
        self.assertTrue(i_s < i_h < i_w < i_c)
        self.assertIn('sem_exitcode', SRC)


if __name__ == '__main__':
    unittest.main()
