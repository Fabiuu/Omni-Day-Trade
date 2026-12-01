import json
import os
import tempfile
import unittest

from scripts import resumo_voto_numerico as R


def _w(p, linhas):
    with open(p, 'w') as f:
        for ln in linhas:
            f.write((ln if isinstance(ln, str) else json.dumps(ln)) + '\n')


def _v(cid, direction, conf, status='available', rc=None):
    return {'cycle_id': cid, 'ts': '2026-11-26T22:00:00+00:00',
            'votes': {R.PAPEL: {'direction': direction, 'confidence': conf,
                                'status': status, 'reason_code': rc},
                      'favor': {'direction': 'CALL', 'confidence': 0.6,
                                'status': 'available'}}}


class T(unittest.TestCase):
    def test_resumo(self):
        with tempfile.TemporaryDirectory() as d:
            _w(os.path.join(d, 'cycle-log.jsonl'), [
                {'cycle_id': 'c1', 'symbol': 'frxEURUSD'}, 'lixo',
                {'cycle_id': 'c2', 'symbol': 'frxUSDJPY'}])
            _w(os.path.join(d, 'votes-2026-11-26.jsonl'), [
                _v('c1', 'CALL', 0.7), _v('c1', 'PUT', 0.9),  # duplicada
                _v('c2', None, None, 'abstained', 'no_signal'),
                _v('c3', 'PUT', 0.0), '{ruim',
                {'cycle_id': 'c4', 'votes': {'favor': {}}}])
            antes = sorted(os.listdir(d))
            r = R.resumo(d)
            self.assertEqual(sorted(os.listdir(d)), antes)
            self.assertEqual(r['bordas_com_voto_registrado'], 3)
            self.assertEqual(r['bordas_que_entraram_no_quorum'], 1)
            b = {x['cycle_id']: x for x in r['bordas']}
            self.assertEqual(b['c1']['symbol'], 'frxEURUSD')
            self.assertEqual(b['c1']['direcao'], 'CALL')
            self.assertTrue(b['c1']['entrou_quorum'])
            self.assertFalse(b['c2']['entrou_quorum'])
            self.assertFalse(b['c3']['entrou_quorum'])
            self.assertIsNone(b['c3']['symbol'])
            self.assertFalse(r['criterio_soak_atingido'])

    def test_criterio_10(self):
        with tempfile.TemporaryDirectory() as d:
            _w(os.path.join(d, 'votes-2026-11-27.jsonl'),
               [_v('c%d' % i, 'CALL', 0.6) for i in range(10)])
            self.assertTrue(R.resumo(d)['criterio_soak_atingido'])

    def test_sem_arquivos(self):
        with tempfile.TemporaryDirectory() as d:
            r = R.resumo(d)
            self.assertEqual(r['bordas_com_voto_registrado'], 0)

    def test_nota_quorum_calculado_em_texto_e_json(self):
        import io
        from contextlib import redirect_stdout
        with tempfile.TemporaryDirectory() as d:
            _w(os.path.join(d, 'votes-2026-11-26.jsonl'), [_v('c1', 'CALL', 0.7)])
            self.assertIn('CALCULADO', R.resumo(d)['nota_entrou_quorum'])
            for args in ([], ['--json']):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    R.main(['--work-root', d] + args)
                out = buf.getvalue()
                self.assertIn('CALCULADO', out)
                self.assertIn('nao e um campo gravado', out)


if __name__ == '__main__':
    unittest.main()
