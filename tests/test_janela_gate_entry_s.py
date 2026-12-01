"""v22x38b (o dono/assistente, SO na update1 - PC nao muda): o gate da
janela olha a hora de INICIO do contrato (entry_s da borda), NAO a hora
da sonda/coleta. Caso real: borda 21:00 BRT (00:00 UTC, FORA da janela
Deriv 21:00:00-23:59:59 UTC) foi pulada porque a sonda do par rodou
~20:58 BRT (23:58 UTC, DENTRO). Sonda dentro + borda fora = NAO pula;
borda dentro = pula. Se a Deriv recusar mesmo assim, hotfix 5(a) ja
trata como resolved_no_buy sem HALT."""
import re
from pathlib import Path

import scripts.aceite_1_live_demo as runner
from engine.data.deriv_janela_oferta import forex_duracao_curta_bloqueada

D0 = 1_800_000_000 - (1_800_000_000 % 86400)   # 00:00:00 UTC de um dia
SONDA_DENTRO = D0 - 120                        # 23:58:00 UTC (= 20:58 BRT)
BORDA_FORA = D0                                # 00:00:00 UTC (= 21:00 BRT)
BORDA_DENTRO = D0 - 3600                       # 23:00:00 UTC (= 20:00 BRT)
JANELA = ('21:00:00', '23:59:59')


def test_sonda_dentro_borda_fora_nao_pula_pela_sonda():
    # O instante da sonda estaria bloqueado (prova do bug original)...
    assert runner._janela_deriv_forex_fechada('frxEURUSD', 900,
                                              SONDA_DENTRO) is True
    assert runner._janela_contrato_ativa(JANELA, SONDADENTRO := SONDA_DENTRO) is True
    # ...mas a borda (inicio do contrato) esta FORA: nao pula.
    assert runner._janela_deriv_forex_fechada('frxEURUSD', 900,
                                              BORDA_FORA) is False
    assert runner._janela_contrato_ativa(JANELA, BORDA_FORA) is False
    assert forex_duracao_curta_bloqueada(BORDA_FORA) is False


def test_borda_dentro_da_janela_pula():
    assert runner._janela_deriv_forex_fechada('frxEURUSD', 900,
                                              BORDA_DENTRO) is True
    assert runner._janela_contrato_ativa(JANELA, BORDA_DENTRO) is True
    assert forex_duracao_curta_bloqueada(BORDA_DENTRO) is True


def test_call_sites_do_runner_usam_entry_s_nunca_utc_da_sonda():
    # Guarda de fiacao: NENHUM call-site dos dois mecanismos de janela
    # pode voltar a avaliar o instante da sonda (utc()); todos avaliam
    # o entry_s da borda (2 _janela_deriv_forex_fechada + 4
    # _janela_contrato_ativa no runner).
    src = Path('scripts/aceite_1_live_demo.py').read_text(encoding='utf-8')
    chamadas = re.findall(
        r'(_janela_deriv_forex_fechada|_janela_contrato_ativa)\(', src)
    assert len(chamadas) == 2 + 4 + 2  # 6 call-sites + 2 defs
    for nome in ('_janela_deriv_forex_fechada', '_janela_contrato_ativa'):
        for m in re.finditer(re.escape(nome) + r'\(', src):
            trecho = src[m.start():m.start() + 240]
            if trecho.startswith(nome + '(janela, now_epoch') or \
                    trecho.startswith(nome + '(symbol, duration_s'):
                continue  # a definicao, nao um call-site
            assert 'utc()' not in trecho, (
                '%s voltou a avaliar a hora da sonda: %s'
                % (nome, trecho[:120]))
            assert 'entry_s' in trecho, (
                '%s sem entry_s no call-site: %s'
                % (nome, trecho[:120]))
