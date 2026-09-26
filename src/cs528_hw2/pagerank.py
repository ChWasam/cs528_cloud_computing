BASE_WEIGHT = 0.15
DAMPING_FACTOR = 0.85
CONVERGENCE_THRESHOLD = 0.005


def compute_pagerank(outgoing, incoming, convergence_threshold=CONVERGENCE_THRESHOLD):
    n = len(outgoing)
    out_degree = [len(targets) for targets in outgoing]

    pagerank = [1.0 / n] * n
    previous_sum = sum(pagerank)

    while True:
        new_pagerank = [0.0] * n
        for page_id in range(n):
            incoming_sum = sum(
                pagerank[source_id] / out_degree[source_id] for source_id in incoming[page_id]
            )
            new_pagerank[page_id] = BASE_WEIGHT / n + DAMPING_FACTOR * incoming_sum

        current_sum = sum(new_pagerank)
        pagerank = new_pagerank

        change_ratio = abs(current_sum - previous_sum) / previous_sum
        if change_ratio <= convergence_threshold:
            break
        previous_sum = current_sum

    return pagerank


def top_pages(pagerank, k=5):
    ranked_ids = sorted(range(len(pagerank)), key=lambda page_id: pagerank[page_id], reverse=True)
    return [(page_id, pagerank[page_id]) for page_id in ranked_ids[:k]]
