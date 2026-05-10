import unittest

from backend_api import validate_run_import_payload


class BackendPayloadValidationTests(unittest.TestCase):
    def test_defaults_to_x_api(self):
        payload = {
            "notion_token": "n",
            "database_url": "https://notion.so/db",
            "x_bearer_token": "x",
            "username": "user",
        }
        mode = validate_run_import_payload(payload)
        self.assertEqual(mode, "x_api")

    def test_archive_requires_archive_path(self):
        payload = {
            "source_mode": "x_archive",
            "notion_token": "n",
            "database_url": "https://notion.so/db",
        }
        with self.assertRaises(ValueError):
            validate_run_import_payload(payload)

    def test_x_api_requires_credentials(self):
        payload = {
            "source_mode": "x_api",
            "notion_token": "n",
            "database_url": "https://notion.so/db",
        }
        with self.assertRaises(ValueError):
            validate_run_import_payload(payload)


if __name__ == "__main__":
    unittest.main()
