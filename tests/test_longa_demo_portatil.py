"""Trava DEMO-only da entrada portatil da longa (sem broker, PC ou cofre)."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine.ops import real_config
from scripts import longa_demo_portatil as longa


def _args(tmp_path):
    return SimpleNamespace(work_root=str(tmp_path), db_path=str(tmp_path / 'db.sqlite'),
                           service='svc', username='usr', pin='VRTC123456',
                           llm_service='lsvc', llm_username='lusr',
                           synthetic_r100=False, universo_forex_25=True, symbols=None)


def _espiao():
    chamadas = []

    class SessaoEspiao:
        def __init__(self, **kw):
            chamadas.append(kw)

    return SessaoEspiao, chamadas


def test_factory_recusa_real_ativo_na_inicializacao(tmp_path):
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    espiao, chamadas = _espiao()
    with pytest.raises(longa.RealRecusado):
        longa.session_factory_demo_only(_args(tmp_path), session_cls=espiao)
    assert chamadas == []


def test_factory_recusa_mesmo_com_clique_registrado(tmp_path):
    real_config.ativar(1, None, 'CR999', root=tmp_path)
    (tmp_path / 'real-sessao.json').write_text(json.dumps({'clique': 1}), encoding='utf-8')
    espiao, chamadas = _espiao()
    with pytest.raises(longa.RealRecusado):
        longa.session_factory_demo_only(_args(tmp_path), session_cls=espiao)
    assert chamadas == []


def test_factory_demo_quando_sem_config_real(tmp_path):
    espiao, chamadas = _espiao()
    args = _args(tmp_path)
    sess = longa.session_factory_demo_only(args, session_cls=espiao)
    assert type(sess) is espiao
    assert args.expected_env == 'demo'
    assert chamadas[0]['expected_environment'] == 'demo'
    assert chamadas[0]['account_pin'] == 'VRTC123456'


def test_factory_recusa_config_real_ativa_mesmo_invalida_de_proposito(tmp_path):
    # real_ativo true com parametros validos; o ponto e que NUNCA se tenta
    # 'corrigir' ou ignorar: qualquer REAL ativo e valido aborta.
    real_config.ativar(2, 10, 'CR999', root=tmp_path)
    with pytest.raises(longa.RealRecusado):
        longa.session_factory_demo_only(_args(tmp_path))


def test_entrypoint_nao_oferece_opcao_de_ambiente():
    with pytest.raises(SystemExit):
        longa.monta_parser().parse_args(['--expected-env', 'real'])
    with pytest.raises(SystemExit):
        longa.monta_parser().parse_args(['--real'])
