"""Testes offline: balões de fala vêm sempre do voto real registrado.

Contrato da futura UI: texto verbatim do journal; ausência vira balão
marcado, nunca fala inventada. Sem rede, sem IA.
"""
import pytest

from engine.agents.speech_balloons import (
    PLACEHOLDER_NO_RECORD,
    balloons_from_vote_rows,
)


def _row(agent, approve, confidence, rationale, signal_id=7):
    return {
        "agent_name": agent,
        "approve": approve,
        "confidence": confidence,
        "rationale": rationale,
        "signal_id": signal_id,
    }


def test_balao_carrega_rationale_verbatim_com_proveniencia():
    rows = [
        _row("favor", True, 0.7, "tendência e momento alinhados no R_100"),
        _row("contra", False, 0.6, "notícia de alto impacto atrasada"),
        _row("synthesis", False, 0.4, "modelo indisponível (ModelTimeout), sem retry"),
    ]
    balloons = balloons_from_vote_rows(rows)
    assert [b.agent for b in balloons] == ["favor", "contra", "synthesis"]
    for row, balloon in zip(rows, balloons):
        assert balloon.text == row["rationale"]  # verbatim, sem reescrita
        assert balloon.origin == "journal"
        assert balloon.unavailable is False
        assert balloon.signal_id == 7
    # Rationale real de indisponibilidade também passa verbatim:
    assert balloons[2].text.startswith("modelo indisponível")


def test_rationale_ausente_vira_placeholder_marcado_nunca_inventado():
    for vazio in (None, "", "   "):
        [balloon] = balloons_from_vote_rows([_row("favor", False, 0.0, vazio)])
        assert balloon.text == PLACEHOLDER_NO_RECORD
        assert balloon.unavailable is True
        assert balloon.origin == "journal"


def test_sem_votos_sem_baloes():
    assert balloons_from_vote_rows([]) == []


def test_texto_do_balao_sempre_rastreia_para_registro_ou_placeholder():
    rows = [
        _row("favor", True, 0.9, "fala real A"),
        _row("contra", False, 0.1, ""),
        _row("technical", True, 0.5, "fala real B"),
    ]
    recorded = {r["rationale"] for r in rows if r["rationale"]}
    for balloon in balloons_from_vote_rows(rows):
        if balloon.unavailable:
            assert balloon.text == PLACEHOLDER_NO_RECORD
        else:
            assert balloon.text in recorded
