"""Adaptador puro opt-in DEMO. Nove votos iguais, sem I/O ou ordens."""
from engine.agents.forex_context_roles import atlas_context, tokei_context


def prepare_role_readings(*, enabled, events, symbol, as_of_epoch, broker_market_open, usd_context, max_age_s, extra_symbols=None, official_gate=None, vol_gate=None, tokei_factor=1.0, conta=None):
    # Widen only. Invalid input cannot shrink the legacy 15/30 window.
    import math
    factor = (float(tokei_factor) if type(tokei_factor) in (int, float)
              and math.isfinite(tokei_factor) else 1.0)
    factor = max(1.0, min(2.0, factor))
    before = int(math.ceil(15 * factor))
    after = int(math.ceil(30 * factor))
    guard = tokei_context(enabled=enabled, events=events, symbol=symbol,
                          as_of_epoch=as_of_epoch, broker_market_open=broker_market_open,
                          before_min=before, after_min=after, extra_symbols=extra_symbols)
    if enabled and factor > 1.0:
        guard = dict(guard, learned_before_min=before, learned_after_min=after,
                     learned_window_factor=factor)
    # Kwarg ADITIVO official_gate (calendario oficial ECB/FOMC/BEA): default
    # None = byte-identico. Bloqueio oficial soma ao guard, nunca o libera.
    if (enabled and type(official_gate) is dict
            and official_gate.get('block_new_entries') is True
            and guard.get('block_new_entries') is not True):
        guard = dict(guard, block_new_entries=True,
                     reason_code=official_gate.get('reason_code') or 'official_calendar',
                     rationale='Calendario oficial (ECB/FOMC/BEA) bloqueia entrada na janela')
    # Sem NENHUM calendario (FF fora/velho E nenhuma fonte oficial viva): o
    # guard ja bloqueia (calendar_unknown); aqui so troca o motivo para o
    # painel mostrar o alerta explicito. Nunca libera.
    if (enabled and type(official_gate) is dict
            and guard.get('reason_code') == 'calendar_unknown'
            and official_gate.get('sources') == []):
        guard = dict(guard, reason_code='calendars_unavailable',
                     rationale='Nenhum calendario disponivel (FF e oficiais fora ou velhos): entrada bloqueada')
    # Kwarg ADITIVO vol_gate (Raiden aprende, decisão registrada): bloqueio
    # tighten-only por volatilidade alta (historico perdendo na faixa,
    # amostra minima). Soma ao guard, NUNCA libera; None = legado
    # byte-identico. Motivo vai junto para o diario/painel.
    if (enabled and type(vol_gate) is dict
            and vol_gate.get('block_new_entries') is True
            and guard.get('block_new_entries') is not True):
        guard = dict(guard, block_new_entries=True,
                     reason_code=vol_gate.get('reason_code') or 'raiden_vol_alta',
                     rationale=vol_gate.get('rationale'))
    # Calendario desconhecido/indisponivel (incl. moeda fora da cobertura
    # do calendario): em DEMO vira AVISO visivel, nao bloqueio - o campo
    # DEMO nao para por falta de calendario. Em REAL (e conta ausente/
    # desconhecida, fail-closed) o bloqueio se mantem. Noticia High
    # conhecida, mercado fechado/desconhecido e gate oficial/volatilidade
    # seguem bloqueando nas duas contas.
    if (conta == 'DEMO' and guard.get('block_new_entries') is True
            and guard.get('reason_code') in ('calendar_unknown',
                                             'calendars_unavailable')):
        guard = dict(guard, block_new_entries=False,
                     aviso_calendario=True,
                     rationale=(str(guard.get('rationale') or '')
                                + ' [aviso DEMO: calendario sem cobertura/'
                                  'indisponivel nao bloqueia; em REAL '
                                  'bloquearia]').strip())
    probe = atlas_context(enabled=enabled, usd_context=usd_context, symbol=symbol,
                          proposed_direction='CALL', confidence=0.5, max_adjustment=0,
                          as_of_epoch=as_of_epoch, max_age_s=max_age_s)
    reading = dict(agent='analyst_context_score', role='confidence_modifier',
                   enabled=enabled, direction=None, calibrated=False,
                   available=probe['available'], label='PROXY',
                   usd_return=usd_context['return'] if probe['available'] else None,
                   reason='context_available' if probe['available'] else probe['reason'],
                   rationale='Contexto USD PROXY, sem voto próprio; ajuste após direção consolidada')
    return dict(enabled=enabled, block_new_entries=guard['block_new_entries'],
                readings={'entry_timer': guard, 'analyst_context_score': reading})


def apply_role_confidence(*, enabled, usd_context, symbol, direction, confidence, max_adjustment, as_of_epoch, max_age_s, currency_context=None, indices_context=None, indices_peso=None):
    """Ajusta apenas confiança consolidada após escolher direção, sem voto próprio.
    Kwarg ADITIVO currency_context (v22x36f item 7): forca por moeda
    para pares sem USD; default None = legado byte-identico.
    Kwargs ADITIVOS indices_context/indices_peso (v22x36f, assistente
    14:11): risk-on/off dos indices no Atlas com peso aprendido baixo,
    dentro do teto; default None = legado byte-identico."""
    return atlas_context(enabled=enabled, usd_context=usd_context, symbol=symbol,
                         proposed_direction=direction, confidence=confidence,
                         max_adjustment=max_adjustment, as_of_epoch=as_of_epoch,
                         max_age_s=max_age_s, currency_context=currency_context,
                         indices_context=indices_context, indices_peso=indices_peso)
