# SIMULACAO CONTROLADA do ensaio 2 (Driver 00:54): com o mercado Forex
# FECHADO (runner ao vivo sai market_closed ANTES do gate), este modo
# chama o MESMO gate de producao (prepare_role_readings, engine/agents/
# forex_role_pipeline.py) com a janela APRENDIDA que o proprio gate
# aplica (fator 2.0 -> 30/60) e contexto de mercado simulado
# (broker_market_open=True sintetico, sem feed, sem conta, sem ordens,
# sem banco). A janela vem do COMPORTAMENTO do gate (chaves
# learned_before_min/learned_after_min do guard), NUNCA de leitura de
# fonte: se o gate parar de aplicar a janela aprendida, o script recusa
# (config_invalid, rc 2) - fail-closed. NUNCA conta como aceite ao vivo:
# a saida carrega modo='SIMULACAO_CONTROLADA' e nada e gravado. O aceite
# real continua sendo o controlador ao vivo (domingo 21:00 BRT).
# Cenarios (Driver, defeito 3 do t2): borda FUTURA usa edge+(before+-1)
# min; borda PASSADA usa edge-(after+-1) min - evento no passado recente
# continua dentro da janela after aprendida.
# rc: 0 ok, 2 config, 5 reprovado (inclusive 'sem_reason_code').
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.agents.forex_role_pipeline import prepare_role_readings  # noqa: E402
from engine.data.ff_calendar import FF_CALENDAR_URL, _week  # noqa: E402

GRADE_S = 900
FATOR_APRENDIDO = 2.0


def _ancora_estavel(edge, before, after):
    """Os 4 cenarios colocam o evento a ate (borda+1) min do as_of; se
    algum cai FORA da semana (America/New_York) do as_of, o gate responde
    calendar_unknown (fail-closed correto: evento de outra semana nao esta
    no calendario vigente). Nesse caso a ancora vai para a quarta-feira
    15:00 UTC da MESMA semana (alinhada a grade de 900s): os 4 pontos de
    borda testados contra o gate ficam identicos, sem flakiness horaria."""
    inicio, fim = _week(edge)
    antes = before * 60 + 60
    depois = after * 60 + 60
    if inicio <= edge - depois and edge + antes < fim:
        return edge, 'agora'
    semana_meio = int(inicio) + 3 * 86400 + 15 * 3600
    return semana_meio - (semana_meio % GRADE_S), 'meio_da_semana'


def _janela_aprendida():
    """Janela APRENDIDA que o gate realmente aplica (comportamento, nunca
    leitura de fonte). Retorna (before_min, after_min) ou None = recusa."""
    try:
        agora = int(__import__('time').time())
        out = prepare_role_readings(
            enabled=True, events=[], symbol='frxEURUSD', as_of_epoch=agora,
            broker_market_open=True, usd_context=None, max_age_s=300,
            tokei_factor=FATOR_APRENDIDO)
        guard = out['readings']['entry_timer']
        before = guard.get('learned_before_min')
        after = guard.get('learned_after_min')
        if (type(before) is not int or type(after) is not int
                or not 15 < before <= 60 or not 30 < after <= 120):
            return None
        return before, after
    except Exception:
        return None


def _epoch_cenario(cenario, edge, before, after):
    if cenario == 'bloqueia_antes':
        return edge + (before * 60 - 60)
    if cenario == 'libera_antes':
        return edge + (before * 60 + 60)
    if cenario == 'bloqueia_depois':
        return edge - (after * 60 - 60)
    if cenario == 'libera_depois':
        return edge - (after * 60 + 60)
    raise ValueError(cenario)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cenario', required=True,
                    choices=['bloqueia_antes', 'libera_antes',
                             'bloqueia_depois', 'libera_depois'])
    ap.add_argument('--edge-epoch', type=int, default=None)
    args = ap.parse_args()

    cfg = _janela_aprendida()
    if cfg is None:
        print(json.dumps(dict(modo='SIMULACAO_CONTROLADA',
                              status='config_invalid',
                              detail='janela_aprendida_nao_aplicada_pelo_gate')))
        return 2
    before, after = cfg
    agora = int(__import__('time').time())
    edge = (args.edge_epoch if args.edge_epoch is not None
            else (agora // GRADE_S) * GRADE_S + GRADE_S)
    edge, ancora = _ancora_estavel(edge, before, after)
    epoch = _epoch_cenario(args.cenario, edge, before, after)
    evento = dict(title='CPI (YoY)', currency='EUR', impact='High',
                  forecast='1.0%', previous='0.9%',
                  sourceURL=FF_CALENDAR_URL, source='forex_factory',
                  epoch=epoch)
    saida = prepare_role_readings(
        enabled=True, events=[evento], symbol='frxEURUSD', as_of_epoch=edge,
        broker_market_open=True, usd_context=None, max_age_s=300,
        tokei_factor=FATOR_APRENDIDO)
    guard = saida['readings']['entry_timer']
    esperado = args.cenario.startswith('bloqueia')
    bloqueou = guard.get('block_new_entries') is True
    out = dict(modo='SIMULACAO_CONTROLADA', cenario=args.cenario,
               edge_epoch=edge, evento_epoch=epoch, ancora=ancora,
               janela=dict(before_min=before, after_min=after,
                           factor=FATOR_APRENDIDO),
               gate=dict(block_new_entries=bloqueou,
                         reason_code=guard.get('reason_code')),
               esperado_bloqueio=esperado)
    if bloqueou is not esperado:
        out.update(status='reprovado', detail='desfecho_divergente')
    elif bloqueou and not guard.get('reason_code'):
        # decisão registrada: reprova se vier sem reason_code
        out.update(status='reprovado', detail='sem_reason_code')
    else:
        out.update(status='ok')
    print(json.dumps(out, ensure_ascii=False, sort_keys=True))
    return 0 if out['status'] == 'ok' else 5


if __name__ == '__main__':
    sys.exit(main())
