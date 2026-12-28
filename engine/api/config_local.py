"""v22x35.1 (decisão registrada): Configuracao Inicial do app local -
token Deriv DEMO direto no Credential Manager do Windows.

Rotas registradas SOMENTE com OMNIDAYT_CONFIG_LOCAL=1 (o servidor de
ensaio readonly fica byte-intacto sem a env). O token NUNCA entra em
log, excecao ou resposta de erro; fora do Windows as rotas respondem
503 honesto (windows_credential levanta RuntimeError; NUNCA ha
fallback para arquivo).

Prova de DEMO: a MESMA API nova (PAT) que o runner do DRY usa
(REST accounts + validators de engine.data.deriv_demo_common:
account_type demo + currency USD + status active, conta unica),
nunca o authorize antigo - o PAT nao tem authorize (UnknownMethod).
Fail-closed: qualquer falha recusa, SEM fallback que pule a checagem.
"""
from __future__ import annotations

import json
import re

from fastapi import FastAPI, HTTPException, Request

_ALVO_CREDENCIAL = 'OmniDayTrade/DerivTokenDemo'
_USUARIO_CREDENCIAL = 'deriv-demo'
# bug 11: o runner le o token via keyring get_password(servico,
# usuario), cujo TargetName e o COMPOSTO usuario@servico; instalacao
# legada pode ter o token so nesse alvo (relay DEMO autenticado) e a
# tela dizia Deriv nao conectado lendo so o alvo simples. Leitura de
# status aceita os dois; gravacao nova segue no alvo simples.
_ALVO_CREDENCIAL_COMPOSTO = _USUARIO_CREDENCIAL + '@' + _ALVO_CREDENCIAL
# chaves LLM do pool: gravar uma prova a etapa api_keys do onboarding
_NOMES_CHAVE_LLM = frozenset(
    {'nvidia-key', 'llm-groq', 'llm-gemini', 'llm-gemini2',
     'llm-openrouter'})
# Lacuna primeiro uso: chave LLM validada no provedor ANTES de gravar
# (GET autenticado barato, sem gerar texto/cota de inferencia).
# OpenRouter usa /auth/key porque /models e publico e aceitaria
# qualquer chave. Hosts fixos, sem URL do usuario (sem SSRF).
_URL_VALIDACAO_LLM = {
    'nvidia-key': 'https://integrate.api.nvidia.com/v1/models',
    'llm-groq': 'https://api.groq.com/openai/v1/models',
    'llm-gemini': ('https://generativelanguage.googleapis.com'
                   '/v1beta/openai/models'),
    'llm-gemini2': ('https://generativelanguage.googleapis.com'
                    '/v1beta/openai/models'),
    'llm-openrouter': 'https://openrouter.ai/api/v1/auth/key',
}


class _ChaveLlmInvalida(Exception):
    """Provedor recusou a chave (401/403): nao grava, nao marca."""


def _validar_chave_llm(nome: str, chave: str) -> None:
    """Prova a chave no provedor; _ChaveLlmInvalida se recusada,
    RuntimeError honesto se o provedor nao respondeu. A chave nunca
    entra em excecao/log/resposta."""
    import urllib.error
    import urllib.request
    url = _URL_VALIDACAO_LLM[nome]
    req = urllib.request.Request(
        url, method='GET',
        headers={'Authorization': 'Bearer ' + chave})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as res:
            res.read(1025)
            status = res.status
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            raise _ChaveLlmInvalida() from None
        raise RuntimeError('provedor_llm_indisponivel') from None
    except (OSError, ValueError):
        raise RuntimeError('provedor_llm_indisponivel') from None
    if status != 200:
        raise RuntimeError('provedor_llm_indisponivel')


def _etapas_obrigatorias_pendentes() -> list:
    """Etapas obrigatorias sem prova no SetupState. Sem work root
    nao da para provar nada: tudo pendente (fail-closed)."""
    import os
    from pathlib import Path
    raiz = os.getenv('OMNIDAYT_FOREX_ROOT') or ''
    if not raiz:
        from engine.ops.setup_state import REQUIRED_STEPS
        return list(REQUIRED_STEPS)
    from engine.ops.setup_state import SetupState
    return SetupState(Path(raiz) / 'setup-state.json').pending()


def _tem_token_demo(cred) -> bool:
    return (cred.ler_credencial(_ALVO_CREDENCIAL) is not None
            or cred.ler_credencial(_ALVO_CREDENCIAL_COMPOSTO)
            is not None)


def _marcar_etapa(etapa: str, prova: str) -> None:
    """bug 11: etapa do onboarding so vira ok com a prova do ato que
    a concluiu (token DEMO validado na API, chave LLM gravada no
    cofre, OAuth do Drive concluido). Antes ninguem marcava
    deriv_demo/api_keys/google: etapas pendentes para sempre, mesmo
    com concluida=true. Falha ao marcar nunca desfaz o ato ja
    provado nem vaza segredo (so codigo de prova)."""
    import os
    import time
    from pathlib import Path
    raiz = os.getenv('OMNIDAYT_FOREX_ROOT') or ''
    if not raiz:
        return
    try:
        from engine.ops.setup_state import SetupState
        SetupState(Path(raiz) / 'setup-state.json').mark(
            etapa, 'ok', proof=prova, now=int(time.time()))
    except Exception as exc:
        from engine.data.saude_fontes import fallback
        fallback('config_local.marcar_etapa', exc)


_TIMEOUT_S = 12

# v22x36b-config (decisão registrada, portado do 8d1bf90): Configuracao
# Inicial FUNCIONAL - cada campo grava no cofre do Windows (segredos)
# ou no config local JSON (preferencias, NUNCA segredos). Senha de
# recuperacao do backup vai para alvo PROPRIO no Credential Manager;
# o backup le do cofre com fallback para OMNI_BACKUP_PASS
# (engine/ops/backup.py).
_ALVO_BACKUP_SENHA = 'OmniDayTrade/BackupSenha'
_USUARIO_BACKUP = 'backup'
_MIN_SENHA_BACKUP = 12
# update1 (decisão registrada): servico FIXO 'OmniDayTrade/LLM' - PCs limpos nao
# herdam labels da maquina de build. O alvo no Windows Vault e o composto
# do keyring 'usuario@servico' (1 credencial por TargetName; o runner le
# kr.get_password(servico, usuario)). O bootstrap prioriza este servico.
_ALVOS_SEGREDOS = {
    'nvidia-key': ('nvidia-1@OmniDayTrade/LLM', 'nvidia-1'),
    'llm-groq': ('groq-1@OmniDayTrade/LLM', 'groq-1'),
    'llm-gemini': ('gemini-1@OmniDayTrade/LLM', 'gemini-1'),
    'llm-gemini2': ('gemini-2@OmniDayTrade/LLM', 'gemini-2'),
    'llm-openrouter': ('openrouter-1@OmniDayTrade/LLM', 'openrouter-1'),
    # relay remoto (Supabase): os mesmos 3 usuarios que forex_demo_relay
    # le via keyring no servico ODT_CFG_RELAY (url nao e segredo, mas o
    # relay a le do cofre por uniformidade)
    'relay-url': ('supabase_url@ODT_CFG_RELAY', 'supabase_url'),
    'relay-key': ('supabase_key@ODT_CFG_RELAY', 'supabase_key'),
    'relay-hmac': ('hmac_secret@ODT_CFG_RELAY', 'hmac_secret'),
    # alerta de robo parado (opcao c, decisão registrada): CallMeBot opcional,
    # chave por usuario, gratis. O telefone vai nas preferencias.
    'callmebot-key': ('whatsapp@OmniDayTrade/CallMeBot', 'whatsapp'),
    # Coleta guiada do token REAL do proprio usuario (lancamento
    # publico): so grava no cofre, NUNCA ativa REAL nem compra.
    'token-real': ('OmniDayTrade/DerivTokenReal', 'deriv-real'),
}
_MIN_SEGREDO = 8
# preferencias nao-secretas da tela (pasta/retencao/alertas/termos).
# Gravadas em <OMNIDAYT_FOREX_ROOT>/config-local.json (atomico).
_CHAVES_PREFS = {
    'pasta_backup': str,
    'retencao_dias': int,
    'alertas_whatsapp': bool,
    'termos_cboe': bool,
    'concluida': bool,
    'callmebot_phone': str,
    # Itens 1/21: interruptores DEMO 96, lidos pelo runner a cada
    # ciclo. Padrao de fabrica DESLIGADO (frentes 5/6): ligar sem
    # entradas forcadas faz sem quorum ir pra sombra; vol extrema
    # idem. kelly_gate_ativo libera o gate Kelly do runner.
    'demo96_sem_entradas_forcadas': bool,
    'demo96_vol_extrema_sombra': bool,
    'kelly_gate_ativo': bool,
    # Regra 20: filtro sombra de confianca fraca, chave da engrenagem,
    # PADRAO DESLIGADA (fabrica/instalador/DEMO desligada).
    'regra20_sombra_confianca_fraca': bool,
    # Primeira abertura (lancamento publico mundial): idioma/fuso do
    # usuario, URL do notebook Kaggle dele (opcional, volume LLM),
    # canal de atualizacao e relay online opcional. Banco padrao e
    # SQLite local; nada sai da maquina sem opt-in do relay.
    'idioma': str,
    'fuso_horario': str,
    'kaggle_url': str,
    'updater_repo': str,
    'relay_online': bool,
    'armazenamento': str,
}
_PREFS_PADRAO = {
    'pasta_backup': 'Local',
    'retencao_dias': 30,
    'alertas_whatsapp': True,
    'termos_cboe': False,
    'concluida': False,
    'callmebot_phone': '',
    'demo96_sem_entradas_forcadas': True,
    'demo96_vol_extrema_sombra': False,
    'kelly_gate_ativo': False,
    'regra20_sombra_confianca_fraca': False,
    'idioma': 'pt',
    'fuso_horario': 'UTC',
    'kaggle_url': '',
    'updater_repo': 'Fabiuu/Omni-Day-Trade',
    'relay_online': False,
    'armazenamento': 'sqlite_local',
}
_IDIOMAS = frozenset({'pt', 'en', 'es'})
_REPO_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')


def _pref_valida(chave, valor) -> bool:
    """Validacao semantica das prefs de primeira abertura."""
    if chave == 'idioma':
        return valor in _IDIOMAS
    if chave == 'fuso_horario':
        try:
            from zoneinfo import ZoneInfo
            ZoneInfo(valor)
            return True
        except Exception:
            return False
    if chave == 'kaggle_url':
        if valor == '':
            return True
        from urllib.parse import urlparse
        u = urlparse(valor)
        return (u.scheme == 'https' and bool(u.netloc)
                and not u.username and not u.password)
    if chave == 'updater_repo':
        return bool(_REPO_RE.match(valor))
    if chave == 'armazenamento':
        return valor in ('sqlite_local', 'relay_opcional')
    return True


class _ContaNaoDemo(Exception):
    """A conta autorizada NAO e virtual (is_virtual != 1)."""


def _prefs_path():
    import os
    from pathlib import Path
    root = os.getenv('OMNIDAYT_FOREX_ROOT') or ''
    if not root:
        raise HTTPException(503, 'work_root_indisponivel')
    return Path(root) / 'config-local.json'


def _ler_prefs() -> dict:
    try:
        texto = _prefs_path().read_text(encoding='utf-8')
        dados = json.loads(texto)
    except (OSError, ValueError):
        dados = {}
    if not isinstance(dados, dict):
        dados = {}
    prefs = dict(_PREFS_PADRAO)
    for chave, tipo in _CHAVES_PREFS.items():
        valor = dados.get(chave)
        # bool e subclasse de int: validar o tipo exato por chave.
        if tipo is bool:
            ok = isinstance(valor, bool)
        elif tipo is int:
            ok = isinstance(valor, int) and not isinstance(valor, bool)
        else:
            ok = isinstance(valor, tipo)
        if ok:
            prefs[chave] = valor
    return prefs


def _gravar_prefs(prefs: dict) -> None:
    import os
    import tempfile
    alvo = _prefs_path()
    # gravacao atomica: arquivo temporario + replace (nunca corrompe a
    # config local se o processo cair no meio de uma escrita).
    fd, tmp = tempfile.mkstemp(
        dir=str(alvo.parent), prefix='.config-local-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(prefs, fh, ensure_ascii=True, indent=1)
        os.replace(tmp, alvo)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _mascarar(loginid: str) -> str:
    # loginid nao e segredo, mas nunca vai inteiro para a tela (mesma
    # regra dos logs do motor).
    if len(loginid) > 6:
        return loginid[:4] + '***' + loginid[-2:]
    return '***'


def _validar_token_deriv(token: str) -> dict:
    """Prova DEMO pela API nova (PAT), a MESMA do runner do DRY.

    REST GET /trading/v1/options/accounts (Bearer pat_) + choose():
    exige exatamente UMA conta demo/USD/active e devolve o account_id
    (o pin do launcher). _ContaNaoDemo quando nao ha demo unica ou o
    id conflita de classe; RuntimeError honesto em falha de rede ou
    de protocolo. NENHUMA excecao carrega o token.
    """
    import urllib.error
    import urllib.request
    from engine.data import deriv_demo_common as common
    from engine.data.deriv_demo_readonly import APP_ID as _APP_ID
    if (not isinstance(token, str)
            or re.fullmatch(r'pat_[0-9a-f]{64}', token) is None):
        raise RuntimeError('token_formato_nao_pat')
    req = urllib.request.Request(
        common.HOST + common.ACCOUNTS, method='GET',
        headers={'Authorization': 'Bearer ' + token,
                 'Deriv-App-ID': _APP_ID})
    try:
        with urllib.request.urlopen(req, timeout=_TIMEOUT_S) as res:
            corpo = res.read(65537)
    except (OSError, ValueError) as exc:
        raise RuntimeError('deriv_conexao_falhou') from exc
    try:
        aid = common.choose(common.decode(corpo))
    except common.Stop as exc:
        codigo = exc.args[0] if exc.args else ''
        if codigo in ('DEMO_NOT_UNIQUE', 'ID_CLASS_CONFLICT'):
            raise _ContaNaoDemo() from None
        raise RuntimeError('deriv_resposta_invalida') from None
    return {'loginid': aid, 'moeda': 'USD'}


def derivar_loginid_demo(token: str, *, env=None) -> str:
    """Deriva o loginid DEMO do token e confere o override opcional.

    REST accounts + choose(): exatamente UMA conta demo/USD/active
    (fail-closed via _validar_token_deriv). ODT_DEMO_ACCOUNT_ID vazio
    (padrao) = usa a conta derivada. Preenchido tem que bater com a
    derivada, senao fail-closed (RuntimeError
    'demo_account_id_override_diverge'). Nenhum ID fixo no codigo: o
    loginid vem da API, em tempo de execucao.
    """
    info = _validar_token_deriv(token)
    derivado = info['loginid']
    if env is None:
        import os
        env = os.environ
    override = (env.get('ODT_DEMO_ACCOUNT_ID') or '').strip()
    if override and override != derivado:
        raise RuntimeError('demo_account_id_override_diverge')
    return derivado


async def _token_do_corpo(request: Request) -> str:
    try:
        corpo = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(422, 'corpo_json_invalido') from None
    token = corpo.get('token') if isinstance(corpo, dict) else None
    if (not isinstance(token, str) or not 8 <= len(token) <= 128
            or any(c.isspace() for c in token)):
        raise HTTPException(422, 'token_formato_invalido') from None
    return token


_HOSTS_LOOPBACK = frozenset({'127.0.0.1', 'localhost', '::1'})


def host_loopback(host) -> bool:
    """Itens 1/21 (ordem registrada 03/12): as rotas de ESCRITA do
    Ajustes (POST /config/*) so podem existir num servidor preso ao
    loopback."""
    return host in _HOSTS_LOOPBACK


def add_rotas(app: FastAPI, host: str) -> None:
    """Registra as rotas da Configuracao Inicial (app local instalado)."""
    # Itens 1/21 (ordem registrada 03/12): defesa em profundidade do
    # bind loopback - o entry do painel valida o --host e publica o
    # valor REAL do uvicorn em painel_readonly.BIND_HOST; aqui a
    # montagem RECUSA host nao-loopback, mesmo que outro entry monte
    # estas rotas. host OBRIGATORIO (sem default: um default loopback
    # deixaria a validacao passar com o uvicorn em 0.0.0.0).
    if not host_loopback(host):
        raise ValueError('host_fora_de_loopback_recusado:%s' % host)
    from engine.application import windows_credential as cred

    @app.get('/config/token-demo/status')
    def status_token() -> dict:
        try:
            tem = _tem_token_demo(cred)
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        return {'tem_token': tem}

    @app.post('/config/token-demo/testar')
    async def testar_token(request: Request) -> dict:
        token = await _token_do_corpo(request)
        try:
            info = _validar_token_deriv(token)
        except _ContaNaoDemo:
            # decisão registrada: conta que nao e DEMO = recusar e avisar.
            return {'ok': False, 'motivo': 'conta_nao_demo'}
        except RuntimeError:
            raise HTTPException(503, 'deriv_indisponivel') from None
        return {'ok': True, 'conta': 'DEMO',
                'loginid': _mascarar(info['loginid']),
                'moeda': info['moeda']}

    @app.post('/config/token-demo')
    async def gravar_token(request: Request) -> dict:
        token = await _token_do_corpo(request)
        try:
            info = _validar_token_deriv(token)
        except _ContaNaoDemo:
            raise HTTPException(422, 'conta_nao_demo_recusada') from None
        except RuntimeError:
            raise HTTPException(503, 'deriv_indisponivel') from None
        try:
            cred.gravar_credencial(_ALVO_CREDENCIAL, _USUARIO_CREDENCIAL,
                                   token)
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        # prova: _validar_token_deriv confirmou conta DEMO na API
        _marcar_etapa('deriv_demo', 'conta_demo_validada_config')
        return {'ok': True}

    @app.delete('/config/token-demo')
    def apagar_token() -> dict:
        # "trocar o token depois nas configuracoes" = apagar + gravar.
        try:
            existia = cred.apagar_credencial(_ALVO_CREDENCIAL)
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        return {'ok': True, 'existia': existia}

    # -- segredos no cofre (senha de recuperacao + chaves) ----------

    def _alvo_segredo(nome: str):
        if nome == 'backup-senha':
            return _ALVO_BACKUP_SENHA, _USUARIO_BACKUP
        if nome in _ALVOS_SEGREDOS:
            return _ALVOS_SEGREDOS[nome]
        raise HTTPException(404, 'segredo_desconhecido') from None

    @app.get('/config/segredos/status')
    def status_segredos() -> dict:
        try:
            tem = {
                'token_demo': _tem_token_demo(cred),
            }
            for nome in ('backup-senha', 'nvidia-key'):
                alvo, _usuario = _alvo_segredo(nome)
                tem[nome.replace('-', '_')] = (
                    cred.ler_credencial(alvo) is not None)
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        return tem

    @app.get('/config/segredos/status-completo')
    def status_segredos_completo() -> dict:
        """update1: tem/nao-tem de TODOS os alvos (LLM pool, relay,
        callmebot). O /config/segredos/status legado fica byte-identico
        (teste antigo pinado); o wizard novo consulta este."""
        try:
            tem = {
                'token_demo': _tem_token_demo(cred),
            }
            for nome in ('backup-senha',) + tuple(_ALVOS_SEGREDOS):
                alvo, _usuario = _alvo_segredo(nome)
                tem[nome.replace('-', '_')] = (
                    cred.ler_credencial(alvo) is not None)
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        return tem

    @app.post('/config/segredos/{nome}')
    async def gravar_segredo(nome: str, request: Request) -> dict:
        alvo, usuario = _alvo_segredo(nome)
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_json_invalido') from None
        segredo = corpo.get('segredo') if isinstance(corpo, dict) else None
        minimo = (_MIN_SENHA_BACKUP if nome == 'backup-senha'
                  else _MIN_SEGREDO)
        if (not isinstance(segredo, str)
                or not minimo <= len(segredo) <= 256
                or any(c.isspace() for c in segredo)):
            raise HTTPException(422, 'segredo_formato_invalido') from None
        if nome in _NOMES_CHAVE_LLM:
            # lacuna primeiro uso: qualquer texto marcava api_keys=ok;
            # agora so grava com a chave provada no provedor
            try:
                _validar_chave_llm(nome, segredo)
            except _ChaveLlmInvalida:
                raise HTTPException(
                    422, 'chave_llm_recusada_pelo_provedor') from None
            except RuntimeError:
                raise HTTPException(
                    503, 'provedor_llm_indisponivel') from None
        try:
            cred.gravar_credencial(alvo, usuario, segredo)
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        if nome in _NOMES_CHAVE_LLM:
            _marcar_etapa('api_keys', 'chave_llm_validada_provedor')
        return {'ok': True}

    @app.delete('/config/segredos/{nome}')
    def apagar_segredo(nome: str) -> dict:
        alvo, _usuario = _alvo_segredo(nome)
        try:
            existia = cred.apagar_credencial(alvo)
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        return {'ok': True, 'existia': existia}

    # -- preferencias locais (NUNCA segredos) -----------------------

    @app.get('/config/preferencias')
    def ler_preferencias() -> dict:
        return _ler_prefs()

    @app.post('/config/preferencias')
    async def gravar_preferencias(request: Request) -> dict:
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_json_invalido') from None
        if not isinstance(corpo, dict):
            raise HTTPException(422, 'corpo_json_invalido') from None
        prefs = _ler_prefs()
        for chave, tipo in _CHAVES_PREFS.items():
            if chave not in corpo:
                continue
            valor = corpo[chave]
            if tipo is bool:
                ok = isinstance(valor, bool)
            elif tipo is int:
                ok = (isinstance(valor, int)
                      and not isinstance(valor, bool)
                      and 1 <= valor <= 3650)
            else:
                ok = isinstance(valor, str) and len(valor) <= 260
            if not ok or not _pref_valida(chave, valor):
                raise HTTPException(
                    422, 'preferencia_invalida:' + chave) from None
            prefs[chave] = valor
        # lacuna primeiro uso: Finalizar nao grava concluida=true com
        # etapa obrigatoria pendente (escondia o assistente sem prova)
        if corpo.get('concluida') is True:
            pendentes = _etapas_obrigatorias_pendentes()
            if pendentes:
                raise HTTPException(
                    422, 'etapas_obrigatorias_pendentes:'
                    + ','.join(pendentes)) from None
        try:
            _gravar_prefs(prefs)
        except OSError:
            raise HTTPException(503, 'prefs_gravacao_falhou') from None
        return {'ok': True, 'preferencias': prefs}

    # -- Google Drive via API (OAuth do usuario) ---------------------
    # v22x36b-drive (decisão registrada + 17:06): o card Google dispara o
    # consent screen para conectar o Drive. O token fica em
    # config/drive_token.json; o backup_drive.py usa nos uploads.

    @app.get('/config/drive/status')
    def status_drive() -> dict:
        from engine.application import drive_oauth
        return {'ok': True,
                'conectado': drive_oauth.tem_token(),
                'client_secret_presente': drive_oauth.tem_client_secret()}

    @app.post('/config/drive/client-secret')
    async def gravar_client_secret(request: Request) -> dict:
        # O usuario cola o JSON do client_secret; vai DIRETO ao cofre.
        from engine.application import drive_oauth
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_invalido') from None
        segredo = (corpo or {}).get('client_secret', '')
        if not isinstance(segredo, str) or len(segredo) < 20:
            raise HTTPException(422, 'client_secret_invalido') from None
        try:
            drive_oauth.gravar_client_secret(segredo)
        except (ValueError, json.JSONDecodeError):
            raise HTTPException(422, 'client_secret_invalido') from None
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        return {'ok': True}

    @app.post('/config/drive/autorizar')
    def autorizar_drive() -> dict:
        from engine.application import drive_oauth
        try:
            out = drive_oauth.autorizar_drive()
        except Exception as exc:
            raise HTTPException(
                503, 'drive_autorizacao_falhou:'
                + type(exc).__name__) from None
        if isinstance(out, dict) and out.get('ok') is True:
            # Marcador nao-secreto que o rodape le (backup_status):
            # sem ele o painel dizia Drive nao conectado para sempre,
            # mesmo com o token gravado no cofre.
            try:
                marcador = _prefs_path().with_name('drive-conectado.json')
                marcador.write_text('{"conectado": true}',
                                    encoding='utf-8')
            except (OSError, HTTPException):
                out = dict(out, marcador_drive=False)
            _marcar_etapa('google', 'drive_oauth_concluido')
        return out

    # -- exportar/importar configuracao (PC novo) --------------------
    # Preferencias podem ir sem senha; cofre SO com senha definida no
    # export (AES-256-GCM + scrypt, engine/ops/config_export.py).
    # Nunca segredo em claro no arquivo/log/resposta de erro. Import
    # valida TUDO antes de gravar qualquer coisa (fail-closed).

    def _alvos_exportaveis() -> dict:
        from engine.application import drive_oauth
        alvos = {
            'token-demo': (_ALVO_CREDENCIAL, _USUARIO_CREDENCIAL),
            'backup-senha': (_ALVO_BACKUP_SENHA, _USUARIO_BACKUP),
            'drive-client-secret': (drive_oauth.ALVO_CLIENT,
                                    drive_oauth._USUARIO),
            'drive-token': (drive_oauth.ALVO_TOKEN,
                            drive_oauth._USUARIO),
        }
        alvos.update(_ALVOS_SEGREDOS)
        return alvos

    def _segredo_importavel(nome: str, valor) -> bool:
        if not isinstance(valor, str):
            return False
        if nome in ('drive-client-secret', 'drive-token'):
            if not 20 <= len(valor) <= 16384:
                return False
            try:
                return isinstance(json.loads(valor), dict)
            except ValueError:
                return False
        minimo = (_MIN_SENHA_BACKUP if nome == 'backup-senha'
                  else _MIN_SEGREDO)
        return (minimo <= len(valor) <= 256
                and not any(c.isspace() for c in valor))

    @app.post('/config/exportar')
    async def exportar_config(request: Request):
        from fastapi.responses import Response
        from engine.ops import config_export
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_json_invalido') from None
        if not isinstance(corpo, dict):
            raise HTTPException(422, 'corpo_json_invalido') from None
        incluir_cofre = corpo.get('incluir_cofre') is True
        senha = corpo.get('senha')
        segredos = {}
        if incluir_cofre:
            if (not isinstance(senha, str)
                    or len(senha) < config_export.MIN_SENHA_CHARS):
                raise HTTPException(
                    422, 'senha_obrigatoria_para_cofre') from None
            try:
                for nome, (alvo, _u) in _alvos_exportaveis().items():
                    valor = cred.ler_credencial(alvo)
                    if valor:
                        segredos[nome] = valor
            except RuntimeError:
                raise HTTPException(
                    503, 'credential_manager_indisponivel') from None
        try:
            arquivo = config_export.exportar(
                _ler_prefs(), segredos or None,
                senha if incluir_cofre else None)
        except config_export.ExportImportError as exc:
            raise HTTPException(422, str(exc)) from None
        return Response(
            content=arquivo, media_type='application/json',
            headers={'Content-Disposition':
                     'attachment; filename="omni-configuracao.json"'})

    @app.post('/config/importar')
    async def importar_config(request: Request) -> dict:
        from engine.ops import config_export
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_json_invalido') from None
        if not isinstance(corpo, dict):
            raise HTTPException(422, 'corpo_json_invalido') from None
        conteudo = corpo.get('arquivo')
        if not isinstance(conteudo, str):
            raise HTTPException(422, 'arquivo_invalido') from None
        try:
            prefs_arquivo, segredos = config_export.importar(
                conteudo.encode('utf-8'), corpo.get('senha'))
        except config_export.ExportImportError as exc:
            raise HTTPException(422, str(exc)) from None
        # Validar tudo ANTES de gravar: prefs conhecidas/tipadas e
        # segredos so da allowlist, no formato de cada campo.
        prefs = _ler_prefs()
        for chave, valor in prefs_arquivo.items():
            tipo = _CHAVES_PREFS.get(chave)
            if tipo is None:
                raise HTTPException(
                    422, 'preferencia_desconhecida:' + chave) from None
            if tipo is bool:
                ok = isinstance(valor, bool)
            elif tipo is int:
                ok = (isinstance(valor, int)
                      and not isinstance(valor, bool)
                      and 1 <= valor <= 3650)
            else:
                ok = isinstance(valor, str) and len(valor) <= 260
            if not ok or not _pref_valida(chave, valor):
                raise HTTPException(
                    422, 'preferencia_invalida:' + chave) from None
            prefs[chave] = valor
        if prefs.get('concluida') is True \
                and _etapas_obrigatorias_pendentes():
            # concluida de outra maquina nao prova as etapas daqui
            prefs['concluida'] = False
        alvos = _alvos_exportaveis()
        for nome, valor in segredos.items():
            if nome not in alvos or not _segredo_importavel(nome, valor):
                raise HTTPException(
                    422, 'segredo_invalido:' + nome) from None
        try:
            for nome, valor in segredos.items():
                alvo, usuario = alvos[nome]
                cred.gravar_credencial(alvo, usuario, valor)
        except RuntimeError:
            raise HTTPException(
                503, 'credential_manager_indisponivel') from None
        try:
            _gravar_prefs(prefs)
        except OSError:
            raise HTTPException(503, 'prefs_gravacao_falhou') from None
        return {'ok': True, 'preferencias': prefs,
                'segredos_importados': sorted(segredos)}

    # Revisao segura do HALT na interface local (bug 1): so motivo
    # migravel, com confirmacao explicita, hash exato do HALT exibido,
    # audit estrito limpo, sem parada do dono e sem REAL ativo. O
    # arquivamento move sem apagar; RETOMAR segue sem limpar HALT.
    def _halt_revisao_estado():
        import os
        from pathlib import Path as _P
        from engine.ops import migracao_update as mig
        raiz = os.getenv('OMNIDAYT_FOREX_ROOT') or ''
        if not raiz:
            raise HTTPException(503, 'work_root_indisponivel')
        root = _P(raiz)
        halt = mig.ler_halt(root)
        db = os.getenv('OMNIDAYT_DB') or str(
            root.parent / 'data' / 'omni.db')
        return root, halt, mig.audit_estrito_limpo(db)

    @app.get('/config/halt/revisao')
    def halt_revisao() -> dict:
        _root, halt, audit_limpo = _halt_revisao_estado()
        if halt is None:
            return {'halt': False, 'revisavel': False}
        return {'halt': True, 'motivo': halt['motivo'],
                'sha256': halt['sha256'],
                'audit_limpo': audit_limpo,
                'revisavel': bool(halt['migravel'] and audit_limpo),
                'modo_padrao': 'DEMO'}

    @app.post('/config/halt/revisar')
    async def halt_revisar(request: Request) -> dict:
        import time as _time
        from engine.ops import migracao_update as mig
        from engine.ops import real_config
        try:
            corpo = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise HTTPException(422, 'corpo_json_invalido') from None
        if not isinstance(corpo, dict) \
                or corpo.get('confirmar') is not True:
            raise HTTPException(422, 'confirmacao_obrigatoria')
        root, halt, audit_limpo = _halt_revisao_estado()
        if halt is None or not halt['migravel']:
            return {'ok': False, 'motivo': 'halt_nao_migravel'}
        if corpo.get('motivo') != halt['motivo'] \
                or corpo.get('sha256') != halt['sha256']:
            return {'ok': False, 'motivo': 'halt_mudou'}
        if not audit_limpo:
            return {'ok': False, 'motivo': 'audit_nao_limpo'}
        if real_config.ativo_e_valido(real_config.carregar(root)):
            return {'ok': False, 'motivo': 'real_ativo'}
        arquivado = mig.arquivar_halt(
            root, motivo_esperado=halt['motivo'],
            sha256_esperado=halt['sha256'],
            provas=('revisao_interface_local', 'audit_estrito_limpo'),
            agora=int(_time.time()))
        if arquivado is None:
            return {'ok': False, 'motivo': 'arquivar_falhou'}
        return {'ok': True, 'motivo': halt['motivo'],
                'arquivado': True, 'modo_padrao': 'DEMO'}

    # primeiro uso: estado por etapa com prova (SetupState)
    from engine.api import primeiro_uso
    primeiro_uso.add_rotas(app)
    # atualizacao 1 clique: botao do painel dispara o updater existente
    from engine.api import atualizacao
    atualizacao.add_rotas(app)
