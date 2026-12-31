import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from deploy.configure_logging import write_config


class FileLoggingTests(unittest.TestCase):
    def test_application_errors_access_logs_and_rotation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write_config(directory)
            config = json.loads(path.read_text())
            config["handlers"]["file"]["maxBytes"] = 1024
            path.write_text(json.dumps(config))
            code = '''
import json, logging, logging.config, sys
logging.config.dictConfig(json.load(open(sys.argv[1])))
try:
    raise ValueError("test-job-error")
except ValueError:
    logging.getLogger("app.workers.audio_worker").exception("Audio processing failed: test-job")
logging.getLogger("uvicorn.access").info('%s - "%s %s HTTP/%s" %d', "127.0.0.1", "GET", "/health?token=access-secret", "1.1", 200)
for i in range(20):
    logging.getLogger("uvicorn.error").info("rotation-marker-%s " + "x" * 100, i)
logging.shutdown()
'''
            result = subprocess.run([sys.executable, "-c", code, str(path)],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            files = list((Path(directory) / "logs").glob("audioai.log*"))
            self.assertGreater(len(files), 1)
            self.assertLessEqual(len(files), 6)
            text = "\n".join(p.read_text(encoding="utf-8") for p in files)
            self.assertIn("test-job-error", text)
            self.assertIn("Traceback", text)
            self.assertIn("GET /health", text)
            self.assertNotIn("access-secret", text)
            self.assertNotIn("access-secret", result.stderr)
            self.assertIn("rotation-marker-19", text)
            self.assertEqual(text.count("Audio processing failed: test-job"), 1)
            self.assertIn("test-job-error", result.stderr)

    def test_invalid_level_fails_before_startup(self):
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                write_config(directory, "invalid")
