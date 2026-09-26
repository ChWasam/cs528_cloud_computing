import math

from cs528_hw2.closeness_centrality import best_closeness_node, closeness_centrality

OUTGOING = [[1, 2, 3, 4], [2], [3], [4], []]

EXPECTED = [1.0, 2 / 3, 4 / 3, 4.0, 0.0]


def test_closeness_centrality_matches_hand_derived_values():
    for page_id, expected_value in enumerate(EXPECTED):
        assert math.isclose(closeness_centrality(OUTGOING, page_id), expected_value, rel_tol=1e-9)


def test_best_closeness_node():
    best_page_id, best_score = best_closeness_node(OUTGOING)
    assert best_page_id == 3
    assert math.isclose(best_score, 4.0, rel_tol=1e-9)
