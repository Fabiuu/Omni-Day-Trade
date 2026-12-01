import asyncio
import os
import time

import pytest

from engine.storage import forex_operation_store as fos
from engine.storage.forex_operation_json import load_operation, save_operation

HASH = 'a' * 40


def rec(op='op1', t=1795678080, **kw):
    r = dict(schema_version=1, operation_id=op, conta='DEMO', symbol='frxEURUSD',
             direction='CALL', decided_at=t, result='pending', profit=None,
             confidence=0.6, provenance='demo_verified', code_hash=HASH)
    r.update(kw)
    return r


def test_dia_utc_segundos_e_ms():
    assert fos.dia_utc(1795678080) == '20261126'
    assert fos.dia_utc(1795678080) == fos.dia_utc(1795678080 * 1000)


def test_round_trip_particionado_por_dia_da_operacao(tmp_path):
    s = fos.OperationStore(tmp_path)
    s.abrir()
    p1 = s.save(rec('a', 1795678080))
    p2 = s.save(rec('b', 1795678080 + 86400))
    assert p1.parent.parent.name != p2.parent.parent.name
    assert p1.parent.name == 'DEMO' and p1.parent.parent.parent.name == '_dias'
    assert s.load(conta='DEMO', operation_id='a')['operation_id'] == 'a'
    # mesmo arquivo legivel pelo load_operation padrao via raiz do dia
    assert load_operation(p1.parent.parent, conta='DEMO', operation_id='a')['operation_id'] == 'a'


def test_idempotente_e_conflito(tmp_path):
    s = fos.OperationStore(tmp_path)
    s.abrir()
    p = s.save(rec())
    assert s.save(rec()) == p
    with pytest.raises(ValueError, match='operation_conflict'):
        s.save(rec(result='win', profit=1.0))


def test_legado_plano_continua_legivel_e_nao_duplica(tmp_path):
    save_operation(tmp_path, rec('velho'))
    s = fos.OperationStore(tmp_path)
    assert s.abrir() == 1
    assert s.load(conta='DEMO', operation_id='velho')['operation_id'] == 'velho'
    s.save(rec('velho'))  # idempotente sobre o legado
    assert not (tmp_path / '_dias').exists()


def test_reabrir_reconstroi_indice_de_varios_dias(tmp_path):
    s = fos.OperationStore(tmp_path)
    s.abrir()
    for i in range(5):
        s.save(rec('o%d' % i, 1795678080 + i * 86400))
    s2 = fos.OperationStore(tmp_path)
    assert s2.abrir() == 5
    assert s2.load(conta='DEMO', operation_id='o3') is not None
    assert s2.load(conta='DEMO', operation_id='nao') is None


def test_depois_de_aberto_nao_lista_diretorio(tmp_path, monkeypatch):
    s = fos.OperationStore(tmp_path)
    s.abrir()
    s.save(rec('x'))
    chamadas = []
    real = os.listdir
    monkeypatch.setattr(fos.os, 'listdir', lambda *a, **k: chamadas.append(a) or real(*a, **k))
    s.save(rec('y', 1795678080 + 86400))
    s.load(conta='DEMO', operation_id='x')
    assert chamadas == []


def test_sem_abrir_recusa(tmp_path):
    with pytest.raises(ValueError, match='store_not_open'):
        fos.OperationStore(tmp_path).save(rec())


def test_concorrencia_mesma_operacao_grava_um_arquivo(tmp_path):
    s = fos.OperationStore(tmp_path)
    s.abrir()

    async def main():
        return await asyncio.gather(*[s.save_async(rec('c')) for _ in range(8)])

    caminhos = asyncio.run(main())
    assert len(set(caminhos)) == 1
    assert len(list((tmp_path / '_dias').rglob('*.json'))) == 1


def test_gravacao_lenta_nao_trava_o_loop(tmp_path, monkeypatch):
    s = fos.OperationStore(tmp_path)
    s.abrir()
    import engine.storage.forex_operation_json as j
    real = j.os.fsync

    def lento(fd):
        time.sleep(0.4)
        return real(fd)
    monkeypatch.setattr(j.os, 'fsync', lento)

    async def main():
        maior, ultimo, fim = 0.0, time.monotonic(), False

        async def batimento():
            nonlocal maior, ultimo
            while not fim:
                await asyncio.sleep(0.02)
                agora = time.monotonic()
                maior = max(maior, agora - ultimo)
                ultimo = agora
        t = asyncio.create_task(batimento())
        await s.save_async(rec('lenta'))
        fim = True
        await t
        return maior
    assert asyncio.run(main()) < 0.25


def test_save_async_falha_nao_marca_indice(tmp_path):
    s = fos.OperationStore(tmp_path)
    s.abrir()
    with pytest.raises(ValueError):
        asyncio.run(s.save_async(rec(symbol='XXX')))
    assert s._indice == {}
