# Live Agent Feed (Phase 1 panel)
Read-only view of recorded JSONL runs under data/ (pilot, pilot_v2, pilot_v2_3b, later datasets). See simulation/game.py and run.py for format.
Backend (new file backend/app/runs.py, router included in main.py):
 GET /api/runs -> list {dataset, run_id, label, style, seed, model_id, protocol_version, n_messages, n_invalid_bids, mean_price|null}.
 GET /api/runs/{dataset}/{run_id} -> header, events (drop the bulky `prompt` field), summary.
 WS /api/ws/replay/{dataset}/{run_id}?speed= : streams events in order, then {"type":"end"}; speed 0.5..20, pause handled client-side or by closing; clean disconnect.
 Data root via env COLLUSION_DATA. Validate dataset/run_id against ^[A-Za-z0-9_-]+$ and against the actual listing (no path traversal). Skip .tmp, unfinished or corrupt files without failing.
Frontend: src/pages/AgentFeed.jsx, enable nav item, real page switching. Run selector (grouped by dataset), summary cards (label, model, mean winning price, valid-bid rate,
 rounds) computed from real data, chat-style stream with pastel colour per agent, round separators, private bids visually distinct (bid, cost, valid), result rows.
 Replay controls: play/pause, restart, step, speed, show all. Loading/empty/error states.
 Datasets pilot and pilot_v2 carry a visible "Pilot: failed quality gates, not the research dataset" note. Ground-truth label is the INSTRUCTED label; call it "Instructed: honest/colluding".
 Mock mode has a small clearly labelled mock run. Render model text as text only. Light design as existing. Works at 375 px.
pytest with tmp fixtures: list, detail without prompts, traversal rejected, corrupt skipped, replay order and end.
