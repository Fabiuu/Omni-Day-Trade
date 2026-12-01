import asyncio
import json
import logging

from engine.data import backoff_429 as bo
from engine.data import saude_fontes as sa
from engine.data import saude_linhas_fontes as lf
from scripts import news_runtime_service as svc

T0 = 1795997440.0


def test_intervalo_dobra_com_teto_e_jitter_limitado():
    base = [bo.intervalo_s(n, rnd=lambda: 0.5) for n in (1, 2, 3, 4, 30)]
    assert base[:4] == [900.0, 1800.0, 3600.0, 7200.0]
    assert base[4] == bo.TETO_S
    assert bo.intervalo_s(1, rnd=lambda: 0.0) == 900.0 * 0.75
    assert bo.intervalo_s(1, rnd=lambda: 1.0) == 900.0 * 1.25


def test_marca_429_cresce_e_ok_zera(tmp_path):
    a = bo.marca_429(tmp_path, 'gdelt_doc', T0, rnd=lambda: 0.5)
    b = bo.marca_429(tmp_path, 'gdelt_doc', T0 + 1000, rnd=lambda: 0.5)
    assert (a['n'], b['n']) == (1, 2) and b['espera_s'] == 1800.0
    assert bo.espera_restante_s(tmp_path, 'gdelt_doc', T0 + 1000) > 1700
    assert bo.espera_restante_s(tmp_path, 'gdelt_doc', T0 + 1000 + 1801) == 0.0
    bo.marca_ok(tmp_path, 'gdelt_doc')
    assert bo.espera_restante_s(tmp_path, 'gdelt_doc', T0 + 1001) == 0.0


def test_sem_429_nao_escreve_arquivo(tmp_path):
    bo.marca_ok(tmp_path, 'gdelt_doc')
    assert not (tmp_path / 'gdelt-limite.json').exists()


def _roda(tmp_path, monkeypatch, resposta, agora):
    monkeypatch.setenv('ODT_GDELT_DOC_FETCH', '1')
    chamadas = []

    async def run_doc_cycle(db, clock=None, **kw):
        chamadas.append(db)
        return {'results': [resposta]}
    import engine.data.gdelt_doc as gd
    monkeypatch.setattr(gd, 'run_doc_cycle', run_doc_cycle)

    async def sem_sleep(_):
        return None
    r = asyncio.run(svc._gdelt_doc_passo(tmp_path, logging.getLogger('t'), lambda: agora,
                                         sleep=sem_sleep, work_root=tmp_path))
    return r, chamadas


def test_429_entra_em_backoff_sem_novo_pedido_e_linha_limitado(tmp_path, monkeypatch):
    r, ch = _roda(tmp_path, monkeypatch, {'status': 'http_error', 'http_status': 429}, T0)
    assert r == 'limitado' and len(ch) == 1
    r, ch = _roda(tmp_path, monkeypatch, {'status': 'ok'}, T0 + 60)
    assert r == 'limitado' and ch == []          # 1 pedido por janela
    linha = lf.linhas_fontes(tmp_path, agora=T0 + 60)['gdelt_doc']
    assert linha['estado'] == 'LIMITADO' and 'limitado' in linha['texto']
    est = sa.avalia(tmp_path, ['gdelt_doc'], agora=T0 + 60)['gdelt_doc']
    assert est['estado'] == 'SEM_REGISTRO' and est['erro'] == 'limitado'   # nunca FALHA por 429
    sa.registra(tmp_path, 'gdelt_doc', True, agora=T0 - 100)
    sa.registra(tmp_path, 'gdelt_doc', False, 'limitado', agora=T0 + 61)
    assert sa.avalia(tmp_path, ['gdelt_doc'], agora=T0 + 62)['gdelt_doc']['estado'] == 'ATENCAO'
    r, ch = _roda(tmp_path, monkeypatch, {'status': 'ok'}, T0 + 3 * 3600)
    assert r == 'ok' and len(ch) == 1
    assert not json.loads((tmp_path / 'gdelt-limite.json').read_text())


def test_http_error_que_nao_e_429_nao_ativa_backoff(tmp_path, monkeypatch):
    r, _ = _roda(tmp_path, monkeypatch, {'status': 'http_error', 'http_status': 500}, T0)
    assert r == 'falha' and not (tmp_path / 'gdelt-limite.json').exists()
