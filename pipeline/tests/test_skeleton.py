import importlib

import sigapi_pipeline


def test_every_stage_module_imports():
    assert sorted(sigapi_pipeline.STAGES) == [f"S{i}" for i in range(1, 9)]
    for module in set(sigapi_pipeline.STAGES.values()):
        importlib.import_module(module)
