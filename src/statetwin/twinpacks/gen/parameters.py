"""Sourced parameter table for the generator estimator pack (I05-3, REQ-PCK-02).

Every parameter the estimator uses is declared here with its value, unit,
uncertainty and source. A blank or omitted source fails validation at pack
load time — the same policy as the battery pack (twinpacks/bess/parameters.py).
This pack repeats that small class instead of importing it: device packs stay
independent implementations, sharing nothing but the TwinPack interface.

Real public data used (all retrieved from the cited documents):

- Caterpillar C32 generator set datasheet, performance no. EM0777-01
  (2021-06-07): 1000 ekW at 1500 rpm; fuel consumption 249.0 / 183.0 /
  126.7 / 74.0 L/h at 100 / 75 / 50 / 25 % load; fuel LHV 42 780 kJ/kg,
  density 850 g/L; exhaust stack gas temperature 464.6 °C at 100 % load;
  heat rejection to exhaust 871 kW at 100 % load.
  https://emc.cat.com/n/api/pubdirect?media_string_id=TSS-EM0777-01-GS-EPG-13453977.pdf

- Matsumoto, Park and Oda, "Numerical Analysis of Turbocharger Response
  Delay Mechanism", Honda R&D Technical Review 21(2): measured boost-pressure
  response of 1.37 s after a step load increase at 1750 rpm on a 2.2 L
  turbocharged diesel.
  https://global.honda/en/technical-review/PDF/021-2/21-2_159e.pdf

Values derived from the datasheet (labelled "derived (scaled)" below) are
least-squares or ratio computations over the cited points — data fitted to a
source, not measured by this project. Values labelled "assumption" are
placeholders with a stated reasoning; the uncertainty band of every entry is
an assumption, not a measurement. Each stated uncertainty is one standard
deviation in the parameter's own unit (REQ-PCK-02).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import Field, field_validator

from statetwin.twinpacks import Parameter

if TYPE_CHECKING:
    from statetwin.twinpacks.gen.model import GeneratorConfig

CAT_C32_SOURCE = (
    "Caterpillar C32 generator set datasheet, performance no. EM0777-01 "
    "(2021-06-07): 1000 ekW, 1500 rpm; fuel 249.0/183.0/126.7/74.0 L/h at "
    "100/75/50/25 % load, LHV 42780 kJ/kg, density 850 g/L; exhaust stack "
    "464.6 degC and 871 kW heat rejection at 100 % load"
)
HONDA_TURBO_SOURCE = (
    "Matsumoto, Park, Oda, 'Numerical Analysis of Turbocharger Response Delay "
    "Mechanism', Honda R&D Technical Review 21(2): 1.37 s measured boost "
    "response on a 2.2 L turbocharged diesel at 1750 rpm"
)


class SourcedParameter(Parameter):
    """A pack parameter whose uncertainty and source are mandatory and checked.

    The base `Parameter` already refuses an empty `source`; this subclass
    additionally refuses a whitespace-only citation and requires the
    uncertainty to be stated explicitly (silence is not a stated uncertainty;
    REQ-PCK-02).
    """

    uncertainty: float = Field(ge=0.0)

    # Default blank so an omitted source reaches the provenance validator and
    # fails with the REQ-PCK-02 message instead of a bare "field required".
    source: str = ""

    @field_validator("source")
    @classmethod
    def _cited(cls, source: str) -> str:
        if not source.strip():
            raise ValueError("source must be a citation or provenance note (REQ-PCK-02)")
        return source


# Fuel-power points of EM0777-01, converted with the datasheet's own fuel
# spec: P_fuel = L/h * 0.850 kg/L * 42780 kJ/kg / 3600 s.
FUEL_AT_RATED_W = 249.0 * 0.850 * 42.780e6 / 3600.0  # 2 515 107.5 W
# Least-squares Willans-line fit over the four points (load W, fuel W):
#   (250000, 747461.7), (500000, 1279775.6),
#   (750000, 1848452.5), (1000000, 2515107.5)
# P_engine = e_willans * (P_fuel - p0_fuel); residuals <= 18.2 kW of rated.
WILLANS_P0_W = 129795.7
WILLANS_E = 0.425777
# Exhaust split: the datasheet's 871 kW exhaust heat rejection at 100 % load
# divided by the 2515.1 kW fuel power at that point.
PHI_EXHAUST = 871.0e3 / FUEL_AT_RATED_W  # 0.3463
# Exhaust thermal conductance: 871 kW carried over the 737.75 K stack
# temperature minus the 298.15 K reference ambient.
K_EXHAUST_W_PER_K = 871.0e3 / (464.6 + 273.15 - 298.15)  # 1981.3 W/K

PARAMETER_TABLE: dict[str, SourcedParameter] = {
    "j": SourcedParameter(
        value=600.0,
        unit="J*s*s/1",  # J*s^2 = kg*m^2; slash-form per the pack-suite convention
        uncertainty=300.0,
        source=(
            "assumption: total drivetrain inertia of a ~1 MWe, 1500 rpm "
            "genset (engine flywheel plus alternator rotor), sized so a full "
            "rated-load step moves the speed by the order of the ISO 8528-5 "
            "G2 band within seconds; placeholder for manufacturer "
            "flywheel-effect data. The uncertainty band is assumed"
        ),
    ),
    "p0_fuel": SourcedParameter(
        value=WILLANS_P0_W,
        unit="W",
        uncertainty=5000.0,
        source=(
            "derived (scaled): least-squares Willans-line intercept over the "
            "four fuel-consumption points of EM0777-01; a fit to published "
            "data, not a measurement. The uncertainty band is assumed"
        ),
    ),
    "e_willans": SourcedParameter(
        value=WILLANS_E,
        unit="1",
        uncertainty=0.01,
        source=(
            "derived (scaled): least-squares Willans-line slope over the "
            "four fuel-consumption points of EM0777-01 (0.4258 W per W "
            "above the intercept, ~42.6 % peak efficiency); a fit to "
            "published data, not a measurement. The uncertainty band is assumed"
        ),
    ),
    "p_rated": SourcedParameter(
        value=1.0e6,
        unit="W",
        uncertainty=0.0,
        source=(
            "EM0777-01 nameplate: 1000 ekW genset output at 1500 rpm, shared "
            "as nameplate data; taken as exact"
        ),
    ),
    "omega_rated": SourcedParameter(
        value=1500.0 * 2.0 * 3.141592653589793 / 60.0,
        unit="1/s",
        uncertainty=0.0,
        source=("EM0777-01 nameplate: 1500 rpm converted to rad/s; taken as exact"),
    ),
    "boost_ratio_rated": SourcedParameter(
        value=300000.0 / 101325.0,
        unit="1",
        uncertainty=0.5,
        source=(
            "assumption: rated intake-manifold absolute pressure as a ratio "
            "to ambient (~2.96, i.e. ~300 kPa absolute — a typical boost "
            "ratio for a turbocharged-aftercooled large diesel); EM0777-01 "
            "states no boost figure. Replace with engine data; the "
            "uncertainty band is assumed"
        ),
    ),
    "tau_tc": SourcedParameter(
        value=3.0,
        unit="s",
        uncertainty=1.5,
        source=(
            "scaled assumption: turbocharger boost lag. "
            + HONDA_TURBO_SOURCE
            + "; scaled up for a 32 L industrial engine as an assumption, "
            "not measured. The uncertainty band is assumed"
        ),
    ),
    "phi_exh": SourcedParameter(
        value=PHI_EXHAUST,
        unit="1",
        uncertainty=0.05,
        source=(
            "derived (scaled): EM0777-01 exhaust heat rejection 871 kW at "
            "100 % load divided by the 2515.1 kW fuel power at that point "
            "(0.3463 of fuel energy to the exhaust stream); a ratio of "
            "published figures, not a measurement. The uncertainty band is assumed"
        ),
    ),
    "k_exh": SourcedParameter(
        value=K_EXHAUST_W_PER_K,
        unit="W/K",
        uncertainty=200.0,
        source=(
            "derived (scaled): EM0777-01 exhaust heat rejection 871 kW over "
            "the 737.75 K stack temperature minus the 298.15 K reference "
            "ambient (1981.3 W/K effective exhaust-to-ambient conductance); "
            "the reference ambient is an assumption, so the band is assumed"
        ),
    ),
    "tau_exh": SourcedParameter(
        value=30.0,
        unit="s",
        uncertainty=15.0,
        source=(
            "assumption: exhaust-system thermal time constant, order of tens "
            "of seconds for an industrial diesel; no public source identified "
            "(recorded in the model card). The uncertainty band is assumed"
        ),
    ),
    "tau_sens": SourcedParameter(
        value=2.0,
        unit="s",
        uncertainty=1.0,
        source=(
            "assumption: exhaust thermocouple time constant, order of "
            "seconds for a heavy-duty exposed junction; no public source "
            "identified (recorded in the model card). The uncertainty band "
            "is assumed"
        ),
    ),
}

# Parameter name -> GeneratorConfig field holding the value.
_VALUE_FIELDS = {
    "p0_fuel": "p0_fuel",
    "e_willans": "e_willans",
}


def load_sourced_parameters(config: GeneratorConfig) -> dict[str, SourcedParameter]:
    """The pack's parameters from the sourced table, valued from `config`.

    Provenance and uncertainty describe the defaults; a custom config changes
    the value, not where it came from. A table entry without a source raises
    here — pack construction calls this, so the failure is at load time.
    """
    return {
        name: SourcedParameter(
            value=float(getattr(config, _VALUE_FIELDS.get(name, name))),
            unit=entry.unit,
            uncertainty=entry.uncertainty,
            source=entry.source,
        )
        for name, entry in PARAMETER_TABLE.items()
    }
