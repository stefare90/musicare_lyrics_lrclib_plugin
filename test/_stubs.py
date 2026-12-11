"""A client double: routes calls through a handler and records them."""

from typing import Any, Callable, Dict, List, Optional, Tuple


class StubClient:
    def __init__(self, handler: Callable[[str, Dict[str, Any]], Any]) -> None:
        self.handler = handler
        self.calls: List[Tuple[str, Dict[str, Any]]] = []

    def get_json(
        self,
        url: str,
        params: Optional[Dict[str, Any]] = None,
        **_: Any,
    ) -> Any:
        self.calls.append((url, dict(params or {})))
        return self.handler(url, dict(params or {}))


def google_client(
    responder: Callable[[str], str], detected: str = "en"
) -> StubClient:
    """Stand in for the unofficial endpoint, answering with its real envelope shape."""

    def handler(url: str, params: Dict[str, Any]) -> Any:
        translated = responder(params.get("q", ""))
        return [[translated, detected]]

    return StubClient(handler)
