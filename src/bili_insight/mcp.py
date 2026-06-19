from __future__ import annotations

import json
import sys

from .config import Settings
from .errors import BiliError
from .service import InsightService
from .storage import Store


TOOLS = [
    {"name": "status", "description": "Read an ingestion manifest", "inputSchema": {"type": "object", "additionalProperties": False, "properties": {"video_id": {"type": "string", "minLength": 1}}, "required": ["video_id"]}},
    {"name": "search", "description": "Search an indexed transcript", "inputSchema": {"type": "object", "additionalProperties": False, "properties": {"video_id": {"type": "string", "minLength": 1}, "query": {"type": "string", "minLength": 1, "maxLength": 500}}, "required": ["video_id", "query"]}},
    {"name": "segment", "description": "Read transcript segments in a time range", "inputSchema": {"type": "object", "additionalProperties": False, "properties": {"video_id": {"type": "string", "minLength": 1}, "from": {"type": "number", "minimum": 0}, "to": {"type": "number", "exclusiveMinimum": 0}}, "required": ["video_id", "from", "to"]}},
    {"name": "frame", "description": "Find the nearest extracted frame", "inputSchema": {"type": "object", "additionalProperties": False, "properties": {"video_id": {"type": "string", "minLength": 1}, "at": {"type": "number", "minimum": 0}}, "required": ["video_id", "at"]}},
]

_ARGUMENTS = {
    "status": {"video_id"},
    "search": {"video_id", "query"},
    "segment": {"video_id", "from", "to"},
    "frame": {"video_id", "at"},
}


def _validate_arguments(name: str, args: dict) -> None:
    expected = _ARGUMENTS.get(name)
    if expected is None:
        raise BiliError("unknown_tool", f"Unknown read-only tool: {name}")
    if set(args) != expected:
        raise BiliError("invalid_arguments", "Tool arguments do not match the declared schema", {"expected": sorted(expected)})
    if not isinstance(args.get("video_id"), str):
        raise BiliError("invalid_arguments", "video_id must be a string")
    if name == "search" and not isinstance(args.get("query"), str):
        raise BiliError("invalid_arguments", "query must be a string")
    numeric = ({"from", "to"} if name == "segment" else {"at"} if name == "frame" else set())
    if any(not isinstance(args.get(key), (int, float)) or isinstance(args.get(key), bool) for key in numeric):
        raise BiliError("invalid_arguments", "Timestamps must be numbers")


def dispatch(message: dict, service: InsightService) -> dict | None:
    if not isinstance(message, dict):
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request"}}
    if message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return {"jsonrpc": "2.0", "id": message.get("id"), "error": {"code": -32600, "message": "Invalid Request"}}
    method, ident = message.get("method"), message.get("id")
    notification = "id" not in message
    if method == "notifications/initialized":
        return None
    if method == "initialize": result = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "bili-insight", "version": "0.1.0"}}
    elif method == "tools/list": result = {"tools": TOOLS}
    elif method == "tools/call":
        params = message.get("params", {})
        if not isinstance(params, dict) or not isinstance(params.get("arguments", {}), dict):
            return None if notification else {"jsonrpc": "2.0", "id": ident, "error": {"code": -32602, "message": "Invalid params"}}
        args = params.get("arguments", {})
        name = params.get("name")
        try:
            _validate_arguments(name, args)
            if name == "status": value = service.status(args["video_id"])
            elif name == "search": value = service.search(args["video_id"], args["query"])
            elif name == "segment": value = service.segment(args["video_id"], args["from"], args["to"])
            elif name == "frame": value = service.frame(args["video_id"], args["at"])
            result = {"content": [{"type": "text", "text": json.dumps(value, ensure_ascii=False)}], "structuredContent": value}
        except (BiliError, KeyError, TypeError, ValueError) as exc:
            value = exc.as_dict() if isinstance(exc, BiliError) else BiliError("invalid_arguments", f"Invalid argument: {exc}").as_dict()
            result = {"content": [{"type": "text", "text": json.dumps(value)}], "isError": True}
        except Exception as exc:
            value = BiliError("internal_error", "Unexpected tool failure", {"type": type(exc).__name__}).as_dict()
            result = {"content": [{"type": "text", "text": json.dumps(value)}], "isError": True}
    else:
        return None if notification else {"jsonrpc": "2.0", "id": ident, "error": {"code": -32601, "message": "Method not found"}}
    return None if notification else {"jsonrpc": "2.0", "id": ident, "result": result}


def main() -> None:
    service = InsightService(Store(Settings.from_env().data_dir, create=False))
    for line in sys.stdin:
        try:
            response = dispatch(json.loads(line), service)
            if response is not None: print(json.dumps(response, ensure_ascii=False), flush=True)
        except (json.JSONDecodeError, UnicodeError):
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}), flush=True)
        except Exception as exc:
            print(json.dumps({"jsonrpc": "2.0", "id": None, "error": {"code": -32603, "message": "Internal error", "data": {"type": type(exc).__name__}}}), flush=True)


if __name__ == "__main__": main()
