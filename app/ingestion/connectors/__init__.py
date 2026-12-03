"""Connector registry. A source is available here only after its real format was verified."""

from __future__ import annotations

import inspect

from app.ingestion.connectors.base import FetchMode, SourceConnector
from app.ingestion.connectors.cdc_fluview import CdcFluViewConnector
from app.ingestion.connectors.flunet import FluNetConnector
from app.ingestion.connectors.nih_bulletin import NihBulletinConnector
from app.ingestion.errors import IngestionError

# Not registered on purpose (not implemented / not yet verified): cdc_nwss -- a real, public
# Socrata dataset was identified (see docs/source_notes_cdc_nwss.md) but its column schema was
# never confirmed from this sandbox, so no parser is implemented yet. Still seeded in
# data_sources but disabled.
_REGISTRY: dict[str, type[SourceConnector]] = {
    FluNetConnector.slug: FluNetConnector,
    CdcFluViewConnector.slug: CdcFluViewConnector,
    NihBulletinConnector.slug: NihBulletinConnector,
}


def available_sources() -> list[str]:
    return sorted(_REGISTRY)


def fetch_mode(slug: str) -> FetchMode | None:
    """How a source's connector acquires data, or None when no connector is registered."""
    factory = _REGISTRY.get(slug)
    return getattr(factory, "fetch_mode", None) if factory is not None else None


def get_connector(slug: str, **kwargs: object) -> SourceConnector:
    """Build a connector. Shared HTTP settings (retry_policy, max_bytes, timeout_seconds) are
    passed only to connectors whose constructor accepts them, so one call site serves all."""
    try:
        factory = _REGISTRY[slug]
    except KeyError:
        raise IngestionError(
            f"No connector for source {slug!r}. Available: {', '.join(available_sources())}."
        ) from None
    accepted = inspect.signature(factory).parameters
    if not any(p.kind is inspect.Parameter.VAR_KEYWORD for p in accepted.values()):
        kwargs = {k: v for k, v in kwargs.items() if k in accepted}
    return factory(**kwargs)
