import tempfile
import unittest
from pathlib import Path

from bili_insight.mcp import TOOLS, dispatch
from bili_insight.models import Manifest, Segment
from bili_insight.service import InsightService
from bili_insight.storage import Store


class MCPTests(unittest.TestCase):
    def test_read_only_tools_and_service_consistency(self):
        self.assertEqual({x["name"] for x in TOOLS}, {"status", "search", "segment", "frame"})
        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root)); manifest = Manifest(1, "V", "https://www.bilibili.com/video/BV1xx411c7mD", 1, status="complete")
            store.create(manifest); store.write_transcript(manifest, [Segment(0, 1, "needle", "creator_subtitle")])
            service = InsightService(store)
            response = dispatch({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search","arguments":{"video_id":"V","query":"needle"}}}, service)
            self.assertEqual(response["result"]["structuredContent"], service.search("V", "needle"))

    def test_malformed_messages_do_not_crash_server(self):
        with tempfile.TemporaryDirectory() as root:
            service = InsightService(Store(Path(root)))
            self.assertEqual(dispatch([], service)["error"]["code"], -32600)
            invalid = dispatch({"jsonrpc":"2.0","id":1,"method":"tools/call","params":[]}, service)
            self.assertEqual(invalid["error"]["code"], -32602)
            notification = dispatch({"jsonrpc":"2.0","method":"unknown"}, service)
            self.assertIsNone(notification)

    def test_schemas_are_closed_and_read_only(self):
        self.assertEqual({x["name"] for x in TOOLS}, {"status", "search", "segment", "frame"})
        self.assertTrue(all(tool["inputSchema"]["additionalProperties"] is False for tool in TOOLS))

    def test_read_only_store_does_not_create_data_directory(self):
        with tempfile.TemporaryDirectory() as root:
            missing = Path(root) / "not-created"
            service = InsightService(Store(missing, create=False))
            response = dispatch({"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"status","arguments":{"video_id":"V"}}}, service)
            self.assertTrue(response["result"]["isError"])
            self.assertFalse(missing.exists())
