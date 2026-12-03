"""Helpers for spreadsheet-safe CSV exports."""


class CSVRow:
    def write(self, value):
        return value


def safe_csv_cell(value):
    text = '' if value is None else str(value)
    if text.lstrip().startswith(('=', '+', '-', '@')) or text.startswith(('\t', '\r')):
        return "'" + text
    return text
