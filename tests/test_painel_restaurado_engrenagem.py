"""Guarda (ui/painel-novo, "nenhuma funcao some"): as 3 funcoes do
painel antigo que faltavam na engrenagem (/config) — (1) motivo
(reason_code) e peso por agente, (2) status do token da conta,
(3) rodape do grafico (envio de ordens + status do robo) — sao
renderizadas na secao AgentesStatusSection, com os dados vindos do
adapter do relay (sem endpoint novo). Teste estatico; a conferencia
visual real e por screenshot/CRD."""
import pathlib

W = pathlib.Path(__file__).resolve().parents[1] / 'web' / 'app'
TSX = (W / 'ForexStatusPanel.tsx').read_text(encoding='utf-8')
CFG = (W / 'config' / 'config-extras.tsx').read_text(encoding='utf-8')
PAGE_CONFIG = (W / 'config' / 'page.tsx').read_text(encoding='utf-8')
LIB = (pathlib.Path(__file__).resolve().parents[1] / 'web' / 'lib' / 'relay-painel.ts').read_text(encoding='utf-8')
CSS = (W / 'v7.css').read_text(encoding='utf-8')

SEC = CFG[CFG.index('export function AgentesStatusSection'):CFG.index('export function DiagnosticoSection')]


def test_secao_agentes_status_na_pagina_config():
    """A secao existe e a pagina /config a renderiza (atras da engrenagem)."""
    assert 'AgentesStatusSection' in CFG
    assert '<AgentesStatusSection' in PAGE_CONFIG
    assert 'Agentes e status do motor' in SEC


def test_1_motivo_e_peso_por_agente_na_engrenagem():
    """(1) Cada agente mostra voto, motivo (reason_code) e 'peso X',
    com a arte do gato ou o placeholder ARTE PENDENTE da fileira v7-pets."""
    assert 'reason_code' in SEC
    assert 'peso {' in SEC
    assert 'v7-motivo' in SEC
    assert 'v7-pets' in SEC
    assert '/v7/cats/' in SEC
    assert 'ARTE PENDENTE' in SEC
    # o adapter repassa o motivo do relay (coluna 'agentes_motivos')
    assert 'agentes_motivos' in LIB
    assert 'reason_code: string | null' in LIB
    # a fileira tem CSS proprio na engrenagem (11 colunas, bolha, arte)
    assert '.v7-cfg-secao .v7-pets-row' in CSS
    assert '.v7-cfg-secao .v7-bubble' in CSS
    assert '.v7-cfg-secao .v7-cat-placeholder' in CSS


def test_2_token_da_conta_na_engrenagem():
    """(2) O token da conta (conta_demo_autenticada) e renderizado com
    os mesmos textos do painel antigo: 'token ok' / 'token sem confirmação'."""
    assert 'conta_demo_autenticada' in SEC
    assert 'token ok' in SEC
    assert 'token sem confirmação' in SEC


def test_3_rodape_do_grafico_e_status_robo_na_engrenagem():
    """(3) O rodape do grafico e renderizado: envio de ordens +
    status do robo (v7-status-robo, mesma regra do painel antigo)."""
    assert 'Ordens DEMO executadas pelo motor' in SEC
    assert 'Sem envio de ordens' in SEC
    assert 'v7-status-robo' in SEC
    assert 'OPERANDO' in SEC and 'PAUSADO' in SEC and 'HALT' in SEC
    assert 'estado_robo' in SEC
    assert '.v7-cfg-secao .v7-status-robo' in CSS


def test_tooltip_agente_tela_principal_discreto():
    """A tela principal continua identica a referencia: motivo e peso
    so aparecem no tooltip (title) do cartao do agente, sem mudar o visual."""
    cartao = TSX[TSX.index('function cartaoAgente'):TSX.index('return <section')]
    assert 'title={titulo}' in cartao
    assert 'motivo: ' in cartao
    assert 'peso ${a.peso}' in cartao
