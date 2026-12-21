"""Trava de modulos (regra fixa o dono): mapa, alcance, duplicata."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    'checa_modulos', ROOT / 'scripts' / 'checa_modulos.py')
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)


def test_repo_passa_na_trava():
    erros, _avisos = cm.checa(ROOT)
    assert erros == [], erros[:10]


def _arvore(tmp, extra_mapa='', conhecidos=''):
    (tmp / 'engine').mkdir()
    (tmp / 'scripts').mkdir()
    (tmp / 'docs').mkdir()
    (tmp / 'engine' / 'a.py').write_text('"""A."""\nimport engine.b\n')
    (tmp / 'engine' / 'b.py').write_text('"""B."""\ndef f(x):\n    return x\n')
    (tmp / 'scripts' / 'aceite_1_live_demo.py').write_text('import engine.a\n')
    (tmp / 'docs' / 'MAPA_MODULOS.md').write_text(
        '- `engine/a.py`: A\n- `engine/b.py`: B\n' + extra_mapa)
    (tmp / 'docs' / 'MODULOS_SEM_IMPORT_CONHECIDOS.txt').write_text(conhecidos)
    (tmp / 'docs' / 'MODULOS_PREPARADOS.txt').write_text(
        ''.join('%s | cluster-teste | gatilho de teste\n' % ln.strip()
                for ln in conhecidos.splitlines() if ln.strip()))


def test_arvore_ok(tmp_path):
    _arvore(tmp_path)
    assert cm.checa(tmp_path)[0] == []


def test_modulo_fora_do_mapa_falha(tmp_path):
    _arvore(tmp_path)
    (tmp_path / 'engine' / 'c.py').write_text('import engine.a\n')
    (tmp_path / 'scripts' / 'aceite_1_live_demo.py').write_text(
        'import engine.a\nimport engine.c\n')
    assert any('fora do mapa: engine/c.py' in e for e in cm.checa(tmp_path)[0])


def test_modulo_novo_sem_import_falha_e_conhecido_passa(tmp_path):
    _arvore(tmp_path, extra_mapa='- `engine/d.py`: D\n')
    (tmp_path / 'engine' / 'd.py').write_text('"""D."""\n')
    assert any('sem import alcancavel' in e for e in cm.checa(tmp_path)[0])
    (tmp_path / 'docs' / 'MODULOS_SEM_IMPORT_CONHECIDOS.txt').write_text(
        'engine/d.py\n')
    # conhecido sem decisao de preparado nao passa (lote 3)
    assert any('sem decisao de preparado' in e
               for e in cm.checa(tmp_path)[0])
    (tmp_path / 'docs' / 'MODULOS_PREPARADOS.txt').write_text(
        'engine/d.py | cluster-teste | gatilho de teste\n')
    assert cm.checa(tmp_path)[0] == []


def test_mapa_com_arquivo_inexistente_falha(tmp_path):
    _arvore(tmp_path, extra_mapa='- `engine/zzz.py`: fantasma\n')
    assert any('mapa sem arquivo: engine/zzz.py' in e for e in cm.checa(tmp_path)[0])


def test_funcao_duplicada_avisa_sem_falhar(tmp_path):
    _arvore(tmp_path)
    (tmp_path / 'engine' / 'a.py').write_text(
        '"""A."""\nimport engine.b\ndef f(x):\n    return x\n')
    erros, avisos = cm.checa(tmp_path)
    assert erros == [] and any('funcao duplicada f/1' in a for a in avisos)


def test_raizes_incluem_entrypoints_vivos_do_painel_e_backup():
    # Frente 3: painel/bootstrap/backup sao lancados por ops/painel/*.ps1
    # e pelo instalador; sem eles na trava, modulo vivo parecia sem import.
    for raiz in ('engine/api/painel_readonly_main.py',
                 'engine/application/omni_app_bootstrap.py',
                 'scripts/run_backup_daily.py'):
        assert raiz in cm.RAIZES
        assert (ROOT / raiz).is_file()


def test_modulos_do_painel_e_backup_sao_alcancaveis():
    alc = cm.alcancaveis(ROOT)
    for rel in ('engine/api/painel_readonly_main.py',
                'engine/api/painel_readonly.py',
                'engine/api/primeiro_uso.py',
                'engine/application/omni_app_bootstrap.py',
                'engine/ops/backup_rotacao_24h7d.py',
                'engine/ops/config_export.py',
                # era "lixo candidato"/LEGADO, mas e vivo via painel:
                'engine/storage/forex_demo_state.py'):
        assert rel in alc, rel
        assert rel not in cm.conhecidos(ROOT), rel


def test_raizes_ferramenta_tem_entrada_propria_real():
    # Frente 3 lote 2: ferramenta registrada exige arquivo com __main__
    # proprio; sem isso seria import artificial disfarcado de entrada.
    for raiz in cm.RAIZES_FERRAMENTA:
        p = ROOT / raiz
        assert p.is_file(), raiz
        assert '__main__' in p.read_text(encoding='utf-8'), raiz
        assert raiz not in cm.RAIZES, raiz


def test_ferramenta_alcancavel_nao_e_vivo_nem_conhecido():
    vivo = cm.alcancaveis(ROOT)
    ferr = cm.alcancaveis_ferramenta(ROOT)
    assert ferr and not (ferr & vivo)
    assert not (ferr & cm.conhecidos(ROOT))
    # dependencia de ferramenta que era "lixo candidato": fica, registrada
    for rel in ('engine/data/fontes_trilhob.py',
                'engine/data/extra_data_adapters.py',
                'engine/data/forex_public_catalog_receipt.py',
                'engine/data/forex_universe_contract.py',
                'engine/ops/coletor_fontes.py',
                'engine/launcher/controller.py'):
        assert rel in ferr, rel


def test_preparado_velho_ou_malformado_falha(tmp_path):
    _arvore(tmp_path)
    (tmp_path / 'docs' / 'MODULOS_PREPARADOS.txt').write_text(
        'engine/b.py | cluster | gatilho\n'
        'linha sem formato\n')
    erros = cm.checa(tmp_path)[0]
    assert any('preparado ja alcancavel' in e for e in erros), erros
    assert any('preparado malformado' in e for e in erros), erros


def test_preparados_do_repo_batem_com_sem_import():
    # Frente 3 lote 3: todo sem-import tem cluster + gatilho registrados
    # e nenhum preparado e vivo/ferramenta disfarcado.
    vivo = cm.alcancaveis(ROOT)
    ferr = cm.alcancaveis_ferramenta(ROOT)
    sem = set(cm.modulos(ROOT)) - vivo - ferr
    prep, erros = cm.preparados(ROOT)
    assert erros == []
    assert set(prep) == sem == cm.conhecidos(ROOT)
    assert all(cluster and gatilho for cluster, gatilho in prep.values())
    # consumidores reais do lote 3: ferramenta, nao preparado
    for rel in ('engine/ui/ws_adapter.py',
                'engine/agents/memory_replay.py'):
        assert rel in ferr, rel
