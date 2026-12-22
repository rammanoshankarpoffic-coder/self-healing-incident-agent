import pandas as pd
from revenue_aggregator.transform import prepare_lines


def make_lines(pairs):
    return pd.DataFrame([{"order_id": o, "line_no": n, "status": "OK", "line_amount_usd": 10.0} for o, n in pairs])


def test_dedupe_removes_repeated_orders():
    lines = make_lines([(1, 1), (1, 1), (2, 1)])  # single-line orders only
    assert len(prepare_lines(lines)) == 2
