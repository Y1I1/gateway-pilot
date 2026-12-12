import re
from collections.abc import Iterable


def _compile(pattern: str) -> re.Pattern[str]:
    # Not fnmatch: there "[bot]" is a character class, so "*[bot]" would match "robot".
    parts: list[str] = []
    for char in pattern.casefold():
        match char:
            case "*":
                parts.append(".*")
            case "?":
                parts.append(".")
            case _:
                parts.append(re.escape(char))
    return re.compile("".join(parts), re.DOTALL)


def login_matches(login: str, patterns: Iterable[str]) -> bool:
    """Case-insensitive whole-login match; only '*' and '?' are wildcards."""
    folded = login.casefold()
    return any(_compile(pattern).fullmatch(folded) for pattern in patterns)
