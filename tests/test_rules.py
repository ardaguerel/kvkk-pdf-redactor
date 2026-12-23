import random

import pytest

from redactor import rules as R
from synthetic import tckn


def test_fold_keeps_length():
    s = "Şükrü İğdır’ın ÇAĞLA ıİ âîû ß"
    assert len(R.fold(s)) == len(s)
    assert R.fold("Şükrü İğdır") == R.fold("ŞÜKRÜ İĞDIR") == "SUKRU IGDIR"


def test_id_number():
    rnd = random.Random(1)
    for _ in range(200):
        d = tckn(rnd)
        assert R.tckn_ok(d)
        assert not R.tckn_ok(d[:10] + str((int(d[10]) + 1) % 10))
    assert not R.tckn_ok("01234567890")


def test_iban():
    assert R.iban_ok("TR33 0006 1005 1978 6457 8413 26")
    assert not R.iban_ok("TR33 0006 1005 1978 6457 8413 27")


@pytest.mark.parametrize("s", ["0532 123 45 67", "05321234567", "+90 532 123 45 67", "0 (532) 123 45 67",
                               "532 123 45 67", "0212 123 45 67", "+49 351 1234567"])
def test_phone(s):
    assert R.phone_ok(s)


@pytest.mark.parametrize("s", ["5.321.234.567", "03.11.2026", "210.000", "1234567", "12345678901"])
def test_not_a_phone(s):
    assert not R.phone_ok(s)


@pytest.mark.parametrize("s", ["ABC-123-001", "1084-001", "AB1234-C-0305", "101-003"])
def test_study_codes(s):
    assert R.looks_like_study_code(s)


@pytest.mark.parametrize("s", ["20261234", "2026/1234", "H1234567", "12.345.678"])
def test_hospital_numbers(s):
    assert not R.looks_like_study_code(s)
