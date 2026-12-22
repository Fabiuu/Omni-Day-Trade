"""v22x37zz5: a bandeja instalada (omni-tray.ps1) mostra o aviso de queda
sozinha, sem config manual, lendo o MESMO arquivo que o continuo grava."""
import json
import re
from pathlib import Path

from engine import reporting_desempenho as rd

RAIZ = Path(__file__).resolve().parent.parent


def _tray():
    return (RAIZ / 'ops/painel/omni-tray.ps1').read_text(encoding='ascii')


def test_tray_le_o_arquivo_do_work_do_install_dir_sem_config():
    t = _tray()
    assert "Join-Path $InstallDir 'work\\alerta-queda.json'" in t
    assert rd.ALERTA_ARQUIVO == 'alerta-queda.json'
    assert 'Interval=60000' in t and '$timerAlerta.Start()' in t
    # so aviso: nada de STOP/pausa/bloqueio no bloco do alerta
    # (o bloco termina onde comeca o watchdog dos bugs 17/18, que
    # legitimamente le STOP/STOP_DONO para nao respawnar contra o dono)
    bloco = t[t.index('$script:alertaAtivo=$false'):
              t.index('# Watchdog do motor/relay')]
    for proibido in ('STOP', 'PAUSA', 'Parar-', 'Remove-Item', 'Set-Content'):
        assert proibido not in bloco


def test_tray_campos_batem_com_o_arquivo_gravado(tmp_path):
    (tmp_path / 'ops' / 'DEMO').mkdir(parents=True)
    doc = rd.grava_alerta(tmp_path, agora=1_800_000_000)
    d = json.loads((tmp_path / 'alerta-queda.json').read_text())
    assert set(d) == {'alerta', 'motivo', 'dias', 'ts'} and doc == d
    t = _tray()
    assert '$d.alerta' in t and '$d.ts' in t


def test_tooltip_cabe_no_limite_de_63_caracteres_e_restaura():
    t = _tray()
    textos = re.findall(r"\$icone\.Text='([^']*)'", t)
    assert textos and all(len(x) <= 63 for x in textos)
    # bug 12: restaura o rotulo identificavel (nome+versao+modo)
    assert '$icone.Text=$script:rotuloBandeja' in t


def test_continuo_grava_o_arquivo_no_work_root_do_motor():
    import scripts.launcher_demo_continuo as ldc
    fonte = Path(ldc.__file__).read_text(encoding='utf-8')
    assert 'rd.grava_alerta(cfg.work_root' in fonte
    boot = (RAIZ / 'engine/application/omni_app_bootstrap.py'
            ).read_text(encoding='utf-8')
    assert "'--work-root', str(work)" in boot  # work = <install>\work
