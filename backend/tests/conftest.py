import atexit
import os
from pathlib import Path
from tempfile import TemporaryDirectory

work = TemporaryDirectory(prefix="chordlab-test-")
atexit.register(work.cleanup)
os.environ["CHORDLAB_DATA"] = str(Path(work.name) / "storage")
os.environ["CHORDLAB_ORIGIN"] = "http://testserver"
os.environ["CHORDLAB_MIN_FREE_MB"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"
os.environ["NUMBA_NUM_THREADS"] = "1"
os.environ.pop("DATABASE_URL", None)

def pytest_sessionfinish(session, exitstatus):
    from app.db import engine
    engine.dispose()
