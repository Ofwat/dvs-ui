from __future__ import annotations

from .get_started import build_get_started_content
from .home import build_home_content, build_home_masthead
from .basic_validation import build_basic_validation_content
from .services import build_services_content
from .dimension_loader_service import (
    DIMENSION_LOADER_SERVICE,
    build_dimension_loader_content,
)
from .interim_solution_service import (
    INTERIM_SOLUTION_SERVICE,
    build_interim_solution_content,
)
from .data_validation_service import (
    SERVICE_DETAIL_PAGES,
    build_mode_detail,
    build_service_detail_content,
)


_BASE_DEFINITIONS = [
    {
        "label": "Home",
        "path": "/",
        "content": build_home_content,
        "masthead": build_home_masthead,
        "nav": False,
        "nav_class": "govuk-service-navigation",
        "show_phase": True,
    },
    {
        "label": "Basic validation",
        "path": "/basic-validation",
        "content": build_basic_validation_content,
        "nav": False,
        "nav_class": "govuk-service-navigation",
        "show_phase": True,
    },
    {
        "label": "Get started",
        "path": "/get-started",
        "content": build_get_started_content,
        "nav": True,
        "nav_class": "govuk-service-navigation",
        "show_phase": True,
    },
    {
        "label": "Services",
        "path": "/services",
        "content": build_services_content,
        "nav": True,
        "nav_class": "govuk-service-navigation",
        "show_phase": True,
    },
]

_DETAIL_PAGE_DEFINITIONS = []
_DETAIL_PAGE_DEFINITIONS.append(
    {
        "label": DIMENSION_LOADER_SERVICE["label"],
        "path": DIMENSION_LOADER_SERVICE["path"],
        "content": build_dimension_loader_content,
        "nav": False,
        "nav_class": "govuk-service-navigation",
        "show_phase": True,
    }
)
_DETAIL_PAGE_DEFINITIONS.append(
    {
        "label": INTERIM_SOLUTION_SERVICE["label"],
        "path": INTERIM_SOLUTION_SERVICE["path"],
        "content": build_interim_solution_content,
        "nav": False,
        "nav_class": "govuk-service-navigation",
        "show_phase": True,
    }
)
for service in SERVICE_DETAIL_PAGES:
    _DETAIL_PAGE_DEFINITIONS.append(
        {
            "label": service["label"],
            "path": service["path"],
            "content": lambda service=service: build_service_detail_content(service),
            "nav": False,
            "nav_class": "govuk-service-navigation",
            "show_phase": True,
        }
    )
    for mode in service.get("modes", []):
        _DETAIL_PAGE_DEFINITIONS.append(
            {
                "label": f"{service['label']} - {mode['label']}",
                "path": f"{service['path']}/{mode['slug']}",
                "content": lambda service=service, mode=mode: build_mode_detail(service, mode),
                "nav": False,
                "nav_class": "govuk-service-navigation",
                "show_phase": True,
            }
        )

_DEFINITIONS = _BASE_DEFINITIONS + _DETAIL_PAGE_DEFINITIONS


def _normalize_path(pathname: str | None) -> str:
    if not pathname:
        return "/"
    trimmed = pathname.rstrip("/")
    return trimmed if trimmed else "/"


def _build_page_payload(definition: dict, *, local_mode: bool = False) -> dict:
    masthead_builder = definition.get("masthead")
    is_home = definition["path"] == "/"
    masthead_children = (
        [masthead_builder(local_mode=local_mode)]
        if masthead_builder and is_home
        else [masthead_builder()]
        if masthead_builder
        else []
    )
    content = (
        definition["content"](local_mode=local_mode)
        if is_home
        else definition["content"]()
    )
    return {
        "label": definition["label"],
        "path": definition["path"],
        "content": content,
        "masthead": masthead_children,
        "nav": definition.get("nav", False),
        "nav_class": definition.get("nav_class", "govuk-service-navigation"),
        "show_phase": definition.get("show_phase", False),
    }


def get_page_by_path(pathname: str | None, *, local_mode: bool = False) -> dict:
    normalized = _normalize_path(pathname)
    for definition in _DEFINITIONS:
        if definition["path"] == normalized:
            return _build_page_payload(definition, local_mode=local_mode)
    return _build_page_payload(_DEFINITIONS[0], local_mode=local_mode)


def get_navigation_pages() -> list[dict]:
    return [
        {"label": definition["label"], "path": definition["path"]}
        for definition in _DEFINITIONS
        if definition.get("nav", False)
    ]


DEFAULT_PAGE = get_page_by_path(None)
