"""
Geriye dönük uyumlu doğrulama giriş noktası (P0-7: sabit /working_dir yolu kaldırıldı).
Hem `pytest -q` hem `python3 test_backend_verification.py` ile çalışır.
"""
from __future__ import annotations

import os
import sys
import unittest

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)


def run_tests() -> bool:
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=os.path.join(BASE_DIR, "tests"), pattern="test_*.py")
    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result.wasSuccessful()


if __name__ == "__main__":
    ok = run_tests()
    sys.exit(0 if ok else 1)
