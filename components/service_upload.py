from dash import html

from .validation_service import build_file_upload


def build_service_upload_block(label: str, upload_id: dict) -> html.Div:
    """Build a GOV.UK file input while retaining Dash's upload data handling."""

    return build_file_upload(label, upload_id, accept=".xlsx")
