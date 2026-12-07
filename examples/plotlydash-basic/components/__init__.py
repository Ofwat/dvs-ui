"""Reusable GOV.UK component builders for the example."""

from .footer import build_footer
from .header import build_header
from .phase import build_phase_banner
from .service_navigation import DEFAULT_NAV_ITEMS, build_service_navigation

__all__ = [
    "build_header",
    "build_footer",
    "build_service_navigation",
    "build_phase_banner",
    "DEFAULT_NAV_ITEMS",
]

