"""Regression tests for cancelled dashboard HTTP requests."""

import json
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

from tools import dashboard


class DashboardHttpTests(TestCase):
    def setUp(self):
        handler_type = dashboard._make_handler(Path("unused.db"), Mock())
        self.handler = handler_type.__new__(handler_type)
        self.handler.path = "/api/state"
        self.handler.close_connection = False
        self.handler.send_response = Mock()
        self.handler.send_header = Mock()
        self.handler.end_headers = Mock()
        self.handler.wfile = Mock()

    def test_cancelled_state_response_does_not_send_second_response(self):
        for error in (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
            for phase in ("headers", "body"):
                with self.subTest(error=error, phase=phase):
                    self.setUp()
                    operation = (self.handler.end_headers if phase == "headers"
                                 else self.handler.wfile.write)
                    operation.side_effect = error("client disconnected")
                    with patch.object(dashboard, "state_payload", return_value={"ok": True}):
                        self.handler.do_GET()
                    self.handler.send_response.assert_called_once_with(200)
                    self.assertTrue(self.handler.close_connection)

    def test_genuine_state_error_returns_json_500(self):
        with patch.object(dashboard, "state_payload", side_effect=PermissionError("denied")):
            self.handler.do_GET()
        self.handler.send_response.assert_called_once_with(500)
        self.assertEqual(json.loads(self.handler.wfile.write.call_args.args[0]), {"error": "denied"})

    def test_cancelled_error_response_does_not_escape(self):
        self.handler.wfile.write.side_effect = ConnectionAbortedError("client disconnected")
        with patch.object(dashboard, "state_payload", side_effect=ValueError("bad state")):
            self.handler.do_GET()
        self.handler.send_response.assert_called_once_with(500)
        self.assertTrue(self.handler.close_connection)

    def test_cancelled_html_response_does_not_escape(self):
        self.handler.path = "/"
        self.handler.end_headers.side_effect = BrokenPipeError()
        self.handler.do_GET()
        self.handler.send_response.assert_called_once_with(200)
        self.assertTrue(self.handler.close_connection)

    def test_cancelled_post_read_does_not_send_response(self):
        self.handler.path = "/api/capture/reset"
        with patch.object(dashboard, "_read_json", side_effect=ConnectionResetError()), \
             patch.object(dashboard, "capture_reset") as reset:
            self.handler.do_POST()
        reset.assert_not_called()
        self.handler.send_response.assert_not_called()
        self.assertTrue(self.handler.close_connection)

    def test_cancelled_post_response_does_not_repeat_action(self):
        self.handler.path = "/api/capture/reset"
        self.handler.wfile.write.side_effect = ConnectionAbortedError()
        with patch.object(dashboard, "_read_json", return_value={}), \
             patch.object(dashboard, "capture_reset", return_value={"ok": True}) as reset:
            self.handler.do_POST()
        reset.assert_called_once_with()
        self.handler.send_response.assert_called_once_with(200)
        self.assertTrue(self.handler.close_connection)

    def test_request_boundary_only_suppresses_disconnects(self):
        with patch.object(BaseHTTPRequestHandler, "handle", side_effect=ConnectionResetError()):
            self.handler.handle()
        self.assertTrue(self.handler.close_connection)
        with patch.object(BaseHTTPRequestHandler, "handle", side_effect=PermissionError()):
            with self.assertRaises(PermissionError):
                self.handler.handle()
