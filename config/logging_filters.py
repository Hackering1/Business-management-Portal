"""Remove account-recovery tokens before emitting server log records."""
import logging
import re


class RedactResetPath(logging.Filter):
    pattern = re.compile(r"(/accounts/reset/)[^/\s]+/[^/\s]+")

    def filter(self, record):
        if record.name == "django.contrib.auth" and record.exc_info:
            record.msg = "Account-recovery email failed. Error type: %s."
            record.args = (record.exc_info[0].__name__,)
            record.exc_info = None
            record.exc_text = None
        message = record.getMessage()
        record.msg = self.pattern.sub(r"\1[redacted]/[redacted]", message)
        record.args = ()
        return True
