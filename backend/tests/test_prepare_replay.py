import prepare_replay


def row(at, temperature="25", oxygen="6", turbidity="30"):
    return {
        "created_at": at,
        "temperature(C)": temperature,
        "Dissolved Oxygen (g/ml)": oxygen,
        "turbidity (NTU)": turbidity,
    }


def prepare(*rows):
    return list(prepare_replay.per_minute(rows))


def test_readings_in_one_minute_become_their_median():
    result = prepare(
        row("2021-07-21 00:00:02 CET", oxygen="5"),
        row("2021-07-21T00:00:22+01:00", oxygen="30"),
        row("2021-07-21 00:00:42 CET", oxygen="6"),
    )
    assert len(result) == 1
    assert result[0]["original_recorded_at"] == "2021-07-21T00:00:00"
    assert result[0]["dissolved_oxygen_mg_l"] == 6


def test_bad_values_are_missing_but_a_real_zero_is_kept():
    for bad in ("-127", "", "nan", "inf", None):
        assert prepare(row("2021-07-21 00:00:02", temperature=bad))[0]["temperature_c"] is None
    assert prepare(row("2021-07-21 00:00:02", oxygen="0"))[0]["dissolved_oxygen_mg_l"] == 0


def test_error_code_does_not_affect_good_readings_in_the_same_minute():
    result = prepare(
        row("2021-07-21 00:00:02", temperature="-127"),
        row("2021-07-21 00:00:22", temperature="25"),
    )
    assert result[0]["temperature_c"] == 25


def test_minutes_without_readings_and_rows_without_a_time_are_not_invented():
    result = prepare(
        row("2021-07-21 00:00:02"), row("21/7/2021"), row("2021-07-21 00:05:02")
    )
    assert [r["original_recorded_at"][11:16] for r in result] == ["00:00", "00:05"]
