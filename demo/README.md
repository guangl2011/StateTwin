# Demo dashboard

A static page that shows StateTwin's estimates beside the simulator's true values. Evidence level E1: simulation only.

```bash
pip install -e ".[dev,sandbox]"
python demo/export_demo.py                       # runs the engine, writes site/data.json
HOLDOUT_SEED=... python -m statetwin.evaluation.holdout --packs all --runs 100 --out .factory/holdout.json
python demo/holdout_summary.py .factory/holdout.json   # adds the hidden-test table
python -m http.server -d demo/site 8000
```

Run the last two steps after every export: `export_demo.py` rewrites `data.json` without the hidden-test table.

On Vercel, set the project's root directory to `demo/site` and leave the framework and build command empty.
