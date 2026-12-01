from unittest.mock import patch

import pandas as pd
import pytest

from fyron import Auth
from fyron.dataframe import date_difference, match_records_by_date, select_by_date_difference


def test_service_environment_delegates(monkeypatch):
    for key, value in {"CLIENT_ID": "test", "CLIENT_SECRET": "example", "ISSUER": "https://example.org",
                       "TOKEN_URL": "https://example.org/token"}.items():
        monkeypatch.setenv("DOCUMENT_" + key, value)
    with patch.object(Auth, "client_credentials") as create:
        Auth.client_credentials_from_env("DOCUMENT")
        assert create.call_args.kwargs["token_endpoint"] == "https://example.org/token"
        assert create.call_args.kwargs["auth_url"] is None
        monkeypatch.delenv("DOCUMENT_TOKEN_URL")
        Auth.client_credentials_from_env("DOCUMENT")
        assert create.call_args.kwargs["auth_url"] == "https://example.org"
        monkeypatch.delenv("DOCUMENT_CLIENT_SECRET")
        with pytest.raises(ValueError, match="DOCUMENT_CLIENT_SECRET"):
            Auth.client_credentials_from_env("DOCUMENT")


def test_temporal_match_ties_groups_and_exact_identifiers():
    left = pd.DataFrame({"key": ["a", "b", None], "op": ["2024-01-03"]*3}, index=[2, 2, 1])
    right = pd.DataFrame({"key": ["a"]*3, "ct": ["2024-01-04", "2024-01-02", "2024-01-10"],
                          "uid": [2**60+1, 2**60+2, 2**60+3]})
    opts = dict(by="key", reference_col="op", date_col="ct")
    result = match_records_by_date(left, right, **opts)
    assert result.index.equals(left.index)
    assert result.matched_uid.iloc[0] == 2**60+1 and result.matched_uid.iloc[1:].isna().all()
    assert match_records_by_date(left, right, direction="before", **opts).matched_date_difference.iloc[0] == -1
    assert match_records_by_date(left, right, select="farthest", **opts).matched_date_difference.iloc[0] == 7
    flat = right.assign(op="2024-01-03")
    assert select_by_date_difference(flat, **opts).uid.tolist() == [2**60+1]


def test_timezone_and_elapsed_units():
    start, end = "2024-03-30 12:00", "2024-03-31T10:00:00Z"
    with pytest.raises(ValueError, match="timezone"):
        date_difference(start, end)
    assert date_difference(start, end, naive_tz="Europe/Berlin", unit="months")[0] == pytest.approx(23/24/30.4375)


def test_window_reasons_tie_policy_and_long_format():
    from fyron.dataframe import rank_records_by_date

    anchors = pd.DataFrame({"p": ["a", "b", "c", "d", None, "a"],
                            "op": ["2024-01-10"] * 5 + [None]}, index=[1]*6)
    scans = pd.DataFrame({"p": ["a"]*5 + ["b", "c"],
                          "ct": ["2024-01-09", "2024-01-11", "2024-01-09", "2024-01-08",
                                 "2024-01-10", "2024-01-01", None],
                          "id": list("ABCDEFG"), "slices": [1, 3, 3, 9, 3, 1, 1]})
    opts = dict(by="p", reference_col="op", date_col="ct", max_gap=2, allow_exact_matches=False,
                tie_break_by={"slices": False, "id": True}, return_report=True)
    result = match_records_by_date(anchors, scans, **opts)
    rows = result["report"]["rows"]
    assert rows.status.tolist() == ["matched", "outside_window", "missing_candidate_dates",
                                   "no_records", "missing_key", "missing_date"]
    assert rows.eligible_count.tolist() == [4, 0, 0, 0, 0, 0]
    assert rows.winning_ties.tolist() == [3, 0, 0, 0, 0, 0]
    assert result["data"].matched_id.iloc[0] == "B"
    for n, expected in [(2, ["B", "C"]), (None, ["B", "C", "A", "D"])]:
        ranked = rank_records_by_date(anchors, scans, n=n, **opts)
        assert ranked["data"].matched_id.tolist() == expected
        assert ranked["data"].matched_rank.tolist() == list(range(1, len(expected)+1))
        pd.testing.assert_frame_equal(ranked["report"]["rows"], rows)
    flat = scans.assign(op="2024-01-10")
    chosen = select_by_date_difference(flat, **opts)
    assert chosen["data"].id.tolist() == ["B"]
    assert chosen["report"]["rows"].eligible_count.tolist() == [4, 0, 0]


def test_strict_pre_and_utc_window_across_dst():
    anchors = pd.DataFrame({"p": [1], "op": ["2024-03-31T10:00Z"]})
    scans = pd.DataFrame({"p": [1, 1], "ct": ["2024-03-31 12:00", "2024-03-30 12:00"]})
    result = match_records_by_date(anchors, scans, by="p", reference_col="op", date_col="ct",
                                   direction="before", max_gap=1, allow_exact_matches=False,
                                   naive_tz="Europe/Berlin")
    assert result.matched_date_difference.iloc[0] == pytest.approx(-23/24)
