"""Wrapper do DRY le as 5 ODT_CFG_* do arquivo do soak, sem vazar valor."""
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import dry_env_efetivo as de  # noqa: E402

PIN_SENT = 'PIN-SENTINELA-8842'
ARQ = '''
import subprocess
cmd = ["x", "--service", "svc-sent", "--username", "usr-sent",
       "--pin", "%s", "--llm-service", r"svc-llm-sent",
       "--llm-username", 'usr-llm-sent']
''' % PIN_SENT.join(['', ''])


def _arq(tmp_path, texto=ARQ):
    f = tmp_path / 'wrapper.py'
    f.write_text(texto, encoding='utf-8')
    return f


def test_le_as_5_por_nome_so_em_memoria(tmp_path):
    cfg = de.cfg_do_arquivo(_arq(tmp_path))
    assert cfg == {'ODT_CFG_SERVICE': 'svc-sent',
                   'ODT_CFG_USERNAME': 'usr-sent',
                   'ODT_CFG_PIN': PIN_SENT,
                   'ODT_CFG_LLM_SERVICE': 'svc-llm-sent',
                   'ODT_CFG_LLM_USERNAME': 'usr-llm-sent'}


def test_forma_inesperada_falha_citando_so_o_nome(tmp_path):
    dup = ARQ + '\nx = ["--pin", "OUTRO-PIN-1"]\n'
    with pytest.raises(SystemExit) as e:
        de.cfg_do_arquivo(_arq(tmp_path, dup))
    assert str(e.value) == 'CONFIG_SHAPE_MISMATCH:pin'
    with pytest.raises(SystemExit) as e2:
        de.cfg_do_arquivo(_arq(tmp_path, ARQ.replace('--pin', '--pinx')))
    assert 'PIN-SENT' not in str(e2.value)


def test_main_so_env_nao_vaza_valor_e_lista_marca_definida(tmp_path, capsys):
    out = tmp_path / 'lista.json'
    rc = de.main(['--launcher-root', str(ROOT), '--work-root', str(tmp_path),
                  '--cfg-de-arquivo', str(_arq(tmp_path)),
                  '--lista-out', str(out)])
    assert rc == 0
    lista = json.loads(out.read_text())
    for k in ('ODT_CFG_SERVICE', 'ODT_CFG_USERNAME', 'ODT_CFG_PIN',
              'ODT_CFG_LLM_SERVICE', 'ODT_CFG_LLM_USERNAME'):
        assert lista[k] == 'definida'
    visto = capsys.readouterr().out + out.read_text()
    for v in (PIN_SENT, 'svc-sent', 'usr-sent', 'svc-llm-sent'):
        assert v not in visto


def test_filho_recebe_as_5_no_env(tmp_path, monkeypatch):
    capt = {}

    class R:
        returncode = 0

    def falso(cmd, env=None):
        capt['env'] = dict(env)
        return R()
    monkeypatch.setattr(de.subprocess, 'run', falso)
    rc = de.main(['--launcher-root', str(ROOT), '--work-root', str(tmp_path),
                  '--cfg-de-arquivo', str(_arq(tmp_path)),
                  '--lista-out', str(tmp_path / 'l.json'),
                  '--', 'ctl', '-UniversoForexCompleto'])
    assert rc == 0
    assert capt['env']['ODT_CFG_PIN'] == PIN_SENT
    assert capt['env']['ODT_CFG_SERVICE'] == 'svc-sent'
