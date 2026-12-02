import logging
import unittest

from app.auth.log_redaction import RedactAuthQueryFilter, install_access_log_redaction


def access_record(path: str) -> logging.LogRecord:
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                             ("127.0.0.1:5000", "GET", path, "1.1", 303), None)


class RedactAuthQueryFilterTests(unittest.TestCase):
    def test_callback_code_and_state_never_reach_the_log(self):
        record = access_record("/api/auth/google/callback?state=STATE123&code=4%2FCODE456&scope=openid")
        self.assertTrue(RedactAuthQueryFilter().filter(record))
        message = record.getMessage()
        self.assertNotIn("CODE456", message)
        self.assertNotIn("STATE123", message)
        self.assertIn("/api/auth/google/callback?[redacted]", message)

    def test_start_query_is_redacted_too(self):
        record = access_record("/api/auth/google/start?next=%2Fmatches")
        RedactAuthQueryFilter().filter(record)
        self.assertIn("/api/auth/google/start?[redacted]", record.getMessage())

    def test_other_paths_are_untouched(self):
        for path in ("/api/players?position=GK", "/api/auth/session", "/api/auth/google/callback"):
            record = access_record(path)
            RedactAuthQueryFilter().filter(record)
            self.assertIn(path, record.getMessage())

    def test_unusual_records_pass_through(self):
        record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "plain message", None, None)
        self.assertTrue(RedactAuthQueryFilter().filter(record))
        self.assertEqual(record.getMessage(), "plain message")

    def test_installing_twice_adds_one_filter(self):
        name = "test.redaction.access"
        install_access_log_redaction(name)
        install_access_log_redaction(name)
        logger = logging.getLogger(name)
        self.assertEqual(sum(isinstance(f, RedactAuthQueryFilter) for f in logger.filters), 1)
