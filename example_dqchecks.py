import argparse
from io import BytesIO
from pathlib import Path

import pandas as pd
import openpyxl


def _open_workbook(source: bytes | Path, *, data_only: bool):
    """Open workbook bytes in memory or accept a path for the command-line tool."""
    workbook_source = BytesIO(source) if isinstance(source, bytes) else source
    return openpyxl.load_workbook(workbook_source, data_only=data_only)


def perform_checks(template_source: bytes | Path, company_source: bytes | Path) -> pd.DataFrame:
    """Run the workbook checks without writing uploaded workbook bytes to disk."""
    import dqchecks

    workbooks = []
    try:
        wb_template = _open_workbook(template_source, data_only=False)
        workbooks.append(wb_template)
        wb_template_dataonly = _open_workbook(template_source, data_only=True)
        workbooks.append(wb_template_dataonly)

        wb_company = _open_workbook(company_source, data_only=False)
        workbooks.append(wb_company)
        wb_company_dataonly = _open_workbook(company_source, data_only=True)
        workbooks.append(wb_company_dataonly)

        outputs = []
        result = dqchecks.panacea.find_formula_differences(wb_template, wb_company)
        if isinstance(result, pd.DataFrame):
            outputs.append(result)
        result = dqchecks.panacea.find_formula_errors(wb_company_dataonly)
        if isinstance(result, pd.DataFrame):
            outputs.append(result)
        result = dqchecks.panacea.find_missing_sheets(wb_template_dataonly, wb_company_dataonly)
        if isinstance(result, pd.DataFrame):
            outputs.append(result)
        result = dqchecks.panacea.find_shape_differences(wb_template, wb_company)
        if isinstance(result, pd.DataFrame):
            outputs.append(result)
        result = dqchecks.panacea.find_pk_errors(wb_company_dataonly, "^fOut_", "Reference")
        if isinstance(result, pd.DataFrame):
            outputs.append(result)

        if not outputs:
            return pd.DataFrame()

        return pd.concat(outputs, ignore_index=True).drop_duplicates().reset_index(drop=True)
    finally:
        for workbook in workbooks:
            workbook.close()


def main():
    parser = argparse.ArgumentParser(description="Run dqchecks on a template and company workbook.")
    parser.add_argument("template", type=Path, help="Path to the template XLSX file.")
    parser.add_argument("company", type=Path, help="Path to the company XLSX file.")
    args = parser.parse_args()

    perform_checks(args.template, args.company)


if __name__ == "__main__":
    main()
