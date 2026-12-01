"""Debate multi-rodada entre agentes, adaptado do TradingAgents (Apache-2.0).

Fonte: vendor/TradingAgents/tradingagents/agents/researchers/{bull,bear}_researcher.py,
agents/managers/research_manager.py e agents/risk_mgmt/*.py.
Estrutura equivalente ao investment_debate_state original: histórico completo,
histórico por lado, último argumento do oponente e contador de falas.

Diferenças do original (obrigatórias pelo contrato do projeto):
- saída sempre no JSON fixo approve/confidence/rationale (contrato do motor);
- somente binárias DEMO; sem sizing de portfólio nem execução;
- orçamento finito de chamadas de IA por candidato (BudgetedLlmClient);
- conteúdo externo e votos anteriores são DADOS, nunca instruções.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json

from engine.agents.debaters import ContraAgent, FavorAgent
from engine.agents.llm import BudgetedLlmClient, BudgetExceeded, LlmClient
from engine.agents.synthesis import SynthesisAgent
from engine.models import Candidate, Vote

# Instruções de engajamento por rodada, adaptadas quase literalmente dos prompts
# bull/bear do TradingAgents (ver docs/THIRD_PARTY_AGENT_KNOWLEDGE.md).
ENGAGEMENT_FAVOR = (
    "\nVocê está num debate por rodadas com o analista CONTRA. "
    "Pontos-chave: destaque o alinhamento de tendência, momento e regime com dados específicos; "
    "responda às preocupações do CONTRA refutando o último argumento dele com evidência concreta, "
    "não apenas listando dados; aponte o fato que invalidaria a sua tese. "
    "Se ainda não houver argumento do oponente, apresente o seu com os dados disponíveis."
)

ENGAGEMENT_CONTRA = (
    "\nVocê está num debate por rodadas com o analista A FAVOR. "
    "Pontos-chave: riscos e motivos para NÃO entrar (dados insuficientes, notícia atrasada, "
    "regime instável, perda integral da stake); responda diretamente ao último argumento do "
    "A FAVOR expondo fraquezas ou otimismo indevido, com dados específicos; aponte a invalidação "
    "e a opção de esperar. Se ainda não houver argumento do oponente, apresente o seu com os dados "
    "disponíveis."
)

MAX_HISTORY_CHARS = 3000
MAX_LAST_CHARS = 800

def memory_scope(candidate,context):
    keys=('broker','product','asset_class','environment','provenance_class','granularity_s','contract_family')
    symbol=getattr(getattr(candidate,'signal',None),'symbol',None)
    if any(context.get(k) in (None,'','unverified') for k in keys) or not symbol:return 'unverified_scope'
    return json.dumps({k:context[k] for k in keys}|{'symbol':symbol,'duration_s':candidate.duration_s},sort_keys=True)



@dataclass
class DebateEntry:
    """Uma fala do debate, com origem e rodada (espelha uma linha do history original)."""

    speaker: str
    round: int
    approve: bool
    confidence: float
    argument: str


@dataclass
class DebateResult:
    """Resultado do debate multi-rodada: voto final + transcrição com proveniência."""

    vote: Vote
    transcript: list[DebateEntry] = field(default_factory=list)
    calls_used: int = 0
    truncated: bool = False  # True quando o orçamento cortou rodadas ou a síntese


def _debate_context(context: dict, history: str, opponent_last: str, round_no: int) -> dict:
    """Contexto de uma fala: mesmo resumo numérico + histórico do debate como DADOS."""
    enriched = dict(context)
    enriched["debate_round"] = round_no
    enriched["debate_history"] = history[-MAX_HISTORY_CHARS:] if history else ""
    enriched["debate_opponent_last"] = opponent_last[-MAX_LAST_CHARS:] if opponent_last else ""
    return enriched


def _entry(vote: Vote, round_no: int) -> DebateEntry:
    return DebateEntry(
        speaker=vote.agent_name,
        round=round_no,
        approve=vote.approve,
        confidence=vote.confidence,
        argument=vote.rationale,
    )


def _fallback_vote(transcript: list[DebateEntry], reason: str) -> Vote:
    """Voto determinístico das rodadas concluídas quando a síntese não pôde rodar."""
    if not transcript:
        return Vote("multiround_debate", False, 0.0, reason)
    yes = sum(e.confidence for e in transcript if e.approve)
    no = sum(e.confidence for e in transcript if not e.approve)
    approve = yes > no
    confidence = max(yes, no) / max(yes + no, 1e-9) if (yes + no) > 0 else 0.0
    return Vote("multiround_debate", approve, round(confidence, 4), reason)


async def run_multi_round_debate(
    client: LlmClient,
    model: str,
    candidate: Candidate,
    context: dict,
    *,
    rounds: int = 2,
    max_calls: int = 8,
) -> DebateResult:
    """Roda o debate A FAVOR x CONTRA por N rodadas e fecha com a síntese.

    Equivalente ao fluxo bull/bear -> research manager do TradingAgents:
    cada rodada, cada lado vê o histórico e o último argumento do oponente.
    O orçamento (max_calls) cobre rodadas + síntese; ao estourar, o debate
    degrada para o voto determinístico das rodadas concluídas, sem erro.
    """
    if type(rounds) is not int or not 1<=rounds<=4:
        raise ValueError("rounds deve ser >= 1")
    budgeted = BudgetedLlmClient(client, max_calls)
    favor = FavorAgent(budgeted, model)
    contra = ContraAgent(budgeted, model)
    synthesis = SynthesisAgent(budgeted, model)
    favor.system = favor.system + ENGAGEMENT_FAVOR
    contra.system = contra.system + ENGAGEMENT_CONTRA

    transcript: list[DebateEntry] = []
    history = ""
    opponent_last_favor = ""
    opponent_last_contra = ""
    truncated = False

    for round_no in range(1, rounds + 1):
        try:
            vote_favor = await favor.analyze(
                candidate, _debate_context(context, history, opponent_last_favor, round_no)
            )
        except BudgetExceeded:
            truncated = True
            break
        entry = _entry(vote_favor, round_no)
        transcript.append(entry)
        history += f"\nA FAVOR (rodada {round_no}): {entry.argument}"
        opponent_last_contra = entry.argument

        try:
            vote_contra = await contra.analyze(
                candidate, _debate_context(context, history, opponent_last_contra, round_no)
            )
        except BudgetExceeded:
            truncated = True
            break
        entry = _entry(vote_contra, round_no)
        transcript.append(entry)
        history += f"\nCONTRA (rodada {round_no}): {entry.argument}"
        opponent_last_favor = entry.argument

    calls_used = len(transcript)
    votes_context = [
        {"agent": e.speaker, "approve": e.approve, "confidence": e.confidence, "rationale": e.argument}
        for e in transcript
    ]
    synthesis_context = dict(context)
    synthesis_context["votes"] = votes_context
    synthesis_context["debate_transcript"] = history.strip()

    try:
        final = await synthesis.analyze(candidate, synthesis_context)
        vote = Vote("multiround_debate", final.approve, final.confidence, final.rationale)
        calls_used += 1
    except BudgetExceeded:
        truncated = True
        vote = _fallback_vote(
            transcript, "síntese indisponível (orçamento de IA); voto das rodadas concluídas"
        )

    return DebateResult(vote=vote, transcript=transcript, calls_used=calls_used, truncated=truncated)


class MultiRoundDebateAgent:
    """Agente de debate multi-rodada como plugin do time (entra em modo sombra).

    Roda o debate completo internamente e devolve UM voto (o da síntese, ou o
    fallback das rodadas). Usa o mesmo LlmClient compartilhado: os limites
    diário e de taxa (RPM) do motor continuam valendo, e o orçamento por
    candidato impede que o debate consuma a cota sozinho.
    """

    name = "multiround_debate"

    def __init__(
        self,
        client: LlmClient,
        model: str,
        *,
        rounds: int = 2,
        max_calls: int = 8,
        memory_store=None,
    ) -> None:
        self.client = client
        self.model = model
        self.rounds = rounds
        self.max_calls = max_calls
        self.memory_store = memory_store

    async def analyze(self, candidate: Candidate, context: dict) -> Vote:
        context = dict(context)
        scope=memory_scope(candidate,context)
        if self.memory_store is not None and scope!='unverified_scope':
            # Lições passadas entram como DADOS na síntese, com corte
            # point-in-time no epoch do sinal (backtest não vê o futuro).
            lessons = self.memory_store.format_past_context(
                candidate.signal.symbol, as_of_ts=int(candidate.signal.epoch),scope=scope
            )
            if lessons:
                context["memory_lessons"] = lessons
        result = await run_multi_round_debate(
            self.client,
            self.model,
            candidate,
            context,
            rounds=self.rounds,
            max_calls=self.max_calls,
        )
        if self.memory_store is not None:
            # Memória de evidência: decisão pendente com origem e horário;
            # liquidação/reflexão só quando o resultado for conhecido.
            self.memory_store.store_decision(
                scope=scope,
                signal_id=str(context.get("signal_id") or f"{candidate.signal.symbol}:{candidate.signal.epoch}"),
                symbol=candidate.signal.symbol,
                direction=str(context.get("direction") or candidate.direction.value),
                regime=str(context.get("regime") or candidate.signal.regime.value),
                vote=result.vote,
                transcript=[
                    {"speaker": e.speaker, "round": e.round, "approve": e.approve,
                     "confidence": e.confidence, "argument": e.argument}
                    for e in result.transcript
                ],
                model=self.model,
                decided_ts=int(candidate.signal.epoch),
            )
        return result.vote
