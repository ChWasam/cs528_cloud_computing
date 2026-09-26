# Compute incoming/outgoing link statistics across all pages.

import statistics


def compute_link_degrees(outgoing, incoming):
    out_degree = [len(targets) for targets in outgoing]
    in_degree = [len(sources) for sources in incoming]
    return out_degree, in_degree


def summarize_counts(values):
    return {
        "average": statistics.mean(values),
        "median": statistics.median(values),
        "max": max(values),
        "min": min(values),
        "quintiles": statistics.quantiles(values, n=5),
    }
