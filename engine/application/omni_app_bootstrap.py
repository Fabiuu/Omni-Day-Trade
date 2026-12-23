"""v22x35.1 (decisão registrada, opcao a): bootstrap do app INSTALADO na
host (HOST-LOCAL, Documents\\OmniDayTrade, mesma conta DEMO de
hoje).

Le o token Deriv DEMO do Credential Manager (o MESMO alvo gravado pela
Configuracao Inicial), confirma a conta na Deriv (authorize,
is_virtual==1 - a prova autenticada, nao a forma do loginid) e monta o
plano de processos com os caminhos do layout do instalador. O pin da
sessao sai da resposta autenticada: a ancora da conta demo dedicada e
o PROPRIO token do dono (sem banco, sem arquivo).

O token NUNCA entra no plano, em log ou em excecao. O plano carrega o
loginid (pin) em claro na linha de comando do motor - como ja acontece
hoje no spawn do runner (identidade da conta, nao segredo).
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

ALVO_TOKEN = 'OmniDayTrade/DerivTokenDemo'
USUARIO_TOKEN = 'deriv-demo'


class SemToken(RuntimeError):
    """Credential Manager sem o token: abrir a Configuracao Inicial."""


class SemConfigLLM(RuntimeError):
    """Sem os labels LLM da maquina: o runner os exige nao vazios
    (gate llm_config_missing) e eles NUNCA viram constante em git
    (registro: paridade com o wrapper do continuo, que os le das
    envs ODT_CFG_LLM_SERVICE/ODT_CFG_LLM_USERNAME)."""


def _ler_token(alvo):
    from engine.application import windows_credential as cred
    token = cred.ler_credencial(alvo)
    if token is None and alvo == ALVO_TOKEN:
        # bug 11: legado pode ter o token so no alvo composto do
        # keyring (usuario@servico), o mesmo que o runner le.
        token = cred.ler_credencial(USUARIO_TOKEN + '@' + alvo)
    return token


def _validar(token):
    # Derivacao em tempo de execucao (config_local): o loginid DEMO vem
    # da API a partir do token; o override opcional ODT_DEMO_ACCOUNT_ID
    # (vazio por padrao) tem que bater com a conta derivada.
    from engine.api.config_local import derivar_loginid_demo
    return {'loginid': derivar_loginid_demo(token), 'moeda': 'USD'}


def _le_commit(install_dir: Path) -> str:
    arq = install_dir / 'COMMIT'
    try:
        commit = arq.read_text(encoding='utf-8').strip()
    except OSError:
        raise RuntimeError('commit_ausente_no_payload') from None
    if len(commit) != 40 or not all(c in '0123456789abcdef'
                                    for c in commit):
        raise RuntimeError('commit_invalido_no_payload')
    return commit


class PayloadIncompleto(RuntimeError):
    """app instalado sem modulo(s) da lista PACOTES_ESPERADOS.txt:
    o payload saiu incompleto do build_payload (#347)."""


def _modulos_esperados(install_dir: Path):
    arq = install_dir / 'app' / 'PACOTES_ESPERADOS.txt'
    try:
        linhas = arq.read_text(encoding='utf-8').splitlines()
    except OSError:
        # Sem lista: nada a conferir. Instalacoes ANTIGAS (anteriores
        # a lista, ex.: 356cad03 no PC) tem COMMIT e nao tem
        # PACOTES_ESPERADOS.txt — bloquear essas quebraria update
        # por cima. O build novo sempre grava a lista (guarda do
        # build_payload compara fonte x appDir); sem ela o preflight
        # simplesmente nao tem o que verificar.
        return []
    return [l.strip() for l in linhas
            if l.strip() and not l.startswith('#')]


def _confere_modulos_payload(install_dir: Path):
    """Preflight fail-closed do app instalado (#347): cada pacote da
    lista gerada pelo build_payload precisa estar no appDir. Faltar
    qualquer um = PayloadIncompleto com os NOMES dos modulos, em vez
    de o app subir quebrado e so falhar na rota que importa tarde
    (o 500 do medidor no dry)."""
    app = install_dir / 'app'
    faltando = sorted(m for m in _modulos_esperados(install_dir)
                      if not (app / m).is_dir())
    if faltando:
        raise PayloadIncompleto(','.join(faltando))


SERVICO_LLM_FIXO = 'OmniDayTrade/LLM'
USUARIO_LLM_FIXO = 'nvidia-1'
# usernames do pool LLM gravados pela Configuracao Inicial no servico
# fixo (launcher _PERFIL_ENV_POOL_LLM injeta estes mesmos usernames).
# No Credential Manager o alvo e o COMPOSTO do keyring: usuario@servico
# (1 credencial por TargetName; o runner le kr.get_password(servico,
# username), que resolve primeiro o composto).
# Pool = provedores FREE (allowlist; groq-1 por ultimo, alocacao
# pequena de fallback - item 418 revogado por ordem do dono). A
# resolucao NUNCA entra em provedor pago; sem rota free viva, falha
# fechada.
_USUARIOS_POOL_FIXO = ('nvidia-1', 'gemini-1', 'gemini-2',
                       'openrouter-1', 'groq-1')


def alvo_composto_credencial(servico, usuario):
    """TargetName do Windows Vault no formato do keyring: usuario@servico."""
    return usuario + '@' + servico


# provedores FREE vivos do projeto (pool e defaults so usam estes).
_PROVEDORES_FREE = ('nvidia', 'gemini', 'openrouter', 'groq')
# BLOQUEADOS na resolucao: provedores PAGOS classicos (a cadeia
# NUNCA entra em provedor pago). Groq free liberado (item 418
# revogado). Label que resolve
# neles PULA para o proximo free vivo; nenhum vivo = sem voto/falha
# fechada. Label de provedor DESCONHECIDO (ex.: nemotron-*) segue a
# regra normal: vale se tiver credencial viva (ou CM ilegivel).
_PROVEDORES_BLOQUEADOS = ('anthropic', 'openai')
# Labels FREE CONHECIDOS em uso (ordem expressa do dono). Fora desta
# lista (e fora dos bloqueados) o label e ACEITO mas loga AVISO 1x por
# spawn (so o provedor derivado, NUNCA segredo) - para enxergar
# provedor novo entrando SEM bloquear a rota.
_LABELS_FREE_CONHECIDOS = ('nvidia-1', 'gemini-1', 'gemini-2',
                           'openrouter-1', 'groq-1',
                           'nemotron-3-ultra')
_AVISO_LABEL_REGISTRADO = False


def _avisa_label_desconhecido(usuario):
    global _AVISO_LABEL_REGISTRADO
    if _AVISO_LABEL_REGISTRADO:
        return
    _AVISO_LABEL_REGISTRADO = True
    import sys as _sys
    print('aviso=label_llm_desconhecido provedor=%s (aceito; segredo nunca logado)'
          % _provedor_do_label(usuario), file=_sys.stderr)


def _provedor_do_label(usuario):
    """Provedor derivado do NOME do label (groq-1 -> groq). TOKEN
    CURTO: corta no primeiro '-' ou ':' e limita o tamanho - NUNCA
    vaza nome de conta por acidente (ordem expressa do dono)."""
    u = (usuario or '').strip().lower()
    for sep in ('-', ':'):
        u = u.split(sep, 1)[0]
    return u[:16]


def _tem_chave_llm_no_cofre(servico, usuario, cred=None):
    """Presenca (booleano) da chave LLM resolvida no cofre.

    Item 11: instalacao legada com chave viva ficava com api_keys
    pendente para sempre porque so gravar uma chave nova marcava a
    etapa. O valor nunca sai daqui; falha de leitura = False.
    """
    if cred is None:
        try:
            from engine.application import windows_credential as cred
        except Exception:
            return False
    try:
        return cred.ler_credencial(
            alvo_composto_credencial(servico, usuario)) is not None
    except Exception:
        return False


def _proxima_viva_no_servico(servico, cred):
    """Primeiro username do POOL com credencial viva no MESMO servico
    (a lista de provedores free vivos, em ordem). Sem CM = None."""
    if cred is None:
        return None
    for u in _USUARIOS_POOL_FIXO:
        try:
            if cred.ler_credencial(
                    alvo_composto_credencial(servico, u)) is not None:
                return u
        except Exception:
            return None
    return None


def _labels_llm(env, raiz, cred=None):
    """Labels (NOMES de entradas do Credential Manager, nao segredos)
    do servico/usuario LLM. Fallback em ordem: (1) servico fixo
    OmniDayTrade/LLM, devolvendo o username do pool que bateu no
    Credential Manager; (2) env da maquina ODT_CFG_LLM_SERVICE/
    ODT_CFG_LLM_USERNAME; (3) llm-labels.json do payload. Label que
    resolve para provedor BLOQUEADO ou sem credencial viva PULA para
    o proximo provedor free vivo do pool NO MESMO servico; sem nenhum
    vivo = SemConfigLLM com a cadeia nomeada (fail-closed: a bandeja
    avisa; o motor NAO sobe sem LLM). Nenhum segredo e impresso."""
    if cred is None:
        try:
            from engine.application import windows_credential as cred
        except Exception:
            cred = None
    if cred is not None:
        try:
            for u in _USUARIOS_POOL_FIXO:
                alvo = alvo_composto_credencial(SERVICO_LLM_FIXO, u)
                if cred.ler_credencial(alvo) is not None:
                    return SERVICO_LLM_FIXO, u
        except Exception:
            pass  # CM fora do Windows/indisponivel: cai para env/arquivo
    servico = (env.get('ODT_CFG_LLM_SERVICE') or '').strip()
    usuario = (env.get('ODT_CFG_LLM_USERNAME') or '').strip()
    if not (servico and usuario) and raiz is not None:
        try:
            dados = json.loads(
                (raiz / 'llm-labels.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            dados = {}
        if type(dados) is dict:
            servico = servico or str(dados.get('llm_service') or '')
            usuario = usuario or str(dados.get('llm_username') or '')
    servico = servico.strip()
    usuario = usuario.strip()
    if servico and usuario:
        if _provedor_do_label(usuario) not in _PROVEDORES_BLOQUEADOS:
            if usuario not in _LABELS_FREE_CONHECIDOS:
                _avisa_label_desconhecido(usuario)
            if cred is not None:
                try:
                    if cred.ler_credencial(
                            alvo_composto_credencial(servico, usuario))                             is not None:
                        return servico, usuario
                except Exception:
                    return servico, usuario
            else:
                return servico, usuario
        # provedor bloqueado (PAGO) OU sem credencial viva:
        # proximo free vivo do pool no MESMO servico; sem CM (fora do
        # Windows) label bloqueado NUNCA e aceito (falha fechada)
        viva = _proxima_viva_no_servico(servico, cred)
        if viva is not None:
            return servico, viva
    raise SemConfigLLM(
        'labels_llm_ausentes (tentados em ordem: servico fixo '
        'OmniDayTrade/LLM no Credential Manager, env '
        'ODT_CFG_LLM_SERVICE/ODT_CFG_LLM_USERNAME, llm-labels.json '
        'do payload)')


def montar_plano(install_dir, *, ler=None, validar=None,
                 env=None) -> dict:
    """Plano de processos do app instalado (motor continuo + relay).

    Sem token -> SemToken (a bandeja abre a Configuracao Inicial).
    Conta nao-DEMO -> _ContaNaoDemo (de config_local). Bug 17:
    evidencia DRY ausente/legada (outro commit, placeholder sem
    zip/sha) nao e mais erro terminal do plano: o plano sai com
    evidencia_migracao.precisa=True e o comando do gerador, e a
    bandeja gera a evidencia do commit/conta atuais sozinha antes
    de subir o motor (o gate profundo do launcher segue intacto;
    sem evidencia valida o motor nao opera).
    """
    _confere_modulos_payload(Path(install_dir))
    if ler is None:
        ler = _ler_token
    if validar is None:
        validar = _validar
    raiz = Path(install_dir)
    token = ler(ALVO_TOKEN)
    if token is None:
        raise SemToken('token_demo_ausente')
    info = validar(token)
    loginid = info['loginid']
    commit = _le_commit(raiz)
    app_dir = raiz / 'app'
    work = raiz / 'work'
    data = raiz / 'data'
    evidence = raiz / 'evidence' / 'dry-evidence.json'
    if env is None:
        env = os.environ
    llm_service, llm_username = _labels_llm(env, raiz)
    # Migracao segura de setup (bug 2): usuario antigo com uso
    # anterior provado, token DEMO validado acima e rotulo de IA
    # resolvido nao reve o assistente apos update. Best-effort: falha
    # aqui nao bloqueia o motor, so mantem o aviso. Nao toca cofre,
    # dados nem modo (padrao DEMO).
    try:
        from engine.ops.migracao_update import migrar_setup_legado
        migrar_setup_legado(
            work, token_demo_validado=True,
            rotulo_ia_resolvido=True,
            chave_llm_no_cofre=_tem_chave_llm_no_cofre(
                llm_service, llm_username))
    except Exception:
        pass
    pythonw = str(raiz / 'python' / 'pythonw.exe')
    # Bug 17 (migracao de evidencia automatica): pre-checagem barata
    # contra o commit instalado (equivalencia versionada incluida).
    # Precisando, a copia legada e arquivada sem apagar e o plano
    # carrega o comando do gerador para a bandeja rodar sozinha
    # antes do motor; o gate profundo do launcher nao muda.
    # Falha da pre-checagem = precisa migrar (fail-closed: gerar de
    # novo e sempre seguro, operar com evidencia duvidosa nao).
    try:
        from engine.ops import migracao_update as _mig
        equiv = _mig.commit_equivalente_evidencia(app_dir)
        motivos_evidencia = _mig.evidencia_precisa_migracao(
            evidence, commit, commit_equivalente=equiv)
        if motivos_evidencia:
            # Bug 20: evidencia valida do mesmo commit (ou equivalente
            # versionado) ja gerada nesta maquina e reaproveitada da
            # copia arquivada; so sem ela o ensaio DRY roda de novo.
            if _mig.restaurar_evidencia_arquivada(
                    evidence, work, commit, commit_equivalente=equiv):
                motivos_evidencia = []
            else:
                _mig.arquivar_copia_evidencia(evidence, work)
    except Exception:
        motivos_evidencia = ['pre_checagem_falhou']
    evidencia_migracao = {
        'precisa': bool(motivos_evidencia),
        'motivos': list(motivos_evidencia),
        'comando': [pythonw,
                    str(app_dir / 'scripts'
                        / 'gerar_evidencia_dry_instalado.py'),
                    '--install-dir', str(raiz)],
    }
    motor = [pythonw,
             str(app_dir / 'scripts' / 'launcher_demo_continuo.py'),
             '--runner-root', str(app_dir),
             '--runner-commit', commit,
             '--work-root', str(work),
             '--db-path', str(data / 'omni.db'),
             '--evidence', str(evidence),
             '--pin', loginid,
             '--service', ALVO_TOKEN,
             '--username', USUARIO_TOKEN,
             '--llm-service', llm_service,
             '--llm-username', llm_username,
             '--stop-port', '8137']
    # News DB/status (Driver 22:21): caminhos DA MAQUINA, repassados so
    # quando presentes (o runner roda sem eles; nunca inventar caminho).
    news_db = (env.get('ODT_FOREX_NEWS_DB') or '').strip()
    news_status = (env.get('ODT_FOREX_NEWS_STATUS') or '').strip()
    if news_db:
        motor += ['--news-db', news_db]
    if news_status:
        motor += ['--news-status', news_status]
    relay = [pythonw,
             str(app_dir / 'scripts' / 'relay_demo_continuo.py'),
             '--work-root', str(work)]
    return {'motor': motor, 'relay': relay,
            'evidencia_migracao': evidencia_migracao,
            'painel_ps1': str(app_dir / 'ops' / 'painel'
                              / 'iniciar-painel.ps1'),
            'pin_mascarado': loginid[:4] + '***' + loginid[-2:]
            if len(loginid) > 6 else '***'}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description='Bootstrap do app Omni (DEMO)')
    p.add_argument('--install-dir', required=True)
    args = p.parse_args(argv)
    try:
        plano = montar_plano(Path(args.install_dir))
    except SemToken:
        print(json.dumps({'sem_token': True}, sort_keys=True))
        return 0
    except SemConfigLLM:
        print(json.dumps({'sem_config_llm': True}, sort_keys=True))
        return 0
    except PayloadIncompleto as exc:
        print(json.dumps({'payload_incompleto': sorted(str(exc).split(',')),
                          'como_corrigir': 'baixe e reinstale o pacote '
                          'completo do Omni Day Trade'},
                         sort_keys=True))
        return 1
    except Exception as exc:
        # NUNCA str(exc) crua: uma falha de validacao pode carregar
        # dado de conta; so a CLASSE sai.
        print(json.dumps({'erro': type(exc).__name__}, sort_keys=True))
        return 1
    print(json.dumps(plano, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
