"""Linha de boot efetiva do runner (pacote 6): valor LITERAL de
ODT_DEBATE_GROQ_PRIMEIRO do env do filho + modo de universo do argv real.
So log: nao pode mudar nada do spawn."""
import copy
import json

from scripts import launcher_demo_continuo as L
from tests.test_launcher_demo_continuo import _cfg


def _spawn(tmp_path, monkeypatch, emite=None):
    monkeypatch.delenv('ODT_DEBATE_GROQ_PRIMEIRO', raising=False)
    cfg = _cfg(tmp_path)
    vistos = {}

    def run(argv, **k):
        vistos['argv'] = list(argv)
        vistos['env'] = dict(k['env'])
        vistos['cwd'] = k.get('cwd')
        return type('P', (), {'returncode': 0})()
    if emite is not None:
        monkeypatch.setattr(L, '_emite_linha_runner_efetivo', emite)
    L._spawn_default(cfg, 1_000_000, run=run)
    return vistos


def test_literal_e_universo_vem_do_env_e_argv_reais_do_spawn(tmp_path,
                                                             monkeypatch,
                                                             capsys):
    v = _spawn(tmp_path, monkeypatch)
    linhas = [json.loads(x) for x in capsys.readouterr().out.splitlines()
              if x.startswith('{')]
    lin = [x for x in linhas if x.get('launcher_continuo') ==
           'runner_efetivo']
    assert len(lin) == 1
    assert lin[0]['ODT_DEBATE_GROQ_PRIMEIRO'] == v['env'][
        'ODT_DEBATE_GROQ_PRIMEIRO'] == '1'      # literal, nao "definida"
    assert lin[0]['universo_forex_25'] is ('--universo-forex-25' in v['argv'])
    assert lin[0]['universo'] == 'forex25'


def test_ausente_e_universo_default_quando_nao_ha(tmp_path):
    r = L.linha_runner_efetivo({}, ['python', 'x.py'])
    assert r['ODT_DEBATE_GROQ_PRIMEIRO'] == 'ausente'
    assert r['universo_forex_25'] is False and r['universo'] == 'default'
    r2 = L.linha_runner_efetivo({'ODT_DEBATE_GROQ_PRIMEIRO': '0'}, [])
    assert r2['ODT_DEBATE_GROQ_PRIMEIRO'] == '0'
    assert L.linha_runner_efetivo(
        {'ODT_DEBATE_GROQ_PRIMEIRO': ''}, [])['ODT_DEBATE_GROQ_PRIMEIRO'] == 'vazia'


def _captura(cfg):
    vistos = {}

    def run(argv, **k):
        vistos['argv'] = list(argv)
        vistos['env'] = dict(k['env'])
        vistos['cwd'] = k.get('cwd')
        return type('P', (), {'returncode': 0})()
    L._spawn_default(cfg, 1_000_000, run=run)
    return vistos


def test_mudar_so_a_linha_de_log_nao_altera_o_spawn(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_DEBATE_GROQ_PRIMEIRO', raising=False)
    cfg = _cfg(tmp_path)
    com_linha = _captura(cfg)
    # sem a linha (emissor trocado por no-op) e com linha adulterada
    monkeypatch.setattr(L, '_emite_linha_runner_efetivo', lambda e, a: None)
    sem_linha = _captura(cfg)
    for x in (sem_linha,):
        assert x['argv'] == com_linha['argv'] and x['cwd'] == com_linha['cwd']
        e1, e2 = dict(x['env']), dict(com_linha['env'])
        e1.pop('ODT_RUN_ID'), e2.pop('ODT_RUN_ID')   # unico por episodio
        assert e1 == e2


def test_linha_adulterada_tambem_nao_altera_o_spawn(tmp_path, monkeypatch):
    monkeypatch.delenv('ODT_DEBATE_GROQ_PRIMEIRO', raising=False)
    cfg = _cfg(tmp_path)
    base = _captura(cfg)
    monkeypatch.setattr(
        L, 'linha_runner_efetivo',
        lambda e, a: {'launcher_continuo': 'x', 'ODT_DEBATE_GROQ_PRIMEIRO': 'Z'})
    alt = _captura(cfg)
    assert alt['argv'] == base['argv']
    e1, e2 = dict(alt['env']), dict(base['env'])
    e1.pop('ODT_RUN_ID'), e2.pop('ODT_RUN_ID')
    assert e1 == e2 and e2['ODT_DEBATE_GROQ_PRIMEIRO'] == '1'


def test_linha_nao_muta_env_nem_argv_e_nao_vaza_segredo():
    env = {'ODT_DEBATE_GROQ_PRIMEIRO': '1', 'ODT_CFG_PIN': 'SEGREDO123',
           'AI_KEY': 'k-abc'}
    argv = ['py', '--universo-forex-25', '--pin', 'SEGREDO123']
    e0, a0 = copy.deepcopy(env), list(argv)
    r = L.linha_runner_efetivo(env, argv)
    assert env == e0 and argv == a0
    assert 'SEGREDO' not in json.dumps(r) and 'k-abc' not in json.dumps(r)
    assert set(r) == {'launcher_continuo', 'ODT_DEBATE_GROQ_PRIMEIRO',
                      'universo_forex_25', 'universo'}


def test_falha_da_saida_vira_contador_e_nao_impede_o_episodio(tmp_path,
                                                              monkeypatch):
    antes = L._BOOT_LINHA_FALHAS

    def quebra(_linha):
        raise OSError('stdout fechado')
    L._emite_linha_runner_efetivo({}, [], escreve=quebra)
    assert L._BOOT_LINHA_FALHAS == antes + 1
    # e o spawn real segue mesmo com a saida quebrada
    monkeypatch.setattr('builtins.print', quebra)
    v = _spawn(tmp_path, monkeypatch)
    assert v['argv'] and v['env']['ODT_DEBATE_GROQ_PRIMEIRO'] == '1'
