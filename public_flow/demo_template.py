"""Generate an XLSX fixture compatible with all four basic checks."""

from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import PatternFill


def build_demo_template() -> bytes:
    output = BytesIO()
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.title = "Data"
    worksheet["A1"] = "Reported value"
    worksheet["A2"].fill = PatternFill(fill_type="solid", fgColor="FFFFFF00")
    workbook.save(output)
    workbook.close()
    return output.getvalue()
