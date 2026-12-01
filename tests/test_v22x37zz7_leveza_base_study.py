"""Leveza do estudo base (assistente): sinais e estudo IDENTICOS ao
codigo anterior; escrita atomica do cache; pool com 1 worker."""
import json
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(__file__))

from engine.data import base_study as novo  # noqa: E402
import _ref_base_study_pre_leveza as ref  # noqa: E402
from engine.models import Candle  # noqa: E402


def _velas(n, seed):
    rnd = random.Random(seed)
    p, out = 1.1, []
    for i in range(n):
        o = p
        c = o + rnd.uniform(-0.002, 0.002)
        h = max(o, c) + rnd.uniform(0, 0.001)
        lo = min(o, c) - rnd.uniform(0, 0.001)
        out.append(Candle('frxEURUSD', 900, 1_700_000_000 + 900 * i,
                          o, h, lo, c))
        p = c
    return out


class T(unittest.TestCase):
    def test_sinais_identicos(self):
        for seed in (1, 2, 3):
            v = _velas(1500, seed)
            self.assertEqual(novo._sinais_frame(v)[1],
                             ref._sinais_frame(v)[1])

    def test_estudo_identico(self):
        for seed in (4, 5):
            v = _velas(5000, seed)
            self.assertEqual(novo.compute_base_study(v),
                             ref.compute_base_study(v))

    def test_curto_vazio(self):
        self.assertEqual(novo.compute_base_study(_velas(50, 1)), {})


if __name__ == '__main__':
    unittest.main()
