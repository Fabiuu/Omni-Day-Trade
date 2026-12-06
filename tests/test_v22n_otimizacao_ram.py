# coding: utf-8
"""v22n f9o (decisão registrada + corte do registro:56): otimizacoes
de RAM SEM cortar funcionalidade, medicao antes/depois pelo Driver
(pos-teste 5, decisão registrada). Launcher: -OtimizarNavegador ADITIVO
OFF por padrao. Painel: polling pausado com a janela oculta.
"""
import pathlib

REPO = pathlib.Path(__file__).resolve().parent.parent
LAUNCH = (REPO / 'ops' / 'painel' / 'iniciar-painel.ps1').read_text(
    encoding='utf-8-sig')
TSX = (REPO / 'web' / 'app' / 'ForexStatusPanel.tsx').read_text()


def test_switch_aditivo_off_por_padrao():
    assert '[switch]$OtimizarNavegador' in LAUNCH
    # switch PS nao tipado = default desligado; comportamento antigo
    # preservado no caminho sem a chave
    assert "$navArgs=@('--new-window',$url)" in LAUNCH


def test_flags_do_dono_presentes():
    # decisão registrada: --app em perfil limpo, sem extensoes,
    # disable-features de background, sem prefetch,
    # --renderer-process-limit=1
    assert '"--app=$url"' in LAUNCH
    assert "'--disable-extensions'" in LAUNCH
    assert "'--disable-background-networking'" in LAUNCH
    assert "--disable-features=BackgroundSync" in LAUNCH
    assert "'--renderer-process-limit=1'" in LAUNCH
    # perfil dedicado segue aplicado tambem no modo otimizado
    bloco = LAUNCH.split('if($OtimizarNavegador){', 1)[1]
    assert '"--user-data-dir=$PerfilDir"' in bloco.split('}')[0]


def test_polling_pausa_com_janela_oculta_e_retoma():
    # decisão registrada: polling pausado quando minimizada; retoma no
    # foco (refresh imediato no visibilitychange). Os DOIS loops.
    # f9w (decisão registrada): intervalo por env de build; o DEFAULT de
    # 5000 ms e o comportamento (pausa oculta, retoma no foco) seguem
    # pinados.
    # Disk IO 06/12: sem status (desconectado), o intervalo e o longo
    # (POLL_DESCONECTADO_MS, 30 s) ate o status voltar; com dado, o
    # base FX_POLL_MS. A guarda de janela oculta segue nos DOIS loops.
    assert TSX.count("setInterval(()=>{if(!document.hidden)refresh();},intervaloPoll(temStatus,FX_POLL_MS))") == 2
    assert 'NEXT_PUBLIC_PAINEL_POLL_MS) || 5000' in TSX
    assert TSX.count("document.addEventListener('visibilitychange',visivel)") == 2
    assert TSX.count('document.hidden') >= 4
    # sem render loop continuo
    assert 'requestAnimationFrame' not in TSX
