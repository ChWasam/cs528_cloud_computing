import time

from cs528_hw2.gcs_reader import create_storage_client, get_bucket, list_page_blob_names
from cs528_hw2.graph import build_graph
from cs528_hw2.stats import compute_link_degrees, summarize_counts
from cs528_hw2.pagerank import compute_pagerank, top_pages
from cs528_hw2.closeness_centrality import best_closeness_node


def main():
    start_time = time.time()

    client = create_storage_client()
    bucket = get_bucket(client)
    blob_names = list_page_blob_names(bucket)
    print("total pages:", len(blob_names))

    outgoing, incoming = build_graph(bucket, blob_names)

    out_degree, in_degree = compute_link_degrees(outgoing, incoming)
    print("outgoing link stats:", summarize_counts(out_degree))
    print("incoming link stats:", summarize_counts(in_degree))

    pagerank = compute_pagerank(outgoing, incoming)
    print("top 5 pages by pagerank:", top_pages(pagerank, k=5))

    best_page_id, best_score = best_closeness_node(outgoing)
    print("best closeness centrality page:", best_page_id, "score:", best_score)

    elapsed_seconds = time.time() - start_time
    print("total time (seconds):", elapsed_seconds)
