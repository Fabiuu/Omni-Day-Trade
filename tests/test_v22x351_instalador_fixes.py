# v22x35.1 (Driver, validacao do pacote 45de2ec):
# achado 1 - build_payload.ps1 nao gerava MANIFEST.sha256 do app
# instalado; sem .git no alvo, o launcher prova o commit pelo manifesto
# (confere_runner_commit -> _confere_manifesto) e o motor NAO subiria
# mesmo com DRY aceito (fail-closed).
# achado 2 - atalhos [Icons] abriam Iniciar-Omni.bat (PowerShell
# visivel, so painel); agora abrem a bandeja escondida, mesma linha do
# HKCU Run, e o .bat delega para ela.
import hashlib
from pathlib import Path

from scripts.launcher_demo_continuo import _confere_manifesto

PS1 = Path('installer/build_payload.ps1').read_text(encoding='utf-8')
ISS = Path('installer/omni_day_trade.iss').read_text(encoding='utf-8')
BAT = Path('installer/Iniciar-Omni.bat').read_text(encoding='utf-8')
COMMIT = 'a' * 40


def test_build_payload_gera_manifest_do_app():
    assert 'MANIFEST.sha256' in PS1
    assert "'commit: ' + $Commit" in PS1
    # caches fora do manifesto (o gate os tolera como extras, mas o
    # conjunto manifestado segue o app copiado)
    assert '__pycache__' in PS1
    # gerado DEPOIS da copia do app (secao 1), dentro de payload\app
    i_man = PS1.index('MANIFEST.sha256')
    i_app = PS1.index("Join-Path $payload 'app'")
    assert i_app < i_man


def test_build_embed_tem_deps_do_runner_e_smoke_real():
    # registro: o runner importa keyring.backends.Windows (token +
    # chaves LLM) TARDIAMENTE - so consta em requirements-aceite1.txt.
    assert 'requirements-aceite1.txt' in PS1
    assert 'keyring.backends.Windows' in PS1
    # smoke do caminho REAL do runner (modulo inteiro), nao so o painel
    assert 'aceite_1_live_demo.py' in PS1
    assert 'RUNNER_IMPORT_OK' in PS1


def test_build_payload_grava_llm_labels():
    # registro: o app aberto pelo Explorer/logon NAO herda as envs
    # ODT_CFG_LLM_*; o payload leva os labels (nomes, nao segredos).
    assert 'llm-labels.json' in PS1
    assert '-LlmService' in PS1 or '$LlmService' in PS1
    assert 'ODT_CFG_LLM_SERVICE' in PS1
    assert 'labels LLM ausentes' in PS1
    # e a bandeja trata o fail-closed sem subir o motor
    tray = Path('ops/painel/omni-tray.ps1').read_text(encoding='utf-8')
    assert 'sem_config_llm' in tray


def test_bandeja_liga_relay_vercel():
    # decisão registrada: versao instalada = integracao Vercel LIGADA; o relay
    # e default OFF sem a env (sai sem abrir socket).
    tray = Path('ops/painel/omni-tray.ps1').read_text(encoding='utf-8')
    assert "ODT_RELAY_ENABLED='1'" in tray


def test_icons_abrem_bandeja_escondida():
    sec = ISS.split('[Icons]', 1)[1]
    assert 'omni-tray.ps1' in sec
    assert 'WindowStyle Hidden' in sec
    assert 'Iniciar-Omni.bat' not in sec
    # mesma linha de comando do autostart HKCU
    reg = ISS.split('[Registry]', 1)[1].split('[Icons]', 1)[0]
    assert 'omni-tray.ps1' in reg


def test_bat_delega_para_bandeja():
    assert 'omni-tray.ps1' in BAT
    assert 'iniciar-painel.ps1' not in BAT


def _manifest_para(root, commit):
    linhas = ['commit: ' + commit]
    for p in sorted(root.rglob('*')):
        if p.is_file() and p.name != 'MANIFEST.sha256':
            rel = p.relative_to(root).as_posix()
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            linhas.append(h + '  ./' + rel)
    (root / 'MANIFEST.sha256').write_text('\n'.join(linhas) + '\n',
                                         encoding='utf-8')


def test_gate_aceita_manifest_no_formato_do_payload(tmp_path):
    (tmp_path / 'engine').mkdir()
    (tmp_path / 'engine' / 'x.py').write_text('x=1\n', encoding='utf-8')
    (tmp_path / 'scripts').mkdir()
    (tmp_path / 'scripts' / 'y.py').write_text('y=2\n', encoding='utf-8')
    _manifest_para(tmp_path, COMMIT)
    assert _confere_manifesto(tmp_path, COMMIT) is True


def test_gate_sem_manifest_nao_sobe(tmp_path):
    (tmp_path / 'x.py').write_text('x=1\n', encoding='utf-8')
    assert _confere_manifesto(tmp_path, COMMIT) is False


def test_gate_rejeita_arquivo_fora_do_manifest(tmp_path):
    (tmp_path / 'x.py').write_text('x=1\n', encoding='utf-8')
    _manifest_para(tmp_path, COMMIT)
    (tmp_path / 'intruso.py').write_text('z=3\n', encoding='utf-8')
    assert _confere_manifesto(tmp_path, COMMIT) is False


def test_config_tem_gate_dono():
    # /config era publica na Vercel; agora tem o mesmo gate da raiz
    # (getOwnerSessionFromCookies + redirect /login), pulado no export.
    src = Path('web/app/config/page.tsx').read_text(encoding='utf-8')
    assert 'getOwnerSessionFromCookies' in src
    assert "redirect('/login')" in src
    assert "PAINEL_EXPORT" in src


def test_painel_layout_unico_escalado_e_erros():
    # decisão registrada 24/11 (substitui a ordem de retrato empilhado):
    # layout paisagem UNICO em todo viewport - o stage escala
    # centrado (fit) e NUNCA reorganiza/empilha em retrato.
    # Erros do motor visiveis no painel (relay odt_erros).
    css = Path('web/app/v7.css').read_text(encoding='utf-8')
    assert '@media(max-width:800px)' not in css  # sem variante empilhada
    assert 'scale(min(calc(100vw/1364px),calc(100vh/768px)))' in css  # antes 1280x720; agora 1364x768, layout unico escalado
    assert '.v7-stage{position:absolute;left:50%;top:50%' in css
    assert '.v7-erros-aba{position:absolute;right:22px;bottom:36px;z-index:30}' in css
    tsx = Path('web/app/ForexStatusPanel.tsx').read_text(encoding='utf-8')
    assert '/api/forex/relay/erros' in tsx
    assert 'v7-footer-erros' in tsx  # pilula 'Erros do motor' no rodape do painel (PROVADO no ForexStatusPanel.tsx)
    assert 'fonte de erros indisponível' in tsx  # fallback honesto no proprio painel, com acento (PROVADO)