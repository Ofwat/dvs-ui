"""Configuration-upload validation adapter for the admin use cases."""

from __future__ import annotations

from io import BytesIO
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
import zlib

from .checks import AVAILABLE_CHECKS


_CHECK_ALIASES = {
    "formula_difference": "formula_difference",
    "sheet_structure": "sheet_structure",
    "extra_sheet": "sheet_structure",
    "missing_reference_sheet": "sheet_structure",
    "formula_error": "formula_error",
    "unexpected_formula": "unexpected_formula",
}


class AdminConfigurationFileValidator:
    """Validate uploaded config syntax and XLSX package integrity."""

    MAX_PACKAGE_ENTRIES = 10_000
    MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
    MAX_PART_BYTES = 128 * 1024 * 1024
    MAX_WORKBOOK_XML_BYTES = 16 * 1024 * 1024

    @staticmethod
    def _load_rules(contents: bytes) -> dict:
        try:
            import yaml

            value = yaml.safe_load(contents)
        except Exception as exc:
            raise ValueError("The YAML file could not be read. Check its format and try again.") from exc
        if not isinstance(value, dict):
            raise ValueError("The YAML file must contain a configuration mapping.")
        return value

    def validate_rules(self, contents: bytes) -> None:
        self._load_rules(contents)

    def enabled_checks(self, contents: bytes) -> tuple[str, ...]:
        """Read enabled built-in checks from a simple list or DataPrepKit profile."""
        value = self._load_rules(contents)
        if "workbook_checks" in value:
            rules = value["workbook_checks"]
            if not isinstance(rules, list):
                raise ValueError("The YAML workbook_checks setting must be a list.")
            rule_values = []
            for rule in rules:
                if not isinstance(rule, dict) or not isinstance(rule.get("rule_code"), str):
                    raise ValueError("Each workbook check must have a rule_code.")
                enabled = rule.get("enabled", True)
                if not isinstance(enabled, bool):
                    raise ValueError("Each workbook check enabled setting must be true or false.")
                if enabled:
                    rule_values.append(rule["rule_code"])
        elif "checks" in value:
            rules = value["checks"]
            if not isinstance(rules, list) or any(not isinstance(rule, str) for rule in rules):
                raise ValueError("The YAML checks setting must be a list of check names.")
            rule_values = rules
        else:
            raise ValueError("Add a workbook_checks list or checks list to the YAML file.")

        unsupported = sorted({rule for rule in rule_values if rule not in _CHECK_ALIASES})
        if unsupported:
            raise ValueError(f"The YAML file includes unsupported checks: {', '.join(unsupported)}.")
        selected = {_CHECK_ALIASES[rule] for rule in rule_values}
        return tuple(check for check in AVAILABLE_CHECKS if check in selected)

    def validate_template(self, contents: bytes) -> None:
        try:
            with ZipFile(BytesIO(contents)) as package:
                entries = package.infolist()
                if len(entries) > self.MAX_PACKAGE_ENTRIES:
                    raise ValueError("The Excel template could not be opened. Upload a valid .xlsx workbook.")
                total_size = 0
                names = set()
                for entry in entries:
                    if entry.filename in names:
                        raise ValueError("The Excel template contains duplicate workbook parts and could not be opened.")
                    names.add(entry.filename)
                    total_size += entry.file_size
                    if (
                        entry.file_size > self.MAX_PART_BYTES
                        or total_size > self.MAX_UNCOMPRESSED_BYTES
                        or (entry.file_size and not entry.compress_size)
                        or (entry.compress_size and entry.file_size / entry.compress_size > 1000)
                    ):
                        raise ValueError("The Excel template is too large to process safely.")
                if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                    raise ValueError("The Excel template could not be opened. Upload a valid .xlsx workbook.")
                workbook_info = package.getinfo("xl/workbook.xml")
                if workbook_info.file_size > self.MAX_WORKBOOK_XML_BYTES:
                    raise ValueError("The Excel template workbook structure is too large to process safely.")
                workbook_xml = package.read("xl/workbook.xml")
                ElementTree.fromstring(workbook_xml)
        except (BadZipFile, OSError, KeyError, ElementTree.ParseError, RuntimeError, EOFError, zlib.error) as exc:
            raise ValueError("The Excel template could not be opened. Upload a valid .xlsx workbook.") from exc

