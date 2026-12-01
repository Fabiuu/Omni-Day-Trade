# f9w (decisão registrada): switch -EdgeSemGpu ADITIVO e OFF por padrao no
# launcher; --disable-gpu fica FORA do bloco -OtimizarNavegador (medicao
# separada de RAM+CPU, decisão registrada: so adotar com saldo positivo).
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LAUNCH = (REPO / 'ops' / 'painel' / 'iniciar-painel.ps1').read_text(
    encoding='utf-8-sig')


def test_switch_edge_sem_gpu_existe_antes_de_estatico_dir():
    assert '[switch]$EdgeSemGpu,' in LAUNCH
    assert LAUNCH.index('[switch]$EdgeSemGpu,') < LAUNCH.index(
        "[string]$EstaticoDir=''")


def test_disable_gpu_fora_do_bloco_otimizar_navegador():
    seg = LAUNCH.split('if($OtimizarNavegador){', 1)[1]
    bloco = seg.split("'--renderer-process-limit=1')", 1)[0]
    assert '--disable-gpu' not in bloco
    assert LAUNCH.index('if($EdgeSemGpu)') > LAUNCH.index(
        "'--renderer-process-limit=1')")


def test_disable_gpu_aplicado_antes_do_start_process():
    assert "if($EdgeSemGpu){$navArgs=$navArgs+'--disable-gpu'}" in LAUNCH
    assert LAUNCH.index('if($EdgeSemGpu)') < LAUNCH.index(
        '$nav=Start-Process -FilePath $exe')
