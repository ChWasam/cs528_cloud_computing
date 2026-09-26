# Directed graph of pages, built from the bucket's HTML files.
#
# Adjacency-list representation chosen over an adjacency matrix: with ~12K nodes
# and an edge count far smaller than n^2 (avg out-degree ~160 vs n=12000), the
# list's O(n+e) memory beats the matrix's O(n^2) by roughly two orders of magnitude.
#
# outgoing/incoming are plain lists, indexed directly by page_id: page ids are dense
# integers 0..n-1, matching the generated file names 0.html..(n-1).html, so
# outgoing[page_id] is a direct array index -- no dict hashing overhead.
# out-degree of a page = len(outgoing[page_id]); in-degree = len(incoming[page_id]).
#
# Assumes blob_names covers every page in the dataset (n = len(blob_names)).

from cs528_hw2.gcs_reader import read_page_text
from cs528_hw2.link_parser import extract_outgoing_page_ids, page_id_from_blob_name


def build_graph(bucket, blob_names):
    n = len(blob_names)
    outgoing = [[] for _ in range(n)]
    incoming = [[] for _ in range(n)]

    for blob_name in blob_names:
        page_id = page_id_from_blob_name(blob_name)
        text = read_page_text(bucket, blob_name)
        outgoing[page_id] = extract_outgoing_page_ids(text)

    for page_id, targets in enumerate(outgoing):
        for target_id in targets:
            incoming[target_id].append(page_id)

    return outgoing, incoming
