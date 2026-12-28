"""CI's live server for contract-check and mount-check: `python3 tests/serve.py <data> <base> <port>`.

HMNews runs only under HMC, so the environment carries HMC's side:
HMNEWS_HMC_URL and HMNEWS_HMC_APP_KEY (the vendored mock-hmc's MOCK ONLY key),
HMNEWS_HMC_JWKS and HMNEWS_HMC_AUD."""
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent.parent)]
import uvicorn  # noqa: E402

from hmnews.main import create_app  # noqa: E402

app = create_app(sys.argv[1], base_path=sys.argv[2])
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[3]), log_level="warning")
