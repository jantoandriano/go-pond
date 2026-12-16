import pytest

from app.checks import Rejected, allowed_steps, check
from app.claude import Explanation, example
from app.models import Alert

FACTS = {
    "alert": {"problem": "Oxygen is too low", "details": "2.38 mg/L. Limit: 2.50 mg/L."},
    "local_time": "04:30",
    "measurements": {
        "Oxygen": {"last_hour_10_minute_medians_oldest_first": [4.12, 3.6, 2.96, 2.38]},
        "pH": "not measured in this pond",
    },
    "allowed_steps": ["check_fish", "check_sensor", "run_aerator"],
}


def explanation(summary="Oxygen is low.", reason="It adds oxygen.", **changes):
    values = {
        "summary": summary,
        "causes": [
            {
                "category": "normal_night_drop",
                "name": "Normal night drop",
                "confidence": "medium",
                "evidence": [{"measurement": "Oxygen", "observation": "It fell all hour."}],
            }
        ],
        "steps": [{"action": "run_aerator", "reason": reason}],
        "questions": ["Are the fish gasping?"],
        **changes,
    }
    return Explanation(**values)


@pytest.mark.parametrize(
    "text",
    [
        "Oxygen fell from 4.12 to 2.38 mg/L.",
        "Oxygen is about 3 mg/L, below the 2.5 limit.",
        "It is 4:30, just before sunrise.",
        "It fell over the last hour, to 2,38 mg/L.",
    ],
)
def test_numbers_from_the_facts_are_accepted(text):
    check(explanation(summary=text), FACTS)


@pytest.mark.parametrize(
    "text",
    [
        "Keep oxygen above 5 mg/L.",
        "Oxygen fell by 1.74 mg/L.",
        "Add 2 kg of feed less.",
        "Reduce feed by half, or 50%.",
        "Add salt to calm the fish.",
        "Apply agricultural lime.",
        "Change some of the water.",
        "Replace half of the pond water now.",
        "A water exchange helps.",
        "Use a small dose.",
        "Treat them with antibiotics.",
        "",
        "x" * 401,
    ],
)
def test_invented_numbers_and_treatments_are_rejected_everywhere(text):
    with pytest.raises(Rejected):
        check(explanation(summary=text), FACTS)
    with pytest.raises(Rejected):
        check(explanation(reason=text), FACTS)
    with pytest.raises(Rejected):
        check(explanation(questions=[text]), FACTS)


@pytest.mark.parametrize("text", ["The limit is close.", "Algae can change water colour quickly."])
def test_harmless_words_are_not_rejected(text):
    check(explanation(summary=text), FACTS)


def test_step_that_does_not_fit_the_alert_is_rejected():
    steps = [{"action": "pause_feeding", "reason": "Less waste."}]
    with pytest.raises(Rejected, match="pause_feeding"):
        check(explanation(steps=steps), FACTS)


def test_evidence_from_a_missing_sensor_is_rejected():
    result = explanation()
    result.causes[0].evidence[0].measurement = "pH"
    with pytest.raises(Rejected, match="pH"):
        check(result, FACTS)


def test_empty_and_too_many_are_rejected():
    for changes in ({"causes": []}, {"steps": []}, {"questions": ["a?", "b?", "c?"]}):
        with pytest.raises(Rejected):
            check(explanation(**changes), FACTS)


def test_the_example_text_passes():
    check(example(FACTS).explanation, FACTS)


def test_aerator_is_only_for_low_oxygen():
    def steps(metric, kind):
        return allowed_steps(Alert(metric=metric, kind=kind))

    assert "run_aerator" in steps("dissolved_oxygen_mg_l", "low")
    assert "run_aerator" not in steps("ammonia_mg_l", "high")
    assert "run_aerator" not in steps("dissolved_oxygen_mg_l", "missing")
    assert "pause_feeding" not in steps("all", "silent")
