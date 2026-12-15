# Contributing

The best first change is a new instant command.

1. Add it to `wingsuit/reflex.py`. Match the whole sentence. If there's any doubt, let it go to Claude.
2. Add a line for it in `tests/test_logic.py`, plus one sentence that looks similar and must *not* trigger it.
3. Run `& "$env:USERPROFILE\.wingsuit\venv\Scripts\python.exe" -m pytest tests`

The scripts in `bench/` drive the real desktop: they move windows, click and type. Save your work before running one. `bench/claude_live.py` uses your own API key and costs a few cents.

Changes to `wingsuit/safety.py` need a test that shows what is still refused or still asks first.
