from hcg.analysis.community import CommunityDetection


def test_detects_two_call_communities_and_an_isolate():
    functions = [
        {"id": 1, "name": "a", "qname": "one.a"},
        {"id": 2, "name": "b", "qname": "one.b"},
        {"id": 3, "name": "c", "qname": "one.c"},
        {"id": 4, "name": "d", "qname": "two.d"},
        {"id": 5, "name": "e", "qname": "two.e"},
        {"id": 6, "name": "lonely", "qname": "three.lonely"},
    ]
    calls = [
        {"src": 1, "tgt": 2}, {"src": 2, "tgt": 3}, {"src": 1, "tgt": 3},
        {"src": 4, "tgt": 5},
    ]
    assignments, metrics = CommunityDetection.detect(functions, calls, exclude_hubs_percentile=None)
    by_id = {row["vid"]: row["community_id"] for row in assignments}

    assert by_id[1] == by_id[2] == by_id[3]
    assert by_id[4] == by_id[5]
    assert by_id[6] not in {by_id[1], by_id[4]}
    assert metrics["community_count"] == 3
    assert metrics["largest_community_fraction"] == 0.5


def test_detection_is_deterministic_with_hub_reattachment():
    functions = [{"id": index, "name": f"f{index}", "qname": f"m.f{index}"} for index in range(1, 9)]
    calls = [
        {"src": 1, "tgt": 2}, {"src": 1, "tgt": 3}, {"src": 2, "tgt": 3},
        {"src": 4, "tgt": 5}, {"src": 4, "tgt": 6}, {"src": 5, "tgt": 6},
    ] + [{"src": 8, "tgt": node} for node in range(1, 7)]
    first = CommunityDetection.detect(functions, calls)
    second = CommunityDetection.detect(list(reversed(functions)), list(reversed(calls)))
    assert first == second
    assert first[1]["hub_count"] == 1
