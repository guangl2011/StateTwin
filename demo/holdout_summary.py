"""Add the hidden test's scored rows to the dashboard data.

    python demo/holdout_summary.py bess.json engine.json ...

Reads the output of `python -m statetwin.evaluation.holdout` and copies only
aggregate rows. That output never contains the seed or a single case.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

DATA = Path(__file__).parent / "site" / "data.json"
MODELS = {
    "bess": "Battery",
    "engine": "Generator",
    "transformer": "Transformer",
    "power_module": "Power module",
}
# Metric name -> (plain label, factor, decimals, unit). Rows without a target
# or outside this table stay in the holdout output.
MEASURES = {
    "interval_90_coverage": ("True value inside the 90% range", 100.0, 0, "%"),
    "soc_rmse": ("Charge error", 100.0, 1, " points"),
    "cell_core_temperature_rmse_k": ("Core temperature error", 1.0, 1, " °C"),
    "hot_spot_temperature_rmse_k": ("Hot spot error", 1.0, 1, " °C"),
    "junction_temperature_max_rmse_k": ("Junction temperature error", 1.0, 1, " °C"),
}


def rows(paths: list[str]) -> tuple[list[list[str]], int]:
    """Scored rows in display form, and the number of runs behind them."""
    packs: dict[str, dict] = {}
    for path in paths:
        packs |= json.loads(Path(path).read_text(encoding="utf-8"))["packs"]
    out: list[list[str]] = []
    runs = min(pack["aggregate"]["n_runs"] for pack in packs.values())
    for key, model in MODELS.items():
        for metric in packs[key]["metrics"]:
            if metric["name"] not in MEASURES or metric["status"] == "unmeasured":
                continue
            label, factor, digits, unit = MEASURES[metric["name"]]

            def show(value: float, f=factor, d=digits, u=unit) -> str:  # noqa: ANN001
                return f"{value * f:.{d}f}{u}"

            low, high = metric["target_min"], metric["target_max"]
            if low is not None and high is not None:
                target = f"{show(low)} to {show(high)}"
            else:
                target = f"at most {show(high)}" if low is None else f"at least {show(low)}"
            out.append(
                [
                    model,
                    label,
                    target,
                    show(metric["median"]),
                    show(metric["worst_tail"]),
                    "Pass" if metric["status"] == "pass" else "Miss",
                ]
            )
    return out, runs


def main() -> None:
    scored, runs = rows(sys.argv[1:])
    data = json.loads(DATA.read_text(encoding="utf-8"))
    data["holdout"] = {
        "note": (
            f"{runs} simulated runs per model with a secret seed. A model passes a row only when "
            "both the typical run and the worst 10% of runs meet the target. The test does not "
            "yet vary the equipment itself, so a pass here is an early sign, not proof."
        ),
        "rows": scored,
    }
    DATA.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    for row in scored:
        print(" | ".join(row))


if __name__ == "__main__":
    main()
