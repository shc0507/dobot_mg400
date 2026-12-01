"""Human acquisition and calibration workspace."""

from ..sample_search import register
from . import Workspace

WORKSPACE = Workspace(
    id="sample-search",
    order=45,
    title={"en": "Sample Search", "zh": "样品搜索"},
    register=register,
)
