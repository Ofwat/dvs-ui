"""Configuration-upload validation adapter for the admin use cases."""

from __future__ import annotations

from io import BytesIO
from zipfile import BadZipFile, ZipFile


class AdminConfigurationFileValidator:
    """Validate uploaded config syntax and XLSX package integrity."""

    def validate_rules(self, contents: bytes) -> None:
        try:
            import yaml

            value = yaml.safe_load(contents)
        except Exception as exc:
            raise ValueError("The YAML file could not be read. Check its format and try again.") from exc
        if not isinstance(value, dict):
            raise ValueError("The YAML file must contain a configuration mapping.")

    def validate_template(self, contents: bytes) -> None:
        try:
            with ZipFile(BytesIO(contents)) as package:
                if "xl/workbook.xml" not in package.namelist() or package.testzip() is not None:
                    raise ValueError("The Excel template could not be opened. Upload a valid .xlsx workbook.")
        except (BadZipFile, OSError) as exc:
            raise ValueError("The Excel template could not be opened. Upload a valid .xlsx workbook.") from exc

