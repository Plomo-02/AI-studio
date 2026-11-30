import pytest

from raglab.preparation import FASTAPI_COMMIT, resolve_includes


def test_includes_are_pinned_and_provenance_is_recorded():
    urls = []

    def fetch(url):
        urls.append(url)
        return b"def example():\n    return 1\n"

    result, inclusions = resolve_includes(
        "# Demo\n{* ../../docs_src/demo.py hl[1] *}\n",
        "docs/en/docs/tutorial/demo.md",
        fetch,
    )
    assert "```python" in result
    assert "def example()" in result
    assert FASTAPI_COMMIT in urls[0]
    assert urls[0].endswith("/docs_src/demo.py")
    assert inclusions[0]["sha256"]
    assert "{*" not in result


def test_unresolved_directives_are_rejected():
    with pytest.raises(ValueError, match="non risolta"):
        resolve_includes("{{unknown}}", "docs/en/docs/tutorial/demo.md")
