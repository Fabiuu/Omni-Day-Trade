# Painel 24/7 (o dono 28/11): news e painel de saude como tarefas proprias,
# independentes do launcher/runner. Testes novos; os antigos ficam como estao.
import os
import subprocess
import sys
import types
from pathlib import Path

import scripts.launcher_demo_continuo as launcher
import scripts.news_runtime_service as svc

ROOT = Path(__file__).resolve().parents[1]


def _cfg(tmp_path):
    return types.SimpleNamespace(runner_root=str(tmp_path), work_root=str(tmp_path),
                                 news_db='', news_status='')


def _pid_file(tmp_path, texto):
    p = tmp_path / 'news-runtime' / 'news' / 'news_runtime_service.pid'
    p.parent.mkdir(parents=True)
    p.write_text(texto, encoding='ascii')
    return p


def _servico_fake(tmp_path):
    s = tmp_path / 'scripts' / 'news_runtime_service.py'
    s.parent.mkdir(exist_ok=True)
    s.write_text('# servico\n', encoding='utf-8')


def test_servico_proprio_vivo_nao_sobe_irmao(tmp_path, monkeypatch):
    _servico_fake(tmp_path)
    _pid_file(tmp_path, str(os.getpid()))
    chamado = []
    monkeypatch.setattr(launcher.subprocess, 'Popen', lambda *a, **k: chamado.append(a))
    proc, erro = launcher._news_irmao_inicia(_cfg(tmp_path))
    assert proc is None and erro == 'news_servico_proprio_ativo'
    assert chamado == []


def test_pid_morto_ilegivel_ou_ausente_sobe_irmao_como_antes(tmp_path, monkeypatch):
    _servico_fake(tmp_path)
    cfg = _cfg(tmp_path)
    assert launcher._news_servico_proprio_vivo(cfg) is False          # ausente
    p = _pid_file(tmp_path, 'lixo')
    assert launcher._news_servico_proprio_vivo(cfg) is False          # ilegivel
    p.write_text('0', encoding='ascii')
    assert launcher._news_servico_proprio_vivo(cfg) is False          # pid invalido
    filho = subprocess.Popen([sys.executable, '-c', 'pass'])
    filho.wait()
    p.write_text(str(filho.pid), encoding='ascii')
    assert launcher._news_servico_proprio_vivo(cfg) is False          # morto
    visto = {}

    class _P:
        def poll(self):
            return None
    monkeypatch.setattr(launcher.subprocess, 'Popen',
                        lambda argv, **k: visto.setdefault('argv', argv) and _P())
    proc, erro = launcher._news_irmao_inicia(cfg)
    assert proc is not None and erro is None and 'argv' in visto


def test_fontes_extras_liga_as_mesmas_envs_do_irmao(tmp_path, monkeypatch):
    for k in ('ODT_FXNEWSBIAS_FETCH', 'ODT_GDELT_DOC_FETCH', 'ODT_GDELT_DOC_DB'):
        monkeypatch.delenv(k, raising=False)
    root = tmp_path / 'r'
    status = tmp_path / 'st' / 'news_runtime_status.json'
    monkeypatch.setattr(svc, '_serve', lambda *a, **k: _vazio())
    monkeypatch.setattr(svc, '_lower_priority', lambda log: None)
    svc.main(['--execute-approved-sources', '--root', str(root), '--status', str(status),
              '--fontes-extras'])
    assert os.environ['ODT_FXNEWSBIAS_FETCH'] == '1'
    assert os.environ['ODT_GDELT_DOC_FETCH'] == '1'
    assert os.environ['ODT_GDELT_DOC_DB'] == str(status.parent / 'gdelt_doc.sqlite')


async def _vazio():
    return 'stop_requested'


def test_sem_fontes_extras_nao_mexe_na_env(tmp_path, monkeypatch):
    for k in ('ODT_FXNEWSBIAS_FETCH', 'ODT_GDELT_DOC_FETCH', 'ODT_GDELT_DOC_DB'):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(svc, '_serve', lambda *a, **k: _vazio())
    monkeypatch.setattr(svc, '_lower_priority', lambda log: None)
    svc.main(['--execute-approved-sources', '--root', str(tmp_path / 'r2')])
    assert 'ODT_FXNEWSBIAS_FETCH' not in os.environ
    assert 'ODT_GDELT_DOC_FETCH' not in os.environ


def test_env_do_operador_nao_e_sobrescrita(tmp_path, monkeypatch):
    monkeypatch.setenv('ODT_FXNEWSBIAS_FETCH', '0')
    monkeypatch.setattr(svc, '_serve', lambda *a, **k: _vazio())
    monkeypatch.setattr(svc, '_lower_priority', lambda log: None)
    svc.main(['--execute-approved-sources', '--root', str(tmp_path / 'r3'), '--fontes-extras'])
    assert os.environ['ODT_FXNEWSBIAS_FETCH'] == '0'


def test_instaladores_contrato_de_texto():
    news = (ROOT / 'scripts' / 'install_news_runtime_task.ps1').read_text(encoding='utf-8')
    for t in ('-NewsDb', '-NewsStatus', '--fontes-extras', '-RestartCount', 'IgnoreNew'):
        assert t in news
    pn = (ROOT / 'ops' / 'painel' / 'instala_tarefa_painel.ps1').read_text(encoding='utf-8')
    assert '[Parameter(Mandatory=$true)][int]$Porta' in pn      # porta nunca implicita
    assert '--host 127.0.0.1' in pn and 'painel_readonly_main' in pn
    assert 'OMNIDAYT_DEMO_STOP_BRIDGE' in pn                    # citado so como proibicao
    assert 'set "OMNIDAYT_DEMO_STOP_BRIDGE' not in pn           # nunca definido
    assert '-AtLogOn' in pn and '-Hidden' in pn and '-RestartCount' in pn


# ---- (d) painel 24/7: mercado fechado nao vira FALHA falsa; o resto continua ----
import calendar
import time as _t

from engine.data import saude_fontes as SF

SAB = calendar.timegm((2026, 11, 28, 12, 0, 0))      # sabado
TER = calendar.timegm((2026, 12, 1, 12, 0, 0))       # terca


def test_mercado_aberto_agora_segue_janela_do_motor():
    assert SF.mercado_aberto_agora(SAB) is False
    assert SF.mercado_aberto_agora(TER) is True
    assert SF.mercado_aberto_agora(calendar.timegm((2026, 11, 27, 21, 0, 0))) is False  # sexta 21h GMT


def test_painel_fim_de_semana_ao_vivo_ok_mas_news_e_backup_continuam_alertando(tmp_path):
    ultimo = SAB - 3 * 86400
    for f in ('feed', 'llm', 'news', 'backup'):
        SF.registra(tmp_path, f, True, agora=ultimo)
    r = SF.painel_saude(tmp_path, agora=SAB, mercado_aberto=SF.mercado_aberto_agora(SAB))['fontes']
    assert r['feed']['estado'] == 'OK' and r['llm']['estado'] == 'OK'   # ao vivo, mercado fechado
    assert r['news']['estado'] == 'FALHA'                                # 3 dias sem news = queda real
    assert r['backup']['estado'] == 'FALHA'
    r2 = SF.painel_saude(tmp_path, agora=TER + 0, mercado_aberto=SF.mercado_aberto_agora(TER))['fontes']
    assert r2['feed']['estado'] == 'FALHA'                               # mercado aberto: ao vivo parado = FALHA


def test_falha_de_calculo_do_mercado_nunca_esconde_queda(monkeypatch):
    import engine.data.forex_pair_ranking as fpr
    monkeypatch.setattr(fpr, 'janela_bloqueada', lambda *a, **k: 1 / 0)
    assert SF.mercado_aberto_agora(SAB) is True
