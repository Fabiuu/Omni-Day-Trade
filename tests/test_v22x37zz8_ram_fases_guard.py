"""assistente: guard 95% / aviso 92% configuraveis, amostragem de
RAM a cada 2 s com fase, pool 1 worker, cache atomico, decisoes iguais."""
import asyncio
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import scripts.aceite_1_live_demo as R

RAIZ = Path(__file__).resolve().parent.parent


class Guard(unittest.TestCase):
    def setUp(self):
        self.src = (RAIZ / 'scripts' / 'evidencia_harness'
                    / 'ram_guard_amostrador.ps1').read_text(encoding='utf-8')

    def test_limites_padrao_e_config(self):
        self.assertRegex(self.src, r'ODT_RAM_AVISO_PCT\}else\{92\}')
        self.assertRegex(self.src, r'ODT_RAM_GUARD_PCT\}else\{95\}')
        self.assertIn('[double]$IntervaloS = 2', self.src)
        self.assertIn('-le $AvisoPct', self.src)

    def test_sem_85_nem_84_fixos(self):
        self.assertIsNone(re.search(r'-ge\s+8[45]\b', self.src))
        self.assertNotIn('ram_ge85', self.src)

    def test_por_processo(self):
        for k in ('runner=', 'chrome_ws_mb', 'top=', 'ENCERRAR_RUNNER'):
            self.assertIn(k, self.src)


class Amostra(unittest.TestCase):
    def test_linha_com_fase_e_filhos(self):
        R._FASE_RAM.update({'fase': 'compute_fim', 'symbol': 'frxEURUSD'})
        with mock.patch.object(R, '_pids_filhos_pool', return_value=[os.getpid()]):
            ln = R._ram_fases_linha()
        self.assertEqual(ln['fase'], 'compute_fim')
        self.assertEqual(ln['symbol'], 'frxEURUSD')
        self.assertIn('%d:' % os.getpid(), ln['filhos'])
        json.dumps(ln, allow_nan=False)

    def test_amostrador_intervalo_2s_e_idempotente(self):
        with tempfile.TemporaryDirectory() as d:
            R._RAM_AMOSTRADOR = None
            import threading
            with mock.patch('time.sleep', side_effect=SystemExit) as sl, \
                    mock.patch.object(threading, 'excepthook', lambda a: None):
                R._ram_fases_inicia(d)
                t = R._RAM_AMOSTRADOR
                t.join(2)
            self.assertTrue(t.daemon)
            first = R._RAM_AMOSTRADOR
            R._ram_fases_inicia(d)
            self.assertIs(R._RAM_AMOSTRADOR, first)
            R._RAM_AMOSTRADOR = None
            self.assertTrue((Path(d) / 'ram-fases.jsonl').exists())
            sl.assert_called_with(2.0)


class Pool(unittest.TestCase):
    def test_um_worker_por_padrao(self):
        import concurrent.futures as cf
        capt = {}

        class P:
            def __init__(self, **kw):
                capt.update(kw)
        R._POOL_COMPUTE = None
        with mock.patch.dict(os.environ, {}, clear=False), \
                mock.patch.object(cf, 'ProcessPoolExecutor', P), \
                mock.patch('atexit.register'):
            os.environ.pop('ODT_POOL_COMPUTE_WORKERS', None)
            R._pool_compute()
        R._POOL_COMPUTE = None
        self.assertEqual(capt['max_workers'], 1)
        self.assertEqual(capt.get('max_tasks_per_child'), 8)

    def test_workers_configuravel_limitado(self):
        import concurrent.futures as cf
        capt = {}

        class P:
            def __init__(self, **kw):
                capt.update(kw)
        R._POOL_COMPUTE = None
        with mock.patch.dict(os.environ, {'ODT_POOL_COMPUTE_WORKERS': '9'}), \
                mock.patch.object(cf, 'ProcessPoolExecutor', P), \
                mock.patch('atexit.register'):
            R._pool_compute()
        R._POOL_COMPUTE = None
        self.assertEqual(capt['max_workers'], 4)


class Cache(unittest.TestCase):
    def test_gravacao_atomica_sem_tmp_restante(self):
        with tempfile.TemporaryDirectory() as d:
            R._grava_base_study_doc(d, 'frxEURUSD', '2026-11-26',
                                    {(3, 'rsi_extreme'): {'rate': 0.6, 'n': 40, 'n_valid': 12}})
            nomes = sorted(os.listdir(Path(d) / 'base-study'))
            self.assertEqual(nomes, ['frxEURUSD.json'])
            doc = json.loads((Path(d) / 'base-study' / 'frxEURUSD.json').read_text())
            self.assertEqual(doc['date'], '2026-11-26')
            self.assertIn('3|rsi_extreme', doc['study'])


if __name__ == '__main__':
    unittest.main()
