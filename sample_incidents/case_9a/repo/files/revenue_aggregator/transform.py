import pandas as pd


def prepare_lines(lines):
    lines = lines[lines["status"] != "CANCELLED"]
    lines = lines.drop_duplicates(subset=["order_id"])
    return lines


def aggregate(lines):
    return lines.groupby("order_date")["line_amount_usd"].sum()
