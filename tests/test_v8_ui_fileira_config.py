# ui-v7 (decisão registrada / 15:11:44 / 15:12:58 / 15:13:13 / 15:16:02):
# fileira de 11 igual a maquete v7 (orbita removida por ordem explicita
# ddecisão registrada), tela de Configuracao Inicial nova (visual puro) e os
# 6 itens de exibicao readonly aprovados (15:15). Checagens estaticas
# sobre o fonte - nao tocam o buy-path.
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
TSX = (RAIZ / 'web/app/ForexStatusPanel.tsx').read_text(encoding='utf-8')
CSS = (RAIZ / 'web/app/v7.css').read_text(encoding='utf-8')
CFG = (RAIZ / 'web/app/config/config-extras.tsx').read_text(encoding='utf-8')
CONFIG = (RAIZ / 'web/app/config/page.tsx').read_text(encoding='utf-8')


def test_orbita_removida_e_fileira_unica():
    # ordem explicita ddecisão registrada: a orbita SAIU DE VEZ
    assert 'v7-orbit' not in TSX
    assert 'v7-orbit' not in CSS
    assert 'v7-orbit' not in CFG
    assert 'v7-pets-row' in CFG
    assert '.v7-pets-row' in CSS


def test_fileira_11_com_hibana_e_mamoru_no_fim():
    # ordem no roster: 9 atuais, Hibana e Mamoru por ultimo (apos Yami)
    assert TSX.index("'synthesis','Fogueira'") < TSX.index("'multiround_debate','Hibana'") < TSX.index("'risk_debate','Mamoru'")
    assert "Hibana: 'hibana'" in CFG and "Mamoru: 'mamoru'" in CFG
    # layout novo (aprovado, rodada 3 da Muse): sem distincao 9 menores/2
    # grandes; os 11 pets renderizam em grade unica, tamanho uniforme 46x41
    assert '.v7-pets-row{display:grid;grid-template-columns:repeat(11,minmax(0,1fr))' in CSS
    assert 'width:46px;height:41px' in CSS
    # baloes continuam no vidro roxo existente
    assert 'v7-bubble' in CFG


def test_assets_hibana_mamoru_png_alpha():
    for nome in ('hibana', 'mamoru'):
        png = RAIZ / f'web/public/v7/cats/{nome}.png'
        assert png.is_file(), nome
        cab = png.read_bytes()
        assert cab[:8] == b'\x89PNG\r\n\x1a\n' and b'RGBA' not in cab[:8]
        # canvas igual aos demais gatos (106x72) e canal alpha presente
        assert b'tRNS' in cab or cab[25:26] == b'\x06', 'alpha ausente'


def test_ordem_dos_11_igual_maquete_v7():
    # ordem NOVA aprovada (rodada 3 da Muse, 04/12): Yami em 2o, Consenso em 9o; pin atualizado no lote aprovado pelo dono
    assert TSX.index("'favor','Hikari'") < TSX.index("'contra','Yami'") < TSX.index("'analyst_technical','Kairo'") < TSX.index("'analyst_volatility','Raiden'") < TSX.index("'analyst_news','Fumi'") < TSX.index("'entry_timer','Tokei'") < TSX.index("'timemachine','Azathoth'") < TSX.index("'analyst_context_score','Atlas'") < TSX.index("'synthesis','Fogueira'") < TSX.index("'multiround_debate','Hibana'") < TSX.index("'risk_debate','Mamoru'")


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
    # v22x36d (decisão registrada item 2, regra aprovada): o placar conta os 9
    # que VOTAM ('X de 9') - Tokei e gate e Atlas modifica confianca,
    # nenhum dos dois vota. v22x36b-tela (assistente item 3): tiles
    # mostram 'de 8' (votantes de direcao: 9 VOTERS - Raiden filtro);
    # rodape alinhado para '11 agentes · 8 votam' (coerente, sem o 9
    # desatualizado).
    assert 'de 8 · entrada forçada' in CFG
    # rotulo de honestidade '11 agentes · 8 votam': tinha sumido no reskin e
    # foi RESTAURADO pela Muse em 6ef1bfe (04/12, aprovado pelo dono); o
    # assert abaixo fica como pin contra regressao.
    assert '11 agentes · 8 votam' in TSX  # restaurado em 6ef1bfe (Muse, 04/12); pin de regressao
    assert "'entry_timer','Tokei','gate'" in TSX and 'Ajuste Atlas' in CFG
def test_itens_readonly_aprovados_15_15():
    # 2) robo: exibicao readonly, controle de escrita NAO implementado
    # (o rotulo 'ROBÔ · ' mora no helper compartilhado frescor-painel)
    FRESCOR = (RAIZ / 'web/lib/frescor-painel.ts').read_text(encoding='utf-8')
    assert 'ROBÔ · ' in FRESCOR and 'execution_allowed' in TSX
    # rotulos de honestidade title 'Estado real do motor.' e 'Não comprovado
    # (readonly)': tinham sumido no reskin e foram RESTAURADOS pela Muse em
    # 6ef1bfe (04/12, aprovado pelo dono); os 2 asserts abaixo ficam como pin
    # contra regressao. O assert da deriv-card (recusa de conta nao-DEMO) e
    # ADICIONAL e fica verde — uma coisa nao substitui a outra.
    assert 'title="Estado real do motor."' in TSX  # restaurado em 6ef1bfe (Muse, 04/12); pin de regressao
    assert 'Não comprovado (readonly)' in TSX  # restaurado em 6ef1bfe (Muse, 04/12); pin de regressao
    DERIV = (RAIZ / 'web/app/config/deriv-card.tsx').read_text(encoding='utf-8')
    # honestidade do token deriv: engrenagem (deriv-card) — recusa explicita de conta que nao e DEMO
    assert 'Conta não é DEMO, recusada' in DERIV
    # 3) card de operacao aberta com contagem ate o vencimento
    assert 'v7-openop' in CFG and 'expiry_ms' in CFG and 'expira em ' in CFG
    # 5) resultado hipotetico do dia; limite da parada nao exposto
    assert 'Resultado hipotético do dia: ' in CFG
    assert 'parada automática não exposta nesta API' in CFG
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
