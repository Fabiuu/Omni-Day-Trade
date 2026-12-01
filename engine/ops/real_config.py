"""Configuracao do modo REAL (v22x37) - fail-closed por padrao.

Decisao (canal do usuario, 17:16): o REAL entra no pacote, ativado SOMENTE
pelo clique humano do usuario no PC dele, SEM confirmacao dupla - o usuario
digita o stake e o limite de perda diaria na mesma tela e clica em 'Ligar'
(sem default; vazio/invalido nao ativa). PARAR TUDO cobre o REAL. NENHUM
agente compra REAL sozinho.

Este modulo so guarda os parametros e o estado de ativacao. Ele NUNCA
compra: o executor REAL (bloco separado) so roda quando ativo_e_valido()
retorna True. Fail-closed em tudo:
- real_ativo default False; ausente/corrompido = False.
- stake e limite SEM default: ausente, nao-numerico, <=0 ou nao-finito
  tornam o REAL invalido (ativar recusa).
- A ativacao e pelo clique 'Ligar' na tela (a UI, bloco separado), com
  stake/limite digitados na mesma tela; vazio/invalido nao ativa.
- Ao reiniciar o app/PC, o launcher chama desativar_ao_reiniciar():
  o REAL volta DESLIGADO (a regra de persistir a ativacao entre boots
  depende de decisao do usuario; o seguro e desligar).

Os parametros (stake/limite/pin) NAO sao segredos: ficam em JSON local
atomico. O token/conta REAL ficam no cofre (Credential Manager), nao aqui.
"""
from __future__ import annotations

import json
import math
import os
import tempfile
import time
from pathlib import Path

_NOME_ARQUIVO = "config/real.json"
_ALVO_TOKEN_REAL = "OmniDayTrade/DerivTokenReal"
# v22x37zc (decisão registrada): o REAL so vale com o CLIQUE do usuario NA SESSAO
# atual do launcher. config valido sozinho (copiado, antigo, de outro boot)
# nunca compra: a sessao muda a cada start do launcher.
_NOME_SESSAO = "real-sessao.json"
_NOME_CLIQUE = "real-clique.json"


class AtivacaoRecusada(ValueError):
    """Ativacao do REAL recusada (sem confirmacao dupla ou param invalido)."""


class RaizRealAusente(AtivacaoRecusada):
    """Sem raiz canonica da config REAL (nem argumento, nem
    OMNI_REAL_CONFIG_ROOT, nem ODT_WORK_ROOT). Nunca cai no cwd."""


def _raiz_canonica(root=None) -> Path:
    if root is not None and str(root).strip():
        return Path(root)
    env = os.environ.get("OMNI_REAL_CONFIG_ROOT", "").strip()
    if env:
        return Path(env)
    wr = os.environ.get("ODT_WORK_ROOT", "").strip()
    if wr:
        return Path(wr)
    raise RaizRealAusente("real_config_sem_raiz")


def _path(root=None) -> Path:
    return _raiz_canonica(root) / _NOME_ARQUIVO


def _path_clique(root=None) -> Path:
    return _path(root).parent / _NOME_CLIQUE


def _path_sessao(root=None) -> Path:
    # <work_root>/real-sessao.json (config/real.json fica em <work_root>/config)
    return _path(root).parent.parent / _NOME_SESSAO


def _config_vazia() -> dict:
    return {"real_ativo": False, "real_stake": None,
            "real_limite_diario": None, "real_account_pin": None,
            "sem_limite_diario": False, "ativado_em": None}


def carregar(root=None) -> dict:
    """Le a config REAL. Ausente/corrompido = config vazia (fail-closed)."""
    try:
        p = _path(root)
    except RaizRealAusente:
        return _config_vazia()   # LER sem raiz: REAL desligado
    try:
        dados = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return _config_vazia()
    if not isinstance(dados, dict):
        return _config_vazia()
    cfg = _config_vazia()
    cfg["real_ativo"] = bool(dados.get("real_ativo"))
    cfg["real_stake"] = dados.get("real_stake")
    cfg["real_limite_diario"] = dados.get("real_limite_diario")
    cfg["real_account_pin"] = dados.get("real_account_pin")
    cfg["sem_limite_diario"] = bool(dados.get("sem_limite_diario"))
    cfg["ativado_em"] = dados.get("ativado_em")
    return cfg


def _gravar(cfg: dict, root=None) -> None:
    p = _path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(
        dir=str(p.parent), prefix=".real-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(cfg, fh, ensure_ascii=True, indent=1)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _valor_valido(v) -> bool:
    return (type(v) in (int, float) and not isinstance(v, bool)
            and math.isfinite(v) and v > 0)


def _params_validos(cfg: dict) -> bool:
    # Ajuste (o dono via assistente): o limite diario e OPCIONAL - vazio
    # (None) vale; presente, deve ser > 0 finito. Stake e pin seguem
    # OBRIGATORIOS.
    lim = cfg.get("real_limite_diario")
    return (_valor_valido(cfg.get("real_stake"))
            and (lim is None or _valor_valido(lim))
            and isinstance(cfg.get("real_account_pin"), str)
            and bool(cfg["real_account_pin"].strip()))


def ativo_e_valido(cfg: dict) -> bool:
    """True SO se o REAL esta ativo E os parametros sao validos."""
    return bool(cfg.get("real_ativo")) and _params_validos(cfg)


def ativar(stake, limite_diario, account_pin, *, root=None,
           now: int | None = None) -> dict:
    """Ativa o REAL (botao 'Ligar' na tela local).

    Decisao (canal do usuario, 17:16): SEM confirmacao dupla - o usuario
    digita o valor da entrada e clica em 'Ligar'. Stake SEM padrao:
    vazio/invalido = nao ativa (levanta AtivacaoRecusada).
    Ajuste (assistente): o LIMITE DIARIO e OPCIONAL - vazio (None)
    ativa SEM limite e grava sem_limite_diario=True (a tela mantem AVISO
    CLARO; texto PT/EN/ES no i18n do passo 5); limite presente INVALIDO
    = recusa com motivo 'limite_invalido' (NUNCA tratado como vazio).
    NUNCA compra: so grava o estado.
    """
    cfg = _config_vazia()
    cfg["real_stake"] = stake
    cfg["real_limite_diario"] = limite_diario
    cfg["real_account_pin"] = account_pin
    if not _params_validos(cfg):
        if limite_diario is not None and not _valor_valido(limite_diario):
            raise AtivacaoRecusada("limite_invalido")
        raise AtivacaoRecusada("parametros_invalidos")
    cfg["sem_limite_diario"] = limite_diario is None
    cfg["real_ativo"] = True
    cfg["ativado_em"] = int(now if now is not None else time.time())
    _gravar(cfg, root)
    return cfg


def desativar(root=None) -> dict:
    """Desativa o REAL (PARAR TUDO). Imediato e fail-closed."""
    cfg = carregar(root)
    cfg["real_ativo"] = False
    _gravar(cfg, root)
    try:
        _path_clique(root).unlink(missing_ok=True)
    except OSError:
        pass
    return cfg


def desativar_ao_reiniciar(root=None) -> dict:
    """Chamado pelo launcher no boot: o REAL volta DESLIGADO."""
    return desativar(root)


def main(argv=None) -> int:
    # v22x36o (decisão registrada item 1): CLI minimo para o launcher/boot
    # (PowerShell nao importa Python): o supervisor chama
    # `python -m engine.ops.real_config desativar-ao-reiniciar` no boot.
    import argparse
    p = argparse.ArgumentParser(prog='real_config')
    p.add_argument('comando', choices=['desativar-ao-reiniciar'])
    # pacote 5: raiz explicita (o mesmo work_root do launcher); sem ela vale a
    # env e, sem env, RaizRealAusente (rc != 0, o boot aborta)
    p.add_argument('--work-root', default=None)
    a = p.parse_args(argv)
    if a.comando == 'desativar-ao-reiniciar':
        desativar_ao_reiniciar(a.work_root)
    return 0


def gravar_params(stake, limite_diario, account_pin, *, root=None) -> dict:
    """Grava os parametros SEM ativar (o usuario digita antes de ativar)."""
    cfg = carregar(root)
    cfg["real_stake"] = stake
    cfg["real_limite_diario"] = limite_diario
    cfg["real_account_pin"] = account_pin
    cfg["real_ativo"] = False  # gravar params nunca ativa
    _gravar(cfg, root)
    return cfg


def _ler_json(p):
    try:
        d = json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return d if isinstance(d, dict) else None


def _grava_atomico(p, dados) -> None:
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=".real-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(dados, fh, ensure_ascii=True, indent=1)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def nova_sessao(root=None) -> str:
    """Chamada pelo launcher a CADA start: gera o id da sessao (aleatorio),
    desliga o REAL e invalida qualquer clique anterior. Levanta em falha
    (o launcher nao sobe: fail-closed)."""
    import secrets
    sid = secrets.token_hex(16)
    desativar(root)
    _grava_atomico(_path_sessao(root), {"sessao_id": sid,
                                        "criada_em": int(time.time())})
    return sid


def sessao_atual(root=None):
    try:
        d = _ler_json(_path_sessao(root))
    except RaizRealAusente:
        return None
    sid = d.get("sessao_id") if d else None
    return sid if isinstance(sid, str) and len(sid) >= 16 else None


def registrar_clique(root=None) -> bool:
    """Chamada SO pela rota de ativacao (clique humano) depois de ativar():
    amarra a ativacao atual a esta sessao. Sem sessao ativa = nao registra."""
    cfg = carregar(root)
    sid = sessao_atual(root)
    if sid is None or not ativo_e_valido(cfg):
        return False
    _grava_atomico(_path_clique(root), {"sessao_id": sid,
                                        "ativado_em": cfg.get("ativado_em")})
    return True


def clique_na_sessao(root=None) -> bool:
    """True SO se o REAL esta ativo E valido E o clique foi registrado na
    sessao ATUAL para ESTA ativacao. Qualquer erro = False."""
    try:
        cfg = carregar(root)
        if not ativo_e_valido(cfg):
            return False
        sid = sessao_atual(root)
        c = _ler_json(_path_clique(root))
        return bool(sid and c and c.get("sessao_id") == sid
                    and c.get("ativado_em") == cfg.get("ativado_em")
                    and cfg.get("ativado_em") is not None)
    except Exception:
        return False


# --- REAL seletivo por confianca (item 4, registro) ---------------
# Arquivo proprio (ativar() reescreve real.json inteiro e perderia o campo).
# SEM default: ausente = sem filtro extra (comportamento anterior, nenhum
# valor fixado ate o dono aprovar); presente e invalido = fail-closed.
_NOME_CONF_MIN = "real-conf-min.json"


def _path_conf_min(root=None) -> Path:
    return _path(root).parent / _NOME_CONF_MIN


def conf_min_ler(root=None):
    """(valor, ok). (None, True) = nao configurado (sem filtro);
    (valor, True) = limiar float em (0, 1]; (None, False) = arquivo
    presente mas invalido (o chamador NAO compra REAL)."""
    try:
        p = _path_conf_min(root)
    except RaizRealAusente:
        return None, False   # sem raiz: invalido = nao compra REAL
    if not p.exists():
        return None, True
    try:
        dados = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, False
    v = dados.get("real_conf_min") if isinstance(dados, dict) else None
    if (type(v) not in (int, float) or isinstance(v, bool)
            or not math.isfinite(v) or not 0.0 < v <= 1.0):
        return None, False
    return float(v), True


def conf_min_gravar(valor, root=None) -> None:
    """Grava o limiar (0, 1]; levanta AtivacaoRecusada se invalido."""
    if (type(valor) not in (int, float) or isinstance(valor, bool)
            or not math.isfinite(valor) or not 0.0 < valor <= 1.0):
        raise AtivacaoRecusada("conf_min_invalido")
    p = _path_conf_min(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"real_conf_min": float(valor)}),
                   encoding="utf-8")
    os.replace(tmp, p)


def confianca_permite_real(confianca, root=None):
    """(permite, motivo). Sem limiar = permite. Com limiar: confianca
    ausente/invalida ou abaixo = nao permite (motivo real_confianca_baixa);
    arquivo invalido = real_conf_min_invalido."""
    limiar, ok = conf_min_ler(root)
    if not ok:
        return False, "real_conf_min_invalido"
    if limiar is None:
        return True, None
    if (type(confianca) not in (int, float) or isinstance(confianca, bool)
            or not math.isfinite(confianca) or confianca < limiar):
        return False, "real_confianca_baixa"
    return True, None
