"""Machine-readable parse errors. Bad input fails loudly, never guessed."""


class ParseError(ValueError):
    """A rejected input. `code` is stable for programmatic handling."""

    def __init__(self, code: str, message: str, text: str = ""):
        super().__init__(message)
        self.code = code
        self.message = message
        self.text = text

    def to_dict(self) -> dict:
        return {"error": self.code, "message": self.message, "input": self.text}
