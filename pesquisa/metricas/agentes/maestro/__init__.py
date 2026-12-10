"""Experimento local com os contratos da API deste checkout."""
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
API = AQUI.parents[3] / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))
