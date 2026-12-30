import numpy as np

from app.experiments.critical_path_racing import graph_trigger, race, tune_threshold


def test_trigger_uses_sibling_completion_as_event_not_future_knowledge():
    b = np.array([0.5, 3.0, 10.0])
    trigger = graph_trigger(b, fixed_trigger=2.0, sibling_lower_quantile=7.0, duplicate_median=1.0)
    np.testing.assert_array_equal(trigger, [2.0, 3.0, 6.0])


def test_hedge_cannot_make_an_individual_read_faster_than_either_copy():
    a = np.array([1.0, 8.0, 8.0])
    a2 = np.array([1.0, 1.0, 12.0])
    b = np.array([10.0, 1.0, 1.0])
    result = race(a, a2, b, np.array([2.0, 2.0, 2.0]))
    assert result["duplicate_reads"] == 2
    assert result["query_p50_ms"] == 8.0


def test_graph_policy_keeps_fixed_timer_for_fast_sibling():
    b = np.array([0.5, 1.0, 1.5])
    np.testing.assert_array_equal(graph_trigger(b, 2.0, 1.0, 1.0), [2.0, 2.0, 2.0])


def test_tuned_fixed_threshold_is_never_earlier_than_p95():
    a = np.array([1.0, 2.0, 3.0, 10.0])
    secondary = np.ones(4)
    sibling = np.ones(4) * 12
    assert tune_threshold([(a, secondary, sibling)], 3.0) >= 3
