import argparse
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from refactor.services.data_validation_api import validate_workbooks as perform_checks


def main():
    parser = argparse.ArgumentParser(description="Run dqchecks on a template and company workbook.")
    parser.add_argument("template", type=Path, help="Path to the template XLSX file.")
    parser.add_argument("company", type=Path, help="Path to the company XLSX file.")
    args = parser.parse_args()

    perform_checks(args.template, args.company)


if __name__ == "__main__":
    main()
