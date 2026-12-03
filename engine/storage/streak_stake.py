"""Item 15 (ordem registrada 03/12): redutor de stake por streak de perdas.

Apos 3 perdas consecutivas (ops DEMO liquidadas won/lost, mais recente
primeiro), o stake cai pela METADE ate a ULTIMA das duas janelas: 1 hora
E 5 edges (ops liquidadas) contados da ativacao (a 3a perda do streak) -
so volta ao base quando as DUAS passaram. NUNCA aumenta (sem martingale):
a saida e sempre <= stake base. Piso US$0,35: metade abaixo do piso =
piso, com stake_piso_minimo=True no journal (de->para). Uma vitoria
quebra o streak e levanta a reducao.

Flag ODT_FLAG_STREAK_STAKE: default DESLIGADA - EXCECAO explicita ao
framework flags_episodio (ODT_FLAG_* nasce LIGADA), excecao aprovada
05:52:36 e registrada 03/12; valor invalido = RECUSA o episodio (regra
do framework mantida). DEMO only: no REAL quem valida e o guard.

Leitura fail-closed: erro lendo as ops = stake base INALTERADO (o
comportamento anterior segue byte-identico) + falha registrada.
"""
import os

from engine.data.falha_memoria import registra_falha

FLAG_STREAK_STAKE = 'ODT_FLAG_STREAK_STAKE'
STREAK_GATILHO = 3
JANELA_S = 3600
JANELA_EDGES = 5
PISO_USD = 0.35

_VALORES_ON = ('1', 'true', 'yes', 'on')
_VALORES_OFF = ('0', 'false', 'no', 'off')


def le_flag_streak_stake(env=None):
    """Le a flag do redutor. DESLIGADA por padrao (excecao explicita ao
    framework - ver FLAGS_DEFAULT_DESLIGADA em flags_episodio.py).

    Valor invalido = ValueError('flag_invalida_...'): o episodio e
    RECUSADO (regra do framework, mantida para esta excecao).
    """
    environ = os.environ if env is None else env
    bruto = environ.get(FLAG_STREAK_STAKE)
    if bruto is None:
        return False
    valor = str(bruto).strip().lower()
    if valor in _VALORES_ON:
        return True
    if valor in _VALORES_OFF:
        return False
    raise ValueError('flag_invalida_%s=%r' % (FLAG_STREAK_STAKE, bruto))


def _streak_ativo(conn, *, agora):
    """{'streak', 'ativacao_s', 'edges'} se a reducao esta ativa; None.

    Ativacao = liquidacao da 3a perda do streak atual. Reducao ativa
    ate a ULTIMA das janelas: passou 1h E 5 edges = levanta. Erro de
    leitura = None (fail-closed, stake inalterado).
    """
    try:
        rows = conn.execute(
            'SELECT o.id, o.status, o.epoch_open, o.duration_s'
            ' FROM orders o JOIN decisions d ON d.id = o.decision_id'
            " WHERE d.conta = 'DEMO' AND o.status IN ('won','lost')"
            ' ORDER BY (o.epoch_open + o.duration_s) DESC, o.id DESC'
            ' LIMIT 64').fetchall()
    except Exception as exc:
        registra_falha('streak_stake_leitura', exc)
        return None
    streak = 0
    for r in rows:
        if r[1] == 'lost':
            streak += 1
        else:
            break
    if streak < STREAK_GATILHO:
        return None
    # rows vem DESC (mais recente primeiro): a perda em que o streak
    # CHEGOU a 3 (a 3a em ordem cronologica) e rows[streak - 3].
    ativ = rows[streak - STREAK_GATILHO]
    ativ_s = float(ativ[2]) + float(ativ[3])
    edges = 0
    for r in rows:
        s = float(r[2]) + float(r[3])
        if s > ativ_s or (s == ativ_s and int(r[0]) > int(ativ[0])):
            edges += 1
    if agora - ativ_s >= JANELA_S and edges >= JANELA_EDGES:
        return None
    return {'streak': streak, 'ativacao_s': ativ_s, 'edges': edges}


def aplica(conn, stake_base, *, agora, log=None, symbol=None):
    """Stake efetivo (str '%.2f') com a reducao do item 15, ou o base.

    Reduzido != base: journal de->para via log (gate_reason
    'streak_stake', stake_de/stake_para, streak_perdas,
    stake_piso_minimo). NUNCA devolve acima do base.
    """
    try:
        base = float(stake_base)
    except (TypeError, ValueError):
        return stake_base
    info = _streak_ativo(conn, agora=float(agora))
    if info is None:
        return stake_base
    piso = False
    efetivo = base / 2.0
    if efetivo < PISO_USD:
        efetivo = PISO_USD
        piso = True
    efetivo = min(base, efetivo)
    saida = '%.2f' % efetivo
    if saida != str(stake_base) and callable(log):
        log(symbol=symbol, approved=False, gate_reason='streak_stake',
            cycle_id=None, stake_de=str(stake_base), stake_para=saida,
            streak_perdas=info['streak'], stake_piso_minimo=piso)
    return saida
