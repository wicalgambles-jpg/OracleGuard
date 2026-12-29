"""Small, hand-written cases that exercise distinct maintenance decisions."""


def cases():
    return [
        {
            "name": "Parallel builds",
            "contract": {
                "kind": "topological",
                "nodes": ["build", "lint", "ship"],
                "edges": [["build", "ship"], ["lint", "ship"]],
            },
            "assertion": 'result == ["build", "lint", "ship"]',
        },
        {
            "name": "Two independent blocks",
            "contract": {"kind": "partition", "items": [8, 2, 7, 1], "pivot": 5},
            "assertion": "result in [[1, 2, 7, 8], [2, 1, 8, 7]]",
        },
        {
            "name": "Duplicated SKU",
            "contract": {"kind": "permutation", "items": ["A", "A", "B"]},
            "assertion": 'set(result) == {"A", "B"}',
            "invalid": [["A", "B", "B"]],
        },
        {
            "name": "Both shortest routes",
            "contract": {
                "kind": "shortest_path",
                "nodes": [0, 1, 2, 3],
                "edges": [[0, 1], [0, 2], [1, 3], [2, 3]],
                "start": 0,
                "end": 3,
            },
            "assertion": "result in [[0, 1, 3], [0, 2, 3]]",
            "invalid": [[0, 3], [0, 1, 2, 3]],
        },
    ]
