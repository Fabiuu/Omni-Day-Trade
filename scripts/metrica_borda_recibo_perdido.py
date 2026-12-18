"""Metrica agregada e sanitizada das ocorrencias de borda (issue 70).

Le o cycle-log (JSONL) e conta SOMENTE desfechos ja registrados pelo
runner/launcher, por faixa de segundos ate a borda quando algum campo
de timing relativo existe na linha. A saida e so contagem: nunca
contract_id, login, cycle_id, simbolo, timestamp ou texto livre --
linha fora da allowlist de desfechos e ignorada, e o substatus
'achado' so entra se casar o padrao fechado de rotulo interno.

Desfechos contados (gate_reason do cycle-log ou evento do launcher):
recibo perdido adotado/sem achado/adocao falhou, par bloqueado em
manual_review e os cortes por margem de envio do episodio (contexto
da mesma janela de borda). Uso:

    python scripts/metrica_borda_recibo_perdido.py cycle-log.jsonl
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

DESFECHOS = (
    'recibo_perdido_adotado',
    'recibo_perdido_sem_achado',
    'recibo_perdido_adocao_falhou',
    'par_bloqueado_manual_review',
    'episodio_sem_margem_envio',
    'episodio_sem_margem_envio_recheck',
    'episodio_sem_margem_envio_recheck_sem_resolucao',
)
_RE_ACHADO = re.compile(r'^[a-z_]{1,40}$')
# Faixas de segundos ate a borda (offset relativo, nunca horario).
FAIXAS = ('apos_borda', 'ate_1s', '1_a_3s', '3_a_5s', '5_a_30s',
          'acima_30s', 'sem_campo')


def _numero(valor):
    if type(valor) is bool or type(valor) not in (int, float):
        return None
    if not math.isfinite(valor) or abs(valor) > 86400:
        return None
    return float(valor)


def segundos_ate_borda(linha):
    """Offset relativo ate a borda a partir de campos ja gravados.

    Ordem: entry_s/borda_epoch menos ts_epoch; restam_s;
    decisao_antes_borda_s; menos segundos_desde_borda. Sem campo
    numerico valido, None (faixa sem_campo) -- nunca estima.
    """
    ts = _numero(linha.get('ts_epoch'))
    if ts is not None:
        for chave in ('entry_s', 'borda_epoch'):
            alvo = _numero(linha.get(chave))
            if alvo is not None and abs(alvo - ts) <= 86400:
                return alvo - ts
    for chave in ('restam_s', 'decisao_antes_borda_s'):
        valor = _numero(linha.get(chave))
        if valor is not None:
            return valor
    desde = _numero(linha.get('segundos_desde_borda'))
    if desde is not None:
        return -desde
    return None


def faixa(segundos):
    if segundos is None:
        return 'sem_campo'
    if segundos < 0:
        return 'apos_borda'
    if segundos <= 1:
        return 'ate_1s'
    if segundos <= 3:
        return '1_a_3s'
    if segundos <= 5:
        return '3_a_5s'
    if segundos <= 30:
        return '5_a_30s'
    return 'acima_30s'


def conta(linhas):
    """Agrega contagens sanitizadas; devolve dict so de contagens."""
    por_desfecho = Counter()
    por_faixa = Counter()
    desfecho_x_faixa = {}
    por_achado = Counter()
    ignoradas = 0
    for bruta in linhas:
        try:
            linha = json.loads(bruta)
        except (TypeError, ValueError):
            ignoradas += 1
            continue
        if type(linha) is not dict:
            ignoradas += 1
            continue
        desfecho = linha.get('gate_reason')
        if desfecho not in DESFECHOS:
            desfecho = linha.get('evento')
        if desfecho not in DESFECHOS:
            continue
        faixa_linha = faixa(segundos_ate_borda(linha))
        por_desfecho[desfecho] += 1
        por_faixa[faixa_linha] += 1
        desfecho_x_faixa.setdefault(desfecho, Counter())[faixa_linha] += 1
        achado = linha.get('achado')
        if type(achado) is str and _RE_ACHADO.match(achado):
            por_achado[achado] += 1
    return {
        'total': sum(por_desfecho.values()),
        'por_desfecho': {d: por_desfecho.get(d, 0) for d in DESFECHOS},
        'por_faixa_segundos_ate_borda': {
            f: por_faixa.get(f, 0) for f in FAIXAS},
        'desfecho_x_faixa': {
            d: {f: desfecho_x_faixa.get(d, Counter()).get(f, 0)
                for f in FAIXAS}
            for d in DESFECHOS},
        'por_achado': dict(sorted(por_achado.items())),
        'linhas_ignoradas': ignoradas,
    }


def main(argv=None, saida=sys.stdout):
    ap = argparse.ArgumentParser(
        description='Contagens sanitizadas de ocorrencias de borda '
                    '(issue 70), sem identificadores.')
    ap.add_argument('cycle_log', help='caminho do cycle-log.jsonl')
    args = ap.parse_args(argv)
    linhas = Path(args.cycle_log).read_text(
        encoding='utf-8', errors='replace').splitlines()
    saida.write(json.dumps(conta(linhas), sort_keys=True) + '\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
