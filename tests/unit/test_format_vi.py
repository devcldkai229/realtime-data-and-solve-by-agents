from common.format_vi import fmt_number, fmt_ppm_per_min, fmt_vnd


def test_fmt_ppm_rate_one_decimal_vi():
    assert fmt_ppm_per_min(-6.092852521968652) == "-6,1 ppm/phút"
    assert fmt_ppm_per_min({"value": 5.04}) == "5,0 ppm/phút"


def test_fmt_vnd_thousands():
    assert fmt_vnd(7500000.0) == "7.500.000 ₫"
    assert fmt_vnd(1500000) == "1.500.000 ₫"


def test_fmt_number_groups():
    assert fmt_number(42.0, 1) == "42,0"
    assert fmt_number(1234, 0) == "1.234"
