# Colab 7B pilot notebook
1. simulation/run.py and analyze.py: argparse --config (default configs/base.yaml), --out, --seeds START END, keeping today's defaults. Header logs quantization
   and actual GPU name; LIBS versions must tolerate an absent package (log null).
2. simulation/model.py load_hf: optional agent_model.quantization "nf4-4bit" -> BitsAndBytesConfig(load_in_4bit, nf4, float16 compute), device_map {"":0},
   no .to(). Download allowed only when agent_model.allow_download is true. Existing Mac path unchanged. Optional import so the Mac needs no bitsandbytes.
   Expose check_activations(model, tok, messages) -> {n_layers, hidden_size, n_hidden_states, shape, all_finite, passed}.
   Pass rule: n_hidden_states == num_hidden_layers+1, width == hidden_size, all finite. Keep load_hf's two-value return.
3. configs/colab_7b.yaml: model/revision above, device cuda, nf4-4bit, allow_download true, seed 42, same scenario block as base.yaml.
4. tools/make_notebook.py generates colab/pilot_7b.ipynb (valid nbformat 4 JSON, no new dependency) embedding simulation/{__init__,model,game,run,analyze}.py,
   configs/colab_7b.yaml and the two v3 prompt files verbatim via %%writefile cells. Cells: GPU check with a clear message if none; pip install
   transformers==5.25.0 accelerate==1.16.0 autogen-core==0.7.5 autogen-agentchat==0.7.5 bitsandbytes==0.50.2 (never reinstall torch);
   files; load + activation check (assert passed, write data/pilot_v3_7b/activation_check.json); run seeds 300..309 reusing the already loaded model, not
   loading twice, resumable; report; zip data/pilot_v3_7b and google.colab.files.download. Optional Drive backup OFF by default.
   No tokens, no personal details, no tunnels.
5. make colab regenerates it. Test: the embedded copies equal the repo files byte for byte, all code cells parse, defaults unchanged.
