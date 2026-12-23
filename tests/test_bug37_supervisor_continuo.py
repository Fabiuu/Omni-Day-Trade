# Bug 37: continuo sem amostra por horas sem alerta e retry de
# migracao com espera fixa; tentativa travada segurava a producao.
import json
import pathlib

from engine.storage.continuo_status import read_continuo_status

RAIZ = pathlib.Path(__file__).resolve().parents[1]
TRAY = (RAIZ / 'ops' / 'painel' / 'omni-tray.ps1').read_text(
    encoding='ascii')


def test_endpoint_alerta_amostra_parada_maior_5min(tmp_path):
    agora = 1_800_000_000.0
    linha = {'symbol': 'frxEURUSD', 'ts_epoch': agora - 301,
             'gate_reason': 'resumo_ciclo',
             'votes': {'favor': {'status': 'available',
                                  'action': 'CALL',
                                  'confidence': 0.7}}}
    (tmp_path / 'cycle-log.jsonl').write_text(
        json.dumps(linha) + '\n', encoding='utf-8')
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=agora)
    assert out['amostra_parada_maior_5min'] is True
    out = read_continuo_status(tmp_path, symbol='frxEURUSD',
                               now_epoch=agora - 2)
    assert out['amostra_parada_maior_5min'] is False


def test_bandeja_retry_migracao_com_backoff_e_timeout():
    j = TRAY.index('function Vigiar-Motor')
    vigia = TRAY[j:TRAY.index('$timerMotor=', j)]
    # backoff exponencial 60s dobrando ate 1800s, reset no sucesso
    assert '$script:migracaoTentativas++' in vigia
    assert '[Math]::Min(1800,60*[Math]::Pow(2,' in vigia
    assert '$script:migracaoTentativas=0' in vigia
    assert 'AddMinutes(30)' not in vigia
    # tentativa travada alem de 35 min encerra so a arvore DRY
    assert 'migracao_timeout_35min' in vigia
    assert 'Parar-Arvore $script:procMigracao' in vigia


def test_bandeja_alerta_amostra_parada_sem_matar_motor():
    j = TRAY.index('function Avisar-AmostraParada')
    bloco = TRAY[j:TRAY.index('function Vigiar-Motor', j)]
    assert '$idadeAmostra -gt 300' in bloco
    assert 'amostra_parada_s=' in bloco
    assert 'mais de 5 min' in bloco
    assert 'STOP_DONO' in bloco
    assert 'Stop-Process' not in bloco
    # alerta tambem durante a migracao, nao so com motor vivo
    assert 'Avisar-AmostraParada;return' in TRAY


def test_migracao_uma_janela_limpa_no_signal_terminal():
    # Causa provada em campo: rc 8 era saida limpa e o supervisor
    # abria outra janela (attempt_002...) ate o deadline de 7200s,
    # sem entregar SEM_SINAL_NA_JANELA ao gerador; producao nao voltava.
    sup = (RAIZ / 'ops' / 'host' / 'supervisor_producao.ps1').read_text(
        encoding='utf-8-sig')
    assert '$janelasLimpas++' in sup
    assert 'MaxJanelasLimpas' in sup
    assert 'teto de janelas limpas' in sup
    ctl = (RAIZ / 'ops' / 'host'
           / 'controlador-ensaio1-live-demo.ps1').read_text(
               encoding='utf-8-sig')
    assert '[int]$MaxJanelasLimpas=0' in ctl
    assert 'MaxJanelasLimpas=$maxJanelasCfg' in ctl
    ger = (RAIZ / 'scripts'
           / 'gerar_evidencia_dry_instalado.py').read_text()
    assert '-MaxJanelasLimpas 1' in ger
    # Issue 625: deadline = janela (cheia ou restante) + folga.
    assert '-DryDeadlineSeconds %d' in ger
    assert 'deadline_s = janela_s + 300' in ger
    assert 'DeadlineSeconds 7200' not in ger
