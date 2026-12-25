"""Exercise the admin API's error handling with a harmless generated PDF.

The storage exceptions below stand in for hypothetical scanner decisions.
They do not establish that the application invokes an antivirus engine.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from fastapi.testclient import TestClient

from campusyamu.admin_api import audit, books
from campusyamu.admin_api.app import create_app
from campusyamu.admin_api.auth import AdminAuth
from campusyamu.api.auth import SupabaseAuth


class UploadDecisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "incoming"
        self.enterContext(patch.object(books, "incoming_dir", return_value=self.folder))
        self.record = self.enterContext(patch.object(audit, "record"))
        auth = AdminAuth(supabase=SupabaseAuth(url=""), token="fixture-" * 5)
        self.client = self.enterContext(TestClient(create_app(auth=auth)))
        self.headers = {"Content-Type": "application/pdf", "Authorization": f"Bearer {auth.token}"}
        with pymupdf.open() as pdf:
            pdf.new_page().insert_text((50, 50), "Local handbook test")
            self.pdf = pdf.tobytes()

    def upload(self):
        return self.client.post("/admin/v1/books", params={"name": "handbook.pdf"},
                                headers=self.headers, content=self.pdf)

    def test_exact_limit_is_accepted_and_over_limit_leaves_no_file(self):
        with patch.object(books, "max_bytes", return_value=len(self.pdf) - 1):
            self.assertEqual(self.upload().status_code, 413)
        self.assertFalse(self.folder.exists())
        self.record.assert_not_called()
        with patch.object(books, "max_bytes", return_value=len(self.pdf)):
            self.assertEqual(self.upload().status_code, 201)
        self.assertEqual((self.folder / "handbook.pdf").read_bytes(), self.pdf)
        self.record.assert_called_once()

    def test_simulated_scanner_rejection_and_unavailability(self):
        for code, message in [(400, "File rejected"), (503, "Scanner unavailable")]:
            with self.subTest(status=code), patch.object(
                books, "save", side_effect=books.BadBook(message, status=code)
            ) as save:
                response = self.upload()
                save.assert_called_once()
                self.assertEqual(response.status_code, code)
                self.assertEqual(response.json(), {"errors": [message]})
                self.record.assert_not_called()
                self.assertFalse(self.folder.exists())
