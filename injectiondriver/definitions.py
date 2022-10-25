import numpy as np

DEFAULT_INJ_DICT = {
    "timeout_sec": 600,
    "injection_program": "catalog1_live_beams_1",
    "injection_program_id": "catalog1_live_beams_1",
    "ra": 0.0,
    "dec": 0.0,
    "beam_x": 0.0,
    "beam_y": 0.0,
    "beam_no": 1064,
    "dm": 400.0,
    "tau_1_ghz_ms": 0.0,
    "pulse_width_ms": 3.0,
    "fluence_jy_ms": 20,
    "spindex": 0.0,
    "running": 0.0,
    "injection_time": "",
    "gaussian_central_freq": 0.0,
    "gaussian_fwhm": 0.0,
    "plot": False,
    "apply_fluence_pipeline_calibration": False,
    "apply_beam_model": False,
    "use_ra_dec": False,
    "use_manual_xy": False,
    "apply_calibration_factor": True,
    "sample_beam": False,
    "use_empirical_spectral_model": False,
    "use_gaussian_spectral_model": False,
    "duplicated_beams": False
}

INJ_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

FRB_DTYPE = [
    ("beam_no", np.int),
    ("injection_program_id", np.int),
    ("beam_x", np.float),
    ("beam_y", np.float),
    ("dm", np.float),
    ("tau_1_ghz", np.float),
    ("pulse_width_ms", np.float),
    ("fluence", np.float),
    ("spindex", np.float),
    ("running", np.float),
    ("to_inject", bool),
    ("injected", bool),
]


def delay_from_dm(dm):
    """
    Returns the delayover the CHIME band in seconds.
    """
    return 20 * dm / 1000.0
