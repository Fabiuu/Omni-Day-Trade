"""Criterio puro de desligamento de flag (fase 0, F3) - SEM wiring, SEM DDL.

Funcao pura: recebe agregados do periodo flag-on e do baseline do MESMO
segmento (par, horario) e devolve a decisao + aviso. Nao le banco, nao
le env, nao escreve nada. O switching real (F4) e decisao do dono sobre
o diff; esta fatia so padroniza o criterio e o texto do aviso.

Regra (ordem vigente): desligar quando a amostra e suficiente
(n_ops >= 30 OU dias >= 3) E a performance ficou PIOR que o baseline
POR MARGEM ESTATISTICA: diferenca maior que K erros-padrao
(K parametrizado, default 1) — forma mais simples do criterio de
confianca pedido na ordem (unilateral, um parametro). EV medio: erro-
padrao da media (ev_std / sqrt(n)) quando o desvio e informado; senao,
taxa de acerto binomial (se = sqrt(p*(1-p)/n)). Sem margem, 55% vs 56%
com 30 ops desligaria por ruido — com margem, mantem ligada.
Religar so com OK do dono (fora desta funcao).

Fail-closed: entrada invalida (contagem negativa, taxa fora de [0,1],
valor nao finito) levanta ValueError; sem baseline comparavel a decisao
e 'amostra_insuficiente' (nunca desliga no escuro).
"""
import math
from typing import Optional

# Limites da ordem vigente (>= 30 operacoes OU >= 3 dias de amostra).
MIN_OPS = 30
MIN_DIAS = 3

DECISAO_DESLIGAR = 'desligar'
DECISAO_MANTER = 'manter'
DECISAO_AMOSTRA_INSUFICIENTE = 'amostra_insuficiente'


def _valida_contagem(nome: str, valor: int) -> None:
    if isinstance(valor, bool) or not isinstance(valor, int) or valor < 0:
        raise ValueError(f'{nome}_invalido')


def _valida_taxa(nome: str, valor: float) -> None:
    if not isinstance(valor, (int, float)) or isinstance(valor, bool):
        raise ValueError(f'{nome}_invalida')
    if not math.isfinite(valor) or valor < 0.0 or valor > 1.0:
        raise ValueError(f'{nome}_invalida')


def _valida_real(nome: str, valor: Optional[float]) -> None:
    if valor is None:
        return
    if not isinstance(valor, (int, float)) or isinstance(valor, bool):
        raise ValueError(f'{nome}_invalido')
    if not math.isfinite(valor):
        raise ValueError(f'{nome}_invalido')


def avalia_criterio_desligar(
    *,
    n_ops_flag: int,
    dias_flag: int,
    n_ops_baseline: int,
    taxa_acerto_flag: float,
    taxa_acerto_baseline: float,
    ev_flag: Optional[float] = None,
    ev_baseline: Optional[float] = None,
    ev_std_flag: Optional[float] = None,
    flag: Optional[str] = None,
    segmento: Optional[str] = None,
    min_ops: int = MIN_OPS,
    min_dias: int = MIN_DIAS,
    k_erros_padrao: float = 1.0,
) -> dict:
    """Avalia o criterio de desligamento para UM segmento (par, horario).

    Entradas: agregados do periodo com a flag ligada e do baseline do
    mesmo segmento. taxa_* em [0,1]; ev_* = EV medio por operacao
    (opcional; quando ausente a performance e medida so pela taxa).
    Saida: {'decisao', 'aviso', 'motivo'} - decisao em
    ('desligar', 'manter', 'amostra_insuficiente'); aviso e o texto
    pronto para o dono quando a decisao e 'desligar', senao None.
    """
    _valida_contagem('n_ops_flag', n_ops_flag)
    _valida_contagem('dias_flag', dias_flag)
    _valida_contagem('n_ops_baseline', n_ops_baseline)
    _valida_contagem('min_ops', min_ops)
    _valida_contagem('min_dias', min_dias)
    _valida_taxa('taxa_acerto_flag', taxa_acerto_flag)
    _valida_taxa('taxa_acerto_baseline', taxa_acerto_baseline)
    _valida_real('ev_flag', ev_flag)
    _valida_real('ev_baseline', ev_baseline)
    _valida_real('ev_std_flag', ev_std_flag)
    if ev_std_flag is not None and ev_std_flag < 0:
        raise ValueError('ev_std_flag_invalido')
    _valida_real('k_erros_padrao', k_erros_padrao)
    if k_erros_padrao < 0:
        raise ValueError('k_erros_padrao_invalido')

    rotulo = 'flag'
    if flag and segmento:
        rotulo = f'{flag} em {segmento}'
    elif flag:
        rotulo = str(flag)
    elif segmento:
        rotulo = str(segmento)

    amostra_suficiente = (n_ops_flag >= min_ops) or (dias_flag >= min_dias)
    if not amostra_suficiente:
        return {
            'decisao': DECISAO_AMOSTRA_INSUFICIENTE,
            'aviso': None,
            'motivo': f'amostra pequena ({n_ops_flag} ops, {dias_flag} dias; '
                      f'precisa >= {min_ops} ops ou >= {min_dias} dias)',
        }

    if n_ops_baseline == 0:
        # Sem baseline do mesmo segmento nao ha comparacao: nunca desliga no escuro.
        return {
            'decisao': DECISAO_AMOSTRA_INSUFICIENTE,
            'aviso': None,
            'motivo': 'baseline do segmento sem operacoes; sem comparacao',
        }

    # Performance com margem: pior por MAIS de K erros-padrao.
    # EV com desvio informado -> erro-padrao da media; senao binomial.
    if (ev_flag is not None and ev_baseline is not None
            and ev_std_flag is not None):
        diff = ev_baseline - ev_flag
        se = ev_std_flag / math.sqrt(n_ops_flag)
        metrica = (f'EV {ev_flag:+.4f} vs baseline {ev_baseline:+.4f} '
                   f'(diff {diff:+.4f}, se {se:.4f}, k {k_erros_padrao:g}); '
                   f'taxa {taxa_acerto_flag:.1%} vs {taxa_acerto_baseline:.1%}')
    else:
        diff = taxa_acerto_baseline - taxa_acerto_flag
        se = math.sqrt(taxa_acerto_flag * (1 - taxa_acerto_flag) / n_ops_flag)
        metrica = (f'taxa {taxa_acerto_flag:.1%} vs baseline '
                   f'{taxa_acerto_baseline:.1%} (diff {diff:+.3f}, '
                   f'se {se:.3f}, k {k_erros_padrao:g})')

    margem = k_erros_padrao * se
    if se == 0:
        # Sem variancia observada: qualquer diferenca positiva e clara.
        pior_com_margem = diff > 0
    else:
        pior_com_margem = diff > margem

    if not pior_com_margem:
        return {
            'decisao': DECISAO_MANTER,
            'aviso': None,
            'motivo': f'performance nao piorou com margem ({metrica})',
        }

    aviso = (f'DESLIGAR {rotulo}: amostra suficiente ({n_ops_flag} ops, '
             f'{dias_flag} dias) e performance PIOR que o baseline do mesmo '
             f'segmento ({metrica}). Religar so com OK do dono.')
    return {
        'decisao': DECISAO_DESLIGAR,
        'aviso': aviso,
        'motivo': f'criterio atingido ({metrica})',
    }
