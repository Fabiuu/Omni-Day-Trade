"""Caminho de saude unico: todo escritor cai onde o painel /saude le."""
import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from engine.data import saude_fontes as sf

T = 1_800_000_000.0
FONTES = list(sf.FONTES_PAINEL)


@pytest.mark.parametrize('fonte', FONTES)
def test_cada_fonte_gravada_pelo_servico_aparece_no_painel(tmp_path, fonte):
    # caminho que o launcher usa para o servico de noticias
    from scripts.launcher_demo_continuo import _news_caminhos
    cfg = SimpleNamespace(work_root=str(tmp_path), news_db=None, news_status=None)
    _db, status = _news_caminhos(cfg)
    pasta_servico = Path(status).parent  # work/news-runtime/news
    assert sf.registra(pasta_servico, fonte, True, agora=T)
    p = sf.painel_saude(tmp_path, agora=T + 5)
    assert p['fontes'][fonte]['estado'] == 'OK'
    assert not (pasta_servico / sf.PASTA_SAUDE).exists()


@pytest.mark.parametrize('fonte', FONTES)
def test_cada_fonte_gravada_no_work_root_aparece_no_painel(tmp_path, fonte):
    assert sf.registra(tmp_path, fonte, True, agora=T)
    assert sf.painel_saude(tmp_path, agora=T + 5)['fontes'][fonte]['estado'] == 'OK'


def test_erro_novo_com_ok_antigo_vira_atencao(tmp_path):
    sf.registra(tmp_path, 'calendario_ecb', True, agora=T)
    sf.registra(tmp_path, 'calendario_ecb', False, 'Timeout', agora=T + 10)
    p = sf.painel_saude(tmp_path, agora=T + 20)
    assert p['fontes']['calendario_ecb']['estado'] == 'ATENCAO'
    assert any('calendario_ecb' in a for a in p['alertas'])


def test_raiz_saude_sem_news_runtime_e_identidade(tmp_path):
    assert sf.raiz_saude(tmp_path) == tmp_path
    assert sf.raiz_saude(tmp_path / 'news-runtime' / 'news') == tmp_path


class _Cal:
    def __init__(self, falha):
        self.d, self.falha = {}, falha

    def get(self, src):
        return self.d.get(src)

    async def refresh(self, src):
        if src in self.falha:
            raise RuntimeError('x')
        self.d[src] = {'ok': 1}


def test_oficial_faltando_com_outra_viva_vira_atencao_sem_mudar_gate(tmp_path):
    import scripts.aceite_1_live_demo as a
    cal = _Cal(falha={'BEA'})
    asyncio.run(a._refresca_calendario_oficial(cal, tmp_path))
    asyncio.run(a._refresca_calendario_oficial(cal, tmp_path))
    f = sf.painel_saude(tmp_path)['fontes']
    assert f['calendario_ecb']['estado'] == 'OK'
    assert f['calendario_fomc']['estado'] == 'OK'
    assert f['calendario_bea']['estado'] in ('FALHA', 'ATENCAO')
    assert f['calendario_bea']['erro'] == 'RuntimeError'
    assert cal.get('BEA') is None and cal.get('ECB') is not None


def test_sem_work_root_nao_grava_nada(tmp_path):
    import scripts.aceite_1_live_demo as a
    asyncio.run(a._refresca_calendario_oficial(_Cal(set()), None))
    assert not any(tmp_path.iterdir())
