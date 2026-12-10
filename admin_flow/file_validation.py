"""Configuration-upload validation adapter for the admin use cases."""

from __future__ import annotations

from io import BytesIO
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile
import zlib


class AdminConfigurationFileValidator:
    """Validate uploaded config syntax and XLSX package integrity."""

    MAX_PACKAGE_ENTRIES = 10_000
    MAX_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
    MAX_PART_BYTES = 128 * 1024 * 1024
    MAX_WORKBOOK_XML_BYTES = 16 * 1024 * 1024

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
                entries = package.infolist()
                if len(entries) > self.MAX_PACKAGE_ENTRIES:
                    raise ValueError("The Excel template could not be opened. Upload a valid .xlsx workbook.")
                total_size = 0
                names = set()
                for entry in entries:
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

