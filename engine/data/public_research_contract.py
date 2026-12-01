"""Prepared larger public-history contract. Pure parsing, no activation.

Keeps the initial3candle pilot boundary unchanged. A host must separately own
and authorize any connection, stream, storage, cadence or model provider call.
"""
from dataclasses import dataclass
from engine.data.current_public_contract import CurrentPublicConfig,candle_request,parse_candles
from engine.data.current_public_stream import BoundedTickState
from engine.relay.public_api_diagnostic import PUBLIC_OPTIONS_WS

@dataclass(frozen=True)
class ResearchHistoryConfig(CurrentPublicConfig):
    count:int=128
    def __post_init__(self):
        if self.endpoint!=PUBLIC_OPTIONS_WS or self.symbol!='R_100' or type(self.granularity_s) is not int or self.granularity_s!=60:
            raise ValueError('R_100/60s public research only')
        if type(self.count) is not int or not 65<=self.count<=128:
            raise ValueError('research history bounded65..128')

class ResearchTickState(BoundedTickState):
    """Finite2hstate preparation, no sockets or background service."""
    MAX_FRAMES=15000
    def __init__(self,*,duration_s=7200):
        if type(duration_s) is not int or not 60<=duration_s<=7200:raise ValueError('bounded research duration')
        super().__init__();self.duration_s=duration_s
    def check_idle(self,*,monotonic_now):
        # Preserve all base clock/idle validation without its10minpilotdeadline.
        started=self.started_monotonic
        try:
            self.started_monotonic=None
            super().check_idle(monotonic_now=monotonic_now)
        finally:self.started_monotonic=started
        if started is not None and monotonic_now-started>=self.duration_s:
            self._stop('research_checkpoint')
