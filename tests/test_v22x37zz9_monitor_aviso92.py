"""decisão registrada: alerta de RAM do monitor 85 -> 92 (so aviso)."""
import os
import unittest
from unittest import mock

import scripts.aceite_5_monitor as M

K = dict(process_rss_mb=1.0, process_cpu=1.0, token_status='ok')


class T(unittest.TestCase):
    def test_padrao_92(self):
        with mock.patch.dict(os.environ):
            os.environ.pop('ODT_RAM_AVISO_PCT', None)
            self.assertEqual(M.ram_aviso_pct_padrao(), 92.0)
            self.assertEqual(M.evaluate_alerts(machine_ram_pct=90.0, **K), [])
            self.assertEqual(M.evaluate_alerts(machine_ram_pct=92.5, **K),
                             ['machine_ram_high'])

    def test_env_e_invalido(self):
        with mock.patch.dict(os.environ, {'ODT_RAM_AVISO_PCT': '88'}):
            self.assertEqual(M.ram_aviso_pct_padrao(), 88.0)
        for bad in ('x', '0', '150'):
            with mock.patch.dict(os.environ, {'ODT_RAM_AVISO_PCT': bad}):
                self.assertEqual(M.ram_aviso_pct_padrao(), 92.0)

    def test_explicito_vence(self):
        self.assertEqual(M.evaluate_alerts(machine_ram_pct=86.0,
                                           machine_ram_alert_pct=85.0, **K),
                         ['machine_ram_high'])


if __name__ == '__main__':
    unittest.main()
