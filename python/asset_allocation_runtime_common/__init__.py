from asset_allocation_runtime_common.api_gateway_auth import build_access_token_provider
from asset_allocation_runtime_common.backtest_results import (
    BACKTEST_RESULTS_SCHEMA_VERSION,
    persist_backtest_results,
)
from asset_allocation_runtime_common.backtest_repository import BacktestRepository
from asset_allocation_runtime_common.control_plane_transport import (
    ControlPlaneRequestError,
    ControlPlaneTransport,
    ControlPlaneTransportConfig,
)
from asset_allocation_runtime_common.job_metadata import (
    JOB_METADATA_TAGS,
    JobMetadataResolution,
    catalog_job_names,
    expected_job_metadata,
    resolve_job_metadata,
    validate_job_metadata_tags,
)
from asset_allocation_runtime_common.kalshi_accounts import (
    build_kalshi_lineage,
    normalize_kalshi_account_limits,
    normalize_kalshi_account_snapshot,
    normalize_kalshi_balance,
    normalize_kalshi_fills_page,
    normalize_kalshi_historical_cutoff,
    normalize_kalshi_orders_page,
    normalize_kalshi_positions_page,
    project_kalshi_fills,
    project_kalshi_orders,
    project_kalshi_positions,
    source_payload_hash,
)
from asset_allocation_runtime_common.intraday_repository import IntradayRepository
from asset_allocation_runtime_common.notification_repository import NotificationRepository
from asset_allocation_runtime_common.strategy_publication_repository import StrategyPublicationRepository
from asset_allocation_runtime_common.ranking_repository import RankingRepository
from asset_allocation_runtime_common.regime_repository import RegimeRepository
from asset_allocation_runtime_common.results_repository import ResultsRepository
from asset_allocation_runtime_common.strategy_repository import (
    StrategyRepository,
    normalize_strategy_config_document,
)
from asset_allocation_runtime_common.universe_repository import UniverseRepository

__all__ = [
    "BacktestRepository",
    "BACKTEST_RESULTS_SCHEMA_VERSION",
    "ControlPlaneRequestError",
    "ControlPlaneTransport",
    "ControlPlaneTransportConfig",
    "IntradayRepository",
    "JOB_METADATA_TAGS",
    "JobMetadataResolution",
    "NotificationRepository",
    "RankingRepository",
    "RegimeRepository",
    "ResultsRepository",
    "StrategyRepository",
    "StrategyPublicationRepository",
    "SymbolEnrichmentRepository",
    "UniverseRepository",
    "build_access_token_provider",
    "build_kalshi_lineage",
    "catalog_job_names",
    "expected_job_metadata",
    "normalize_kalshi_account_limits",
    "normalize_kalshi_account_snapshot",
    "normalize_kalshi_balance",
    "normalize_kalshi_fills_page",
    "normalize_kalshi_historical_cutoff",
    "normalize_kalshi_orders_page",
    "normalize_kalshi_positions_page",
    "normalize_strategy_config_document",
    "persist_backtest_results",
    "project_kalshi_fills",
    "project_kalshi_orders",
    "project_kalshi_positions",
    "resolve_job_metadata",
    "source_payload_hash",
    "validate_job_metadata_tags",
]


def __getattr__(name: str):
    if name == "SymbolEnrichmentRepository":
        from asset_allocation_runtime_common.symbol_enrichment_repository import SymbolEnrichmentRepository

        return SymbolEnrichmentRepository
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
