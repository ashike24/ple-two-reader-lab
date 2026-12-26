import os, pathlib, sys
ENTRY = pathlib.Path(os.environ.get("ENTRY", pathlib.Path(__file__).resolve().parents[2] / "ple-two-reader"))
sys.path.insert(0, str(ENTRY))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "scripts"))
