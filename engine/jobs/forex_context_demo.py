"""Explicit finite DEMO/NO_BUY composition. No clients, keys, scheduler or service."""
from engine.jobs.forex_demo_host import run_forex_demo
from engine.data.ff_calendar import FFCalendarRuntime
from engine.data.forex_context_role_provider import collect_context_role_inputs
from engine.storage.forex_shadow_json_export import export_shadow_operations


async def run_context_demo(root, *, agents, packet_provider, roles_enabled=False,
                           calendar_runtime=None, broker_status=None,
                           usd_context_provider=None, max_age_s=120,
                           atlas_max_adjustment=0.05, operation_json_enabled=False,
                           max_cycles=1, clock=None, monotonic=None, code_hash=None,
                           payout_total_config=None, memory_account_ref=None,
                           capture_observed_evidence=False, observe_cycle_journal=False,
                           pairs=None):
    if type(capture_observed_evidence) is not bool:
        raise ValueError('strict_capture_boolean_required')
    if type(observe_cycle_journal) is not bool or (observe_cycle_journal and not capture_observed_evidence):
        raise ValueError('cycle_observer_requires_explicit_capture')
    capture_factory=None
    if capture_observed_evidence:
        from engine.application.forex_collection_materializer import ObservedForexCapture
        capture_factory=ObservedForexCapture
        if observe_cycle_journal:
            from uuid import uuid4
            from engine.application.forex_observed_cycle import ObservedCycleJournal
            session_id=uuid4().hex
            def capture_factory(conn):
                return ObservedForexCapture(conn,cycle_journal=ObservedCycleJournal(conn,session_id=session_id))
    if type(roles_enabled) is not bool or type(operation_json_enabled) is not bool:
        raise ValueError('strict_boolean_required')
    if type(max_age_s) not in (int,float) or not 0 < max_age_s <= 86400:
        raise ValueError('invalid_max_age_s')
    if roles_enabled and (not isinstance(calendar_runtime,FFCalendarRuntime)
                          or not callable(broker_status) or not callable(usd_context_provider)):
        raise ValueError('explicit_context_providers_required')
    async def role_provider(symbol):
        return await collect_context_role_inputs(symbol,calendar_runtime=calendar_runtime,
            broker_status=broker_status,usd_context_provider=usd_context_provider,max_age_s=max_age_s)
    return await run_forex_demo(root,agents=agents,packet_provider=packet_provider,
        max_cycles=max_cycles,clock=clock,monotonic=monotonic,code_hash=code_hash,
        memory_account_ref=memory_account_ref,capture_observed_evidence=capture_observed_evidence,
        observed_evidence_factory=capture_factory,
        forex_payout_total_config=payout_total_config,
        forex_context_roles_enabled=roles_enabled,
        forex_context_role_provider=role_provider if roles_enabled else None,
        forex_atlas_max_adjustment=atlas_max_adjustment,
        operation_json_enabled=operation_json_enabled,
        operation_json_exporter=export_shadow_operations if operation_json_enabled else None,
        pairs=pairs)
