"""(g) Raio-x por operacao + verificador, e (h) versao por operacao. PURO.

O raio-x e um dict com tudo que sustenta uma operacao; o verificador aponta
inconsistencias (dado posterior ao corte, payout diferente do aceito,
resultado sem ordem, ordem duplicada). Nada aqui escreve em banco nem muda o
runner: o wiring (gravar o raio-x imutavel por operacao) e a F4. O registro
e imutavel por construcao: raiox_hash() = sha256 do JSON canonico.
"""
from __future__ import annotations

import hashlib
import json
import math
from typing import Dict, Iterable, List

CAMPOS_RAIOX = ('operacao_id', 'par', 'hora_corte', 'velas', 'noticias',
                'votos', 'payout_cotado', 'payout_aceito', 'duracao_s',
                'resposta_deriv', 'resultado', 'versao')


def _canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=True, allow_nan=False).encode('ascii')


def raiox_hash(raiox: dict) -> str:
    return hashlib.sha256(_canon(raiox)).hexdigest()


def versao_operacao(*, flags: Dict[str, bool], prompt_hash: str,
                    pesos: Dict[str, float], code_hash: str) -> dict:
    """(h) versao por operacao: flags ligadas, hash do prompt, pesos e
    code_hash, com um hash unico da combinacao."""
    corpo = {'flags': {k: bool(v) for k, v in sorted(flags.items())},
             'prompt_hash': str(prompt_hash),
             'pesos': {k: float(v) for k, v in sorted(pesos.items())},
             'code_hash': str(code_hash)}
    return dict(corpo, versao_hash=hashlib.sha256(_canon(corpo)).hexdigest())


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def verifica_raiox(raiox: dict) -> List[str]:
    """Lista de problemas (vazia = consistente). Codigos estaveis:
    campo_ausente:<c>, dado_futuro:vela, dado_futuro:noticia,
    payout_divergente, resultado_sem_ordem."""
    p: List[str] = []
    for c in CAMPOS_RAIOX:
        if c not in raiox:
            p.append('campo_ausente:' + c)
    corte = raiox.get('hora_corte')
    if _num(corte):
        for v in raiox.get('velas') or []:
            if not _num(v.get('epoch')) or v['epoch'] > corte:
                p.append('dado_futuro:vela')
                break
        for n in raiox.get('noticias') or []:
            if not _num(n.get('disponivel_em')) or n['disponivel_em'] > corte:
                p.append('dado_futuro:noticia')
                break
    pc, pa = raiox.get('payout_cotado'), raiox.get('payout_aceito')
    if _num(pc) and _num(pa) and abs(pc - pa) > 1e-9:
        p.append('payout_divergente')
    if raiox.get('resultado') is not None and not (
            raiox.get('resposta_deriv') or {}).get('contract_id'):
        p.append('resultado_sem_ordem')
    return p


def ordens_duplicadas(raioxs: Iterable[dict]) -> List[str]:
    """IDs de operacao repetidos ou mesmo contract_id em duas operacoes."""
    vistos_op, vistos_ct, dup = set(), {}, []
    for r in raioxs:
        oid = r.get('operacao_id')
        if oid in vistos_op:
            dup.append('operacao_repetida:%s' % oid)
        vistos_op.add(oid)
        cid = (r.get('resposta_deriv') or {}).get('contract_id')
        if cid is not None:
            if cid in vistos_ct and vistos_ct[cid] != oid:
                dup.append('contrato_em_duas_operacoes:%s' % cid)
            vistos_ct.setdefault(cid, oid)
    return dup
