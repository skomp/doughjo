"""The one error type of the core. Its code selects the exit status."""

EXIT_STATUS: dict[str, int] = {
    "internal": 1,
    "usage": 2,
    "invalid": 2,
    "not_found": 3,
    "conflict": 4,
    "illegal_transition": 5,
    "not_approved": 5,
    "source_error": 6,
    "corrupt": 7,
    "unsupported_version": 7,
    "untrusted_source": 8,
}


class DoughjoError(Exception):
    def __init__(self, code: str, message: str, details=None):
        if code not in EXIT_STATUS:
            raise ValueError(f"unknown error code: {code}")
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details
