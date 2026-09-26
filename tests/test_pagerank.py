import math

from cs528_hw2.pagerank import compute_pagerank, top_pages

OUTGOING = [[1], [0, 3], [0], []]
INCOMING = [[1, 2], [0], [], [1]]

EXPECTED = [39 / 292, 441 / 2920, 3 / 80, 11877 / 116800]


def test_pagerank_matches_exact_fixed_point():
    pagerank = compute_pagerank(OUTGOING, INCOMING, convergence_threshold=1e-9)
    for page_id, expected_value in enumerate(EXPECTED):
        assert math.isclose(pagerank[page_id], expected_value, rel_tol=1e-6)


def test_top_pages_ranking():
    pagerank = compute_pagerank(OUTGOING, INCOMING, convergence_threshold=1e-9)
    ranked_ids = [page_id for page_id, _ in top_pages(pagerank, k=4)]
    assert ranked_ids == [1, 0, 3, 2]
