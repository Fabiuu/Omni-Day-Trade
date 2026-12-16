"""Configuração do motor. Completo: não alterar salvo nova variável de ambiente."""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import field_validator
from engine.data.market_domain import MarketDomain
from decimal import Decimal, InvalidOperation


class Settings(BaseSettings):
    """Lê variáveis do ambiente e do arquivo .env (ver .env.example)."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    deriv_app_id: int = 1089
    deriv_api_token: str = ""
    deriv_ws_url: str = "wss://ws.derivws.com/websockets/v3"
    # Universo vivo e forex; sintetico so por opt-in explicito de
    # ferramenta/ensaio (nunca default de producao).
    deriv_symbols: str = "frxEURUSD"
    database_path: str = "data/robo.db"
    ai_provider: str = ""
    ai_api_key: str = ""
    ai_model_cheap: str = ""
    ai_model_strong: str = ""
    ai_daily_call_limit: int = 200
    # T65: market domain (binary only)
    market_domain: MarketDomain = MarketDomain.BINARY
    # T141: ciclo paper por preço (simulação; escopo proxy separado, sem ordem)
    enable_paper_cycle: bool = False
    # Ponte PC-nuvem-celular (frente F): desligada sem chave. Chave HMAC
    # compartilhada PC<->relay, 32 bytes em hex; nunca commitar valor real.
    pc_bridge_key: str = ""
    pc_bridge_owner: str = ""
    pc_bridge_device: str = "pc"

    forex_min_payout_total: Decimal = Decimal('1.75')

    @field_validator('forex_min_payout_total', mode='before')
    @classmethod
    def _validate_min_payout(cls, v):
        if isinstance(v, bool):
            raise ValueError('forex_min_payout_total cannot be boolean')
        if isinstance(v, str) and v.lower() in ('true', 'false'):
            raise ValueError('forex_min_payout_total cannot be boolean')
        try:
            d = Decimal(str(v))
        except (InvalidOperation, ValueError, TypeError):
            raise ValueError('forex_min_payout_total must be a valid decimal string')
        if not d.is_finite():
            raise ValueError('forex_min_payout_total must be finite')
        if d < Decimal('1') or d > Decimal('100'):
            raise ValueError('forex_min_payout_total must be >= 1 and <= 100')
        return d

    @property
    def symbols(self) -> list[str]:
        return [s.strip() for s in self.deriv_symbols.split(",") if s.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
