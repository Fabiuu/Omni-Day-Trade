"""Backtest: payout do log por borda (mais recente), depois ops, depois 0.85.
So leitura; nada e gravado."""
import json
import os
import tempfile
import unittest

from engine.backtest import payout_map as pm


def _w(d, nome, linhas):
    with open(os.path.join(d, nome), 'w') as f:
        for ln in linhas:
            f.write((ln if isinstance(ln, str) else json.dumps(ln)) + '\n')


OPS = [{'symbol': 'frxGBPUSD', 'result': 'win', 'profit': 0.8},
       {'symbol': 'frxGBPUSD', 'result': 'loss', 'profit': -1.0}]


class T(unittest.TestCase):
    def test_borda_mais_recente_vence(self):
        with tempfile.TemporaryDirectory() as d:
            _w(d, 'payouts-borda.jsonl', [
                {'epoch': 200, 'symbol': 'frxEURUSD', 'payout_gross': 1.80,
                 'payout_liquido': 0.80},
                {'epoch': 100, 'symbol': 'frxEURUSD', 'payout_gross': 1.70,
                 'payout_liquido': 0.70},
                'lixo', '[1]',
                {'epoch': 5, 'symbol': 'frxUSDJPY', 'payout_gross': 1.75,
                 'payout_liquido': None}])
            m, f, pad = pm.monta(d, ['frxEURUSD', 'frxUSDJPY'], usar_seletor=False)
            self.assertEqual((m['frxEURUSD'], f['frxEURUSD']), (1.8, 'borda'))
            self.assertEqual((m['frxUSDJPY'], f['frxUSDJPY']), (1.75, 'borda'))
            self.assertEqual(pad, [])

    def test_ordem_borda_ops_padrao(self):
        with tempfile.TemporaryDirectory() as d:
            _w(d, 'payouts-borda.jsonl', [
                {'epoch': 1, 'symbol': 'frxEURUSD', 'payout_gross': 1.9,
                 'payout_liquido': 0.9}])
            _w(d, 'cycle-log.jsonl', [
                {'candidatos_payouts': 'frxAUDUSD=1.6,frxGBPUSD=1.5'}])
            m, f, pad = pm.monta(d, ['frxEURUSD', 'frxGBPUSD', 'frxAUDUSD',
                                     'frxNZDUSD'], OPS, usar_seletor=False)
            self.assertEqual(f['frxEURUSD'], 'borda')
            self.assertEqual(f['frxGBPUSD'], 'registrado')
            self.assertEqual(f['frxAUDUSD'], 'padrao')
            self.assertEqual(m['frxNZDUSD'], pm.PAYOUT_PADRAO)
            self.assertEqual(pad, ['frxAUDUSD', 'frxNZDUSD'])

    def test_sem_arquivo_e_somente_leitura(self):
        with tempfile.TemporaryDirectory() as d:
            m, f, pad = pm.monta(d, ['frxEURUSD'], usar_seletor=False)
            self.assertEqual(f['frxEURUSD'], 'padrao')
            self.assertEqual(os.listdir(d), [])

    def test_compat_antigo_seletor(self):
        with tempfile.TemporaryDirectory() as d:
            _w(d, 'cycle-log.jsonl', [{'candidatos_payouts': 'frxAUDUSD=1.6'}])
            m, f, _ = pm.monta(d, ['frxAUDUSD'])
            self.assertEqual(f['frxAUDUSD'], 'seletor')

    def test_job_usa_sem_seletor(self):
        src = open(os.path.join(os.path.dirname(__file__), '..', 'engine',
                                'backtest', 'job.py')).read()
        self.assertIn('usar_seletor=False', src)


if __name__ == '__main__':
    unittest.main()
