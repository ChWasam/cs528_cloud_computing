from collections import deque


def _bfs_distances(outgoing, source):
    n = len(outgoing)
    distances = [-1] * n
    distances[source] = 0
    queue = deque([source])
    while queue:
        current = queue.popleft()
        for neighbor in outgoing[current]:
            if distances[neighbor] == -1:
                distances[neighbor] = distances[current] + 1
                queue.append(neighbor)
    return distances


def closeness_centrality(outgoing, page_id):
    n = len(outgoing)
    distances = _bfs_distances(outgoing, page_id)
    total_distance = sum(d for d in distances if d > 0)

    if total_distance == 0 or n <= 1:
        return 0.0

    return (n - 1) / total_distance


def best_closeness_node(outgoing):
    best_page_id = None
    best_score = -1.0
    for page_id in range(len(outgoing)):
        score = closeness_centrality(outgoing, page_id)
        if score > best_score:
            best_score = score
            best_page_id = page_id
    return best_page_id, best_score
