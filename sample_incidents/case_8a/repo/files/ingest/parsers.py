from datetime import datetime


def parse_order_date(value, fmt):
    # strict: raises ValueError when the value does not match the configured format
    return datetime.strptime(value.strip(), fmt).date()
