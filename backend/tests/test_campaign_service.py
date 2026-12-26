import os
import unittest
from unittest.mock import patch

from app.campaign_service import new_year_campaign_config


class NewYearCampaignTests(unittest.TestCase):
    def test_default(self):
        with patch.dict(os.environ, {}, clear=True):
            config = new_year_campaign_config()
            self.assertEqual(config["campaign_id"], "new-year-2027")
            self.assertIs(config["enabled"], True)
            self.assertEqual(config["starts_at"], "2026-12-22T00:00:00+05:30")
            self.assertEqual(config["ends_at"], "2027-01-08T00:00:00+05:30")

    def test_disable(self):
        with patch.dict(os.environ, {"MOODMEAL_NEW_YEAR_ENABLED": "false"}, clear=True):
            self.assertIs(new_year_campaign_config()["enabled"], False)

    def test_override(self):
        with patch.dict(os.environ, {
            "MOODMEAL_NEW_YEAR_START": "2026-12-30T00:00:00+05:30",
            "MOODMEAL_NEW_YEAR_END": "2027-01-02T00:00:00+05:30",
        }, clear=True):
            config = new_year_campaign_config()
            self.assertTrue(config["enabled"])
            self.assertEqual(config["starts_at"], "2026-12-30T00:00:00+05:30")

    def test_invalid_date_fails_closed(self):
        with patch.dict(os.environ, {"MOODMEAL_NEW_YEAR_START": "not-a-date"}, clear=True):
            self.assertFalse(new_year_campaign_config()["enabled"])

    def test_inverted_date_fails_closed(self):
        with patch.dict(os.environ, {"MOODMEAL_NEW_YEAR_START": "2028-01-01T00:00:00+05:30"}, clear=True):
            self.assertFalse(new_year_campaign_config()["enabled"])

    def test_require_timezone(self):
        with patch.dict(os.environ, {"MOODMEAL_NEW_YEAR_START": "2026-12-22T00:00:00"}, clear=True):
            self.assertFalse(new_year_campaign_config()["enabled"])


if __name__ == "__main__":
    unittest.main()
