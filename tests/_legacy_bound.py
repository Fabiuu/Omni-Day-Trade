"""Helper de TESTE: ledger REAL (MemoryLedger) cujas operações são vinculadas
por chamada EXPLÍCITA à API de produção bind_operation_account logo após a
captura (conta 'a', demo, source='test_explicit'). Sem INSERT direto, sem
backdate de ingested: vale o clock do ledger. O link de outcome não altera
binding. Não prova E2E: o executor/guard ainda não chama bind antes do buy."""
from engine.agents.memory_ledger import MemoryLedger


class BoundLedger(MemoryLedger):
    TEST_ACCOUNT = 'a'

    def capture_decision(self, **kw):
        r = super().capture_decision(**kw)
        self.bind_operation_account(
            operation_id=str(kw['operation_id']), account_ref=self.TEST_ACCOUNT,
            environment='demo', source='test_explicit')
        return r
