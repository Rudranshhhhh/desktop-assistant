import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1]))

from app.config import Settings
from app.tools.file_manager import _approved_path


class FileManagerTests(unittest.TestCase):
    def test_path_must_be_under_approved_directory(self):
        with tempfile.TemporaryDirectory() as root:
            settings = Settings(jarvis_approved_dirs=root)
            self.assertEqual(_approved_path(root, settings), Path(root).resolve())
            with self.assertRaises(ValueError):
                _approved_path(str(Path(root).parent), settings)


if __name__ == "__main__":
    unittest.main()
