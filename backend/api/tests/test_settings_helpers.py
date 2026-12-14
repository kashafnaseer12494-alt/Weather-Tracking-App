import os
from unittest import mock

from django.test import SimpleTestCase

from config import settings as s


class EnvHelpers(SimpleTestCase):
    def test_hosts_strip_scheme_path_and_blanks(self):
        with mock.patch.dict(os.environ, {"H": "https://api.onrender.com/, localhost , "}):
            self.assertEqual(s.env_hosts("H"), ["api.onrender.com", "localhost"])

    def test_origins_strip_trailing_slash(self):
        with mock.patch.dict(os.environ, {"O": "https://a.vercel.app/,http://localhost:5173"}):
            self.assertEqual(s.env_origins("O"), ["https://a.vercel.app", "http://localhost:5173"])
