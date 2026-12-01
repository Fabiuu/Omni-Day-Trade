"""#57: votes log com marcador UTC no nome (votes-utc-YYYY-MM-DD.jsonl).

O arquivo rotaciona MEIA-NOITE UTC (= 21:00 BRT); o nome antigo escondia
isso e levava digest a ler o dia errado. Criterio de saida da issue:
voto escrito em 2026-12-01T00:30:00Z cai em votes-utc-2026-12-01.jsonl.
Arquivos legados votes-* NAO sao renomeados nem apagados: o leitor de
settlement (_busca_votes_export) tenta o nome novo e cai no legado.
"""
import asyncio
import json
from datetime import datetime, timezone

from engine.agents.base import DirectionalAgent
import scripts.aceite_1_live_demo as m

VOTO = '{"direction":"CALL","confidence":0.7,"rationale":"fluxo comprador"}'
EPOCH_0030Z = datetime(2026, 12, 1, 0, 30, tzinfo=timezone.utc).timestamp()


class _Cli:
    async def complete(self, system, user, model):
        return VOTO


class _Inner:
    name = 'favor'


def _ag():
    return DirectionalAgent(_Inner(), _Cli(), 'm', system_prompt='json',
                            source_keys=('fechamentos',))


def _exporta(tmp_path):
    ag = _ag()
    asyncio.run(ag.analyze_direction(
        'c', {'fechamentos': [1.1], 'symbol': 'EURUSD'}))
    collected = {'records': {'favor': dict(
        status='available', direction='CALL', confidence=0.7,
        rationale='x', reason_code='call')}}
    m._export_votes_jsonl(tmp_path, 'E:9:9', collected, agents=[ag],
                          utc=lambda: EPOCH_0030Z)


def test_voto_depois_das_21h_brt_cai_no_arquivo_com_marcador_utc(tmp_path):
    _exporta(tmp_path)
    novo = tmp_path / 'votes-utc-2026-12-01.jsonl'
    assert novo.exists(), 'writer tem que gravar votes-utc-YYYY-MM-DD.jsonl'
    assert not (tmp_path / 'votes-2026-12-01.jsonl').exists()
    linha = json.loads(novo.read_text().splitlines()[0])
    assert linha['cycle_id'] == 'E:9:9'


def test_leitor_settlement_cai_no_arquivo_legado_pre_rename(tmp_path):
    legado = tmp_path / 'votes-2026-12-01.jsonl'
    legado.write_text(json.dumps({'cycle_id': 'L:1:2'}) + '\n',
                      encoding='utf-8')
    achado = m._busca_votes_export(
        tmp_path, cycle_id='L:1:2',
        decided_at=EPOCH_0030Z, settled_at=EPOCH_0030Z + 900)
    assert achado is not None and achado['cycle_id'] == 'L:1:2'


def test_leitor_prefere_arquivo_novo_quando_ambos_existem(tmp_path):
    (tmp_path / 'votes-2026-12-01.jsonl').write_text(
        json.dumps({'cycle_id': 'L:1:2', 'origem': 'legado'}) + '\n',
        encoding='utf-8')
    (tmp_path / 'votes-utc-2026-12-01.jsonl').write_text(
        json.dumps({'cycle_id': 'L:1:2', 'origem': 'novo'}) + '\n',
        encoding='utf-8')
    achado = m._busca_votes_export(
        tmp_path, cycle_id='L:1:2',
        decided_at=EPOCH_0030Z, settled_at=EPOCH_0030Z + 900)
    assert achado is not None and achado['origem'] == 'novo'
