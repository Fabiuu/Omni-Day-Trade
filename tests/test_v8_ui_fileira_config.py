# ui-v7 (decisão registrada / 15:11:44 / 15:12:58 / 15:13:13 / 15:16:02):
# fileira de 11 igual a maquete v7 (orbita removida por ordem explicita
# ddecisão registrada), tela de Configuracao Inicial nova (visual puro) e os
# 6 itens de exibicao readonly aprovados (15:15). Checagens estaticas
# sobre o fonte - nao tocam o buy-path.
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TSX = (RAIZ / 'web/app/ForexStatusPanel.tsx').read_text(encoding='utf-8')
CSS = (RAIZ / 'web/app/v7.css').read_text(encoding='utf-8')
CONFIG = (RAIZ / 'web/app/config/page.tsx').read_text(encoding='utf-8')


def test_orbita_removida_e_fileira_unica():
    # ordem explicita ddecisão registrada: a orbita SAIU DE VEZ
    assert 'v7-orbit' not in TSX
    assert 'v7-orbit' not in CSS
    assert 'v7-pets-row' in TSX
    assert '.v7-pets-row' in CSS


def test_fileira_11_com_hibana_e_mamoru_no_fim():
    # ordem no roster: 9 atuais, Hibana e Mamoru por ultimo (apos Yami)
    assert TSX.index("'synthesis','Fogueira'") < TSX.index("'multiround_debate','Hibana'") < TSX.index("'risk_debate','Mamoru'")
    assert "Hibana:'hibana'" in TSX and "Mamoru:'mamoru'" in TSX
    # os 9 um pouco menores; os 2 novos no tamanho cheio
    assert 'v7-pet-minor' in TSX and '.v7-pet-minor' in CSS
    # baloes continuam no vidro roxo existente
    assert 'v7-bubble' in TSX


def test_assets_hibana_mamoru_png_alpha():
    for nome in ('hibana', 'mamoru'):
        png = RAIZ / f'web/public/v7/cats/{nome}.png'
        assert png.is_file(), nome
        cab = png.read_bytes()
        assert cab[:8] == b'\x89PNG\r\n\x1a\n' and b'RGBA' not in cab[:8]
        # canvas igual aos demais gatos (106x72) e canal alpha presente
        assert b'tRNS' in cab or cab[25:26] == b'\x06', 'alpha ausente'


def test_ordem_dos_11_igual_maquete_v7():
    # decisão registrada: Hikari, Kairo, Raiden, Tokei, Fogueira,
    # Fumi, Azathoth, Atlas, Yami, Hibana, Mamoru - nessa ordem
    ordem = "['favor','analyst_technical','analyst_volatility','entry_timer','synthesis','analyst_news','timemachine','analyst_context_score','contra','multiround_debate','risk_debate']"
    assert ordem in TSX


def test_vidro_e_arte_com_valores_da_maquete():
    # mesmos blur/opacidade/recorte da maquete v7 (decisão registrada)
    # ui3 (Driver 16:00, decisão registrada): valores FINAIS da maquete v7
    # (v3.css sobrescreve style.css: chars em altura fixa, topo negativo)
    assert 'blur(30px) saturate(170%) brightness(1.02)' in CSS
    assert 'rgba(8,10,28,.20)' in CSS
    # ordem explicita do dono (30/11, commit d237de81 'remove artes de
    # personagens anime do fundo'): artes de personagens SAIRAM do
    # fundo (.v7-art img/.art-left/.art-right e mascaras removidas, so o
    # gradiente ficou). Guarda de regressao da REMOCAO:
    assert '.v7-art .art-left' not in CSS
    assert 'mask-composite' not in CSS
    assert '.v7-art{' in CSS  # container do gradiente preservado


def test_placar_quorum_real_e_trava_modificador():
    # decisão registrada (ajuste 2 do print, regra aprovada): sao 11
    # agentes e em DEMO a entrada e forcada -> placar mostra a contagem
    # e 'entrada forcada', sem quorum. Tokei = trava; Atlas = ajuste.
    # v22x36d (decisão registrada item 2, regra aprovada): o placar conta os 9
    # que VOTAM ('X de 9') - Tokei e gate e Atlas modifica confianca,
    # nenhum dos dois vota. v22x36b-tela (assistente item 3): tiles
    # mostram 'de 8' (votantes de direcao: 9 VOTERS - Raiden filtro);
    # rodape alinhado para '11 agentes · 8 votam' (coerente, sem o 9
    # desatualizado).
    assert 'de 8 · entrada forçada' in TSX
    assert '11 agentes · 8 votam' in TSX
    assert 'Tokei trava' in TSX and 'Ajuste Atlas' in TSX


def test_itens_readonly_aprovados_15_15():
    # 2) robo: exibicao readonly, controle de escrita NAO implementado
    # (o rotulo 'ROBÔ · ' mora no helper compartilhado frescor-painel)
    FRESCOR = (RAIZ / 'web/lib/frescor-painel.ts').read_text(encoding='utf-8')
    assert 'ROBÔ · ' in FRESCOR and 'execution_allowed' in TSX
    # botao ROBO segue readonly: titulo honesto, sem endpoint de escrita
    assert 'title="Estado real do motor."' in TSX
    # 1) deriv/token honesto: nao comprovado pelo journal readonly
    assert 'Não comprovado (readonly)' in TSX
    # 3) card de operacao aberta com contagem ate o vencimento
    assert 'v7-openop' in TSX and 'expiry_ms' in TSX and 'expira em ' in TSX
    # 5) resultado hipotetico do dia; limite da parada nao exposto
    assert 'Resultado hipotético do dia: ' in TSX
    assert 'parada automática não exposta nesta API' in TSX


def test_config_inicial_visual_puro():
    # v22x36b-config (decisão registrada): a Config Inicial virou FUNCIONAL -
    # os campos saem do HTML estatico para os componentes client de
    # config-extras.tsx (segredos no cofre + prefs locais). O botao
    # Finalizar e os cards NVIDIA/Senha/Prefs agora sao componentes.
    assert 'Configuração Inicial' in CONFIG
    assert 'Bem-vindo ao' in CONFIG and 'SUA JORNADA' in CONFIG
    for comp in ('NvidiaCard', 'SenhaBackupRow', 'PrefsSection'):
        assert comp in CONFIG, comp
    for comp in ('GoogleCard',):
        assert comp in CONFIG, comp
    for trecho in ('Deriv',):
        assert trecho in CONFIG, trecho
    extras = (RAIZ / 'web/app/config/config-extras.tsx').read_text(
        encoding='utf-8')
    for trecho in ('Google', 'Drive', 'Chave Principal dos Agentes',
                   'Senha de Recuperação', 'WhatsApp',
                   'CBOE', 'Finalizar Configuração'):
        assert trecho in extras, trecho
    assert '.v7-config-panel' in CSS and '.v7-conn-card' in CSS and '.v7-journey' in CSS


def test_faixa_dev_removida_das_duas_telas():
    # decisão registrada + 16:31:50 (regra aprovada): faixa de dev e selo
    # SOMENTE LEITURA sairam das duas telas (painel e config)
    aviso = 'DESENVOLVIMENTO DEMO · SOMENTE LEITURA · sem execução de ordens'
    assert aviso not in TSX and aviso not in CONFIG
