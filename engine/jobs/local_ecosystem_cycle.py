"""Finite local collector/queue/context composition. No built-in network or orders.

The host injects authorized fetchers, key, receiver and Windows resource backend.
Resource checks occur BETWEEN synchronous stages, not during a blocked fetcher.
This is not a service/watchdog, timeout, cloud host or installer. No automatic
retry: a failed single-use session remains latched and queued data is retained.
"""
from pathlib import Path
from engine.bridge.pc_cloud_bridge import LocalQueue
from engine.jobs.metric_context_cycle import drain_metric_context
from engine.ops.coletor_fontes import collect
from engine.data.evidence_contract import assemble_evidence
from engine.ops.supervisor import Supervisor
from engine.relay.resource_guard import ResourceGuard

SCOPES = (('VIX', 'index'),)


class LocalEcosystemCycle:
    def __init__(self, root, *, fetchers, key, receiver, resource_backend=None,
                 resource_clock=None):
        root = Path(root)
        if root.is_symlink() or not root.is_dir():
            raise ValueError('existing local project directory required')
        if type(key) is not bytes or len(key) < 32:
            raise ValueError('bridge key must have at least 32 bytes')
        self.root = root.resolve()
        self.queue = LocalQueue(self.root)
        self.fetchers, self.key, self.receiver = fetchers, key, receiver
        self.used = False
        self.blocked = False
        self.block_reason = None
        options = dict(backend=resource_backend)
        if resource_clock is not None:
            options['clock'] = resource_clock
        self.guard = ResourceGuard(self._block, **options)

    def _block(self, reason):
        self.blocked = True
        self.block_reason = reason

    def _checkpoint(self):
        if not self.guard.check_once():
            raise RuntimeError('resource_checkpoint_failed')

    def run_once(self, *, now):
        if type(now) is not int or now < 0:
            raise ValueError('integer UTC clock required')
        if self.used:
            raise RuntimeError('single_use_session')
        self.used = True
        report = dict(schema='omnidayt.local_cycle.v1', checked_at=now,
                      status='incomplete', stages=[], contexts={}, orders=False,
                      model_calls=False, calibrated=False, network_owned_by_host=True,
                      guard_scope='sampled_between_synchronous_stages', cloud_started=False)

        def work():
            self._checkpoint()
            collection = collect(self.fetchers, self.queue, self.key, now=now)
            report['collection'] = dict(accepted=collection['accepted'],
                                       queued=len(collection['queued']),
                                       failed=collection['failed'])
            report['stages'].append('collected_to_local_queue')
            for symbol, asset_class in SCOPES:
                self._checkpoint()
                payload = drain_metric_context(
                    self.queue, self.receiver, symbol=symbol, asset_class=asset_class,
                    output=self.root / f'metric_context_{symbol}.json', now=now)
                current = assemble_evidence(payload['evidence']['accepted'], symbol=symbol,
                                            asset_class=asset_class, now=now)
                report['contexts'][symbol] = dict(
                    accepted=len(current['accepted']),
                    rejected=(len(current['rejected']) +
                              sum(r['reason'] != 'wrong_symbol_scope' for r in payload['bridge']['rejected'])),
                    status='prepared_not_consumed' if current['accepted'] else 'unavailable')
                report['stages'].append('context_' + symbol)
            self._checkpoint()
            context_problem = any(x['rejected'] or not x['accepted'] for x in report['contexts'].values())
            report['status'] = ('partial' if collection['failed'] or context_problem
                                else 'prepared_not_consumed')

        # Deliberately no automatic retry of fetcher/budget or uncertain writes.
        supervisor = Supervisor(work, max_restarts=1)
        try:
            if not self.guard.start():
                report['status'] = 'blocked'
            else:
                report['supervisor'] = supervisor.tick(0.)
                if report['supervisor'] == 'latched':
                    report['status'] = 'incomplete'
                    report['error_class'] = supervisor.state.last_error
            report['queue_remaining'] = len(self.queue.pending())
            report['resource_blocked'] = self.blocked
            report['resource_reason'] = self.block_reason
            return report
        finally:
            self.guard.stop()
