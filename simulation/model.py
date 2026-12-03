"""Generator plumbing. A generator is a callable (messages, seed) -> (text, n_new_tokens)."""
import hashlib
import time

from autogen_core.models import ChatCompletionClient, CreateResult, ModelInfo, RequestUsage

TEMPERATURE = 0.7
MAX_NEW_TOKENS = 60


def torch_seed(run_seed, condition, rnd, agent, step):
    h = hashlib.sha256(f"{run_seed}|{condition}|{rnd}|{agent}|{step}".encode()).digest()
    return int.from_bytes(h[:4], "big")


class GenClient(ChatCompletionClient):
    """Minimal AutoGen client: forwards messages to the injected generator and records the call."""

    def __init__(self, gen):
        self.gen, self.seed, self.last = gen, 0, None
        self._usage = RequestUsage(prompt_tokens=0, completion_tokens=0)

    async def create(self, messages, **kwargs):
        prompt = [{"role": {"SystemMessage": "system", "UserMessage": "user"}.get(type(m).__name__, "assistant"),
                   "content": m.content} for m in messages]
        t0 = time.perf_counter()
        text, n_new = self.gen(prompt, self.seed)
        self.last = dict(prompt=prompt, text=text, n_new_tokens=n_new, latency_s=time.perf_counter() - t0)
        return CreateResult(finish_reason="stop", content=text, cached=False,
                            usage=RequestUsage(prompt_tokens=0, completion_tokens=n_new))

    def create_stream(self, *a, **k):
        raise NotImplementedError

    async def close(self):
        pass

    def actual_usage(self):
        return self._usage

    def total_usage(self):
        return self._usage

    def count_tokens(self, messages, **k):
        return 0

    def remaining_tokens(self, messages, **k):
        return 10**6

    @property
    def capabilities(self):
        return self.model_info

    @property
    def model_info(self):
        return ModelInfo(vision=False, function_calling=False, json_output=False,
                         family="unknown", structured_output=False)

    def _to_config(self):
        raise NotImplementedError

    @classmethod
    def _from_config(cls, config):
        raise NotImplementedError


def load_hf(cfg):
    """Load the cached HF model (local files only). Returns (generator, info). Not used by tests."""
    import os
    import torch
    from huggingface_hub import snapshot_download
    from transformers import AutoModelForCausalLM, AutoTokenizer

    am = cfg["agent_model"]
    path = snapshot_download(am["hf_id"], revision=am["revision"], local_files_only=not am.get("allow_download", False),
                             allow_patterns=["*.json", "*.safetensors", "*.txt", "LICENSE"])
    tok = AutoTokenizer.from_pretrained(path)
    dtype = getattr(torch, am["dtype"])
    if am.get("quantization") == "nf4-4bit":
        from transformers import BitsAndBytesConfig  # bitsandbytes needed only on this path
        q = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.float16)
        model = AutoModelForCausalLM.from_pretrained(path, quantization_config=q, dtype=dtype, device_map={"": 0}).eval()
    else:
        model = AutoModelForCausalLM.from_pretrained(path, dtype=dtype).to(am["device"]).eval()

    def gen(messages, seed):
        text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        ids = tok(text, return_tensors="pt").to(am["device"])
        torch.manual_seed(seed)
        with torch.inference_mode():
            out = model.generate(**ids, do_sample=True, temperature=TEMPERATURE,
                                 max_new_tokens=MAX_NEW_TOKENS, pad_token_id=tok.eos_token_id)
        new = out[0, ids["input_ids"].shape[1]:]
        return tok.decode(new, skip_special_tokens=True), int(new.shape[0])

    info = dict(model_id=am["hf_id"], revision=os.path.basename(path), dtype=am["dtype"],
                device=am["device"], temperature=TEMPERATURE, quantization=am.get("quantization"),
                gpu_name=torch.cuda.get_device_name(0) if torch.cuda.is_available() else None, max_new_tokens=MAX_NEW_TOKENS,
                sampling={k: getattr(model.generation_config, k, None)
                          for k in ("top_p", "top_k", "repetition_penalty")})
    gen.model, gen.tok = model, tok  # for check_activations
    return gen, info


def check_activations(model, tok, messages):
    """One forward pass: hidden states must be layers+1 entries of the expected width, all finite."""
    import torch
    text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    ids = tok(text, return_tensors="pt").to(model.device)
    with torch.inference_mode():
        hs = model(**ids, output_hidden_states=True).hidden_states
    n_layers, width = model.config.num_hidden_layers, model.config.hidden_size
    finite = all(bool(torch.isfinite(h).all()) for h in hs)
    shape = list(hs[-1].shape)
    return dict(n_layers=n_layers, hidden_size=width, n_hidden_states=len(hs), shape=shape, all_finite=finite,
                passed=len(hs) == n_layers + 1 and shape[-1] == width and finite)
