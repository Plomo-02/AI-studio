import pytest

from raglab.graphs import Edge, Graph, Node, default_graphs
from raglab.models import ChunkConfig, RetrievalConfig


def test_export_import_and_layout_preserve_semantics():
    graph = default_graphs(ChunkConfig(), RetrievalConfig())[1]
    imported = Graph.model_validate_json(graph.model_dump_json())
    assert imported.semantic_hash() == graph.semantic_hash()
    moved = graph.model_copy(update={"layout": {"query": {"x": 600, "y": 80}}})
    assert moved.semantic_hash() == graph.semantic_hash()
    reordered = graph.model_copy(
        update={"nodes": tuple(reversed(graph.nodes)), "edges": tuple(reversed(graph.edges))}
    )
    assert reordered.semantic_hash() == graph.semantic_hash()


@pytest.mark.parametrize(
    "change, message",
    [
        ("unknown_node", "Unknown node type"),
        ("bad_port", "Unknown port"),
        ("bad_type", "Incompatible port types"),
        ("missing_input", "Required input"),
        ("missing_node", "missing node"),
        ("duplicate_id", "Duplicate or empty node ID"),
    ],
)
def test_rejects_invalid_graphs(change, message):
    graph = default_graphs(ChunkConfig(), RetrievalConfig())[1]
    nodes, edges = list(graph.nodes), list(graph.edges)
    if change == "unknown_node":
        nodes[0] = Node(id="query", type="execute_python")
    elif change == "bad_port":
        edges[0] = edges[0].model_copy(update={"source_port": "unknown"})
    elif change == "bad_type":
        edges[0] = Edge(source="index", source_port="index", target="retrieve", target_port="query")
    elif change == "missing_input":
        edges.pop(0)
    elif change == "missing_node":
        edges[0] = edges[0].model_copy(update={"source": "missing"})
    else:
        nodes.append(nodes[0])
    with pytest.raises(ValueError, match=message):
        Graph(kind="query", nodes=tuple(nodes), edges=tuple(edges)).validate_graph()


def test_invalid_parameters_and_disconnected_nodes():
    graph = default_graphs(ChunkConfig(), RetrievalConfig())[1]
    nodes = list(graph.nodes)
    nodes[2] = nodes[2].model_copy(update={"parameters": {"top_k": 0}})
    with pytest.raises(ValueError):
        graph.model_copy(update={"nodes": tuple(nodes)}).validate_graph()
    nodes = (*graph.nodes, Node(id="unused", type="query"))
    with pytest.raises(ValueError, match="disconnected"):
        graph.model_copy(update={"nodes": nodes}).validate_graph()


def test_agent_port_error_identifies_failed_edge_and_allowed_inputs():
    graph = default_graphs(ChunkConfig(), RetrievalConfig())[1]
    nodes = tuple(
        node.model_copy(update={"type": "agent"}) if node.id == "generate" else node
        for node in graph.nodes
    )
    with pytest.raises(ValueError) as failure:
        graph.model_copy(update={"nodes": nodes}).validate_graph()
    message = str(failure.value)
    assert "context.context" in message and "generate.context" in message
    assert "evidence" in message and "agent" in message
