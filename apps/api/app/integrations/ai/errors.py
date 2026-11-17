"""Safe provider errors never retain prompts, credentials or remote response bodies."""


class ProviderError(Exception):
    def __init__(self, code: str, retryable: bool = False) -> None:
        self.code = code
        self.retryable = retryable
        self.schema_mode_unsupported = False
        super().__init__(code)
