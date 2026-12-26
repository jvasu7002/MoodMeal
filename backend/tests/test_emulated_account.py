"""Only runs against the local demo emulator, with Firebase Auth replaced."""
import os
import unittest
from unittest.mock import patch
from fastapi import HTTPException
from google.auth.credentials import AnonymousCredentials
from google.cloud.firestore import Client
from app.account import save_report, Report, purge


@unittest.skipUnless(os.environ.get("FIRESTORE_EMULATOR_HOST") == "127.0.0.1:8189",
                     "Requires local demo Firestore emulator")
class AccountIntegration(unittest.TestCase):
    @patch("app.account.auth.delete_user")
    def test_report_then_cleanup(self, remove):
        db = Client(project="demo-moodmeal", credentials=AnonymousCredentials())
        self.addCleanup(db.close)
        user = db.collection("users").document()
        user.set({"name": "fixture"})
        favorite = user.collection("favorites").document("sample")
        favorite.set({"name":"sample"})
        report = Report(reason="Other", response="sample")
        save_report(db.transaction(), db, user.id, report)
        reports = list(user.collection("aiReports").stream())
        self.assertEqual(len(reports), 1)
        self.assertEqual(reports[0].get("status"), "pending")
        with self.assertRaises(HTTPException) as err:
            save_report(db.transaction(), db, user.id, report)
        self.assertEqual(err.exception.status_code, 429)
        purge(user.id, db, None)
        remove.assert_called_once_with(user.id, app=None)
        for doc in (user, favorite, reports[0].reference, user.collection("controls").document("report")):
            self.assertFalse(doc.get().exists)
        self.assertTrue(db.collection("deletionLocks").document(user.id).get().get("expiresAt"))
        with self.assertRaises(HTTPException) as locked:
            save_report(db.transaction(), db, user.id, report)
        self.assertEqual(locked.exception.status_code, 409)
