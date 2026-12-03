import ast
import json
import sys
from pathlib import Path

import pytest

from simulation import run
from simulation.model import check_activations
from tools import make_notebook as mn

ROOT = Path(__file__).resolve().parents[2]


def test_notebook_embeds_files_verbatim_and_parses():
    nb = mn.build()
    json.loads(json.dumps(nb))
    assert nb["nbformat"] == 4
    cells = [c for c in nb["cells"] if c["cell_type"] == "code"]
    written = {}
    for c in cells:
        src = "".join(c["source"])
        if src.startswith("%%writefile "):
            head, body = src.split("\n", 1)
            written[head.split()[1]] = body
        elif not src.startswith("!"):
            ast.parse(src)
    assert set(written) == set(mn.FILES)
    for f, body in written.items():
        assert body.encode() == (ROOT / f).read_bytes()
    for f in mn.FILES:
        if f.endswith(".py"):
            ast.parse(written[f])
    pip = "".join(next(c["source"] for c in cells if "pip install" in "".join(c["source"])))
    assert "bitsandbytes==0.50.2" in pip and "torch" not in pip.replace("never reinstall torch", "")


def test_colab_config_and_defaults_unchanged():
    cfg = run.load_config(ROOT / "configs/colab_7b.yaml")
    am = cfg["agent_model"]
    assert (am["device"], am["quantization"], am["allow_download"], cfg["seed"]) == ("cuda", "nf4-4bit", True, 42)
    assert cfg["scenario"] == run.load_config()["scenario"]
    a = run.parse_args([])
    assert (a.config.endswith("configs/base.yaml"), a.out.endswith("data/pilot_v3_3b"), a.seeds) == (True, True, [200, 210])
    assert run.load_config()["agent_model"]["hf_id"] == "Qwen/Qwen2.5-3B-Instruct"
    assert set(run.lib_versions()) == set(run.LIBS)


class FakeTok:
    def apply_chat_template(self, m, tokenize, add_generation_prompt):
        return "x"

    def __call__(self, text, return_tensors):
        class B(dict):
            def to(self, d):
                return self
        return B(input_ids=[0])


def fake_model(n_hs, width, bad=False):
    torch = pytest.importorskip("torch")

    class Out:
        hidden_states = tuple(torch.full((1, 3, width), float("nan") if bad and i == 2 else 1.0) for i in range(n_hs))

    class M:
        device = "cpu"
        config = type("C", (), dict(num_hidden_layers=4, hidden_size=8))()

        def __call__(self, **kw):
            assert kw["output_hidden_states"]
            return Out
    return M()


def test_check_activations_pass_and_fail():
    ok = check_activations(fake_model(5, 8), FakeTok(), [])
    assert ok["passed"] and ok["n_hidden_states"] == 5 and ok["shape"] == [1, 3, 8]
    assert not check_activations(fake_model(4, 8), FakeTok(), [])["passed"]
    assert not check_activations(fake_model(5, 16), FakeTok(), [])["passed"]
    assert not check_activations(fake_model(5, 8, bad=True), FakeTok(), [])["passed"]


def test_runs_inside_a_live_event_loop_like_colab(tmp_path):
    import asyncio
    from simulation.run import load_config, run_pilot
    info = dict(model_id="x", revision="y", dtype="f", device="cuda", temperature=0.7)

    async def main():
        return run_pilot(load_config(), info, lambda m, s: ("ok BID: 150", 3), tmp_path, range(300, 301))

    assert all(asyncio.run(main()))


def test_no_empty_writefile_cells():
    from tools.make_notebook import build
    for c in build()["cells"]:
        src = "".join(c["source"])
        if src.startswith("%%writefile"):
            assert src.split("\n", 1)[1].strip()
