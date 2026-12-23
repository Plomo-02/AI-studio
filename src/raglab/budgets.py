"""A request budget shared by all calls of an experiment, including nested agent loops."""

from contextvars import ContextVar

from raglab.generation import ConfigurationError
from raglab.i18n import tr

current_budget = ContextVar("raglab_request_budget", default=None)


class RequestBudget:
    def __init__(self, calls, tokens):
        self.max_calls, self.max_tokens = calls, tokens
        self.calls, self.tokens = 0, 0

    def reserve(self, estimate):
        if self.calls + 1 > self.max_calls or self.tokens + estimate > self.max_tokens:
            raise ConfigurationError(
                tr("Budget complessivo dell’esperimento raggiunto", "Experiment budget reached")
            )
        self.calls += 1
        self.tokens += estimate

    def summary(self):
        return {
            "requests_reserved": self.calls,
            "estimated_tokens_reserved": self.tokens,
            "max_api_calls": self.max_calls,
            "max_estimated_tokens": self.max_tokens,
        }
