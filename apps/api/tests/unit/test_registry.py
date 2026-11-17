import pytest

from app.jobs.registry import HandlerRegistry


def test_duplicate_kind_is_rejected_and_handler_is_dispatchable():
    registry = HandlerRegistry()
    seen = []

    def handler(lease, context):
        seen.append((lease, context))

    registry.register("test.echo", handler)
    with pytest.raises(ValueError, match="duplicate job kind"):
        registry.register("test.echo", handler)
    registry.resolve("test.echo")("lease", "context")
    assert seen == [("lease", "context")]
    assert registry.kinds() == ("test.echo",)


def test_registry_is_empty_until_actual_handlers_are_registered():
    registry = HandlerRegistry()
    assert registry.kinds() == ()
    with pytest.raises(KeyError):
        registry.resolve("not.implemented")
    registry.register("z.last", lambda *_: None)
    registry.register("a.first", lambda *_: None)
    assert registry.kinds() == ("a.first", "z.last")
