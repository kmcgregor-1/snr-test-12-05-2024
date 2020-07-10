import numpy as np

DEFAULT_INJ_DICT = {
    "timeout_sec": 600,
    "injection_program": "test",
    "injection_program_id": "test",
    "ra": 0.0,
    "dec": 0.0,
    "beam_x": 0.0,
    "beam_y": 0.0,
    "beam_no": 1064,
    "dm": 666.0,
    "tau_1_ghz_ms": 0.0,
    "pulse_width_ms": 0.0,
    "snr": 0.0,
    "fluence_jy_ms": 0.1,
    "spindex": 0.0,
    "running": 0.0,
    "injection_time": "2020-01-31T22:50:00.000000Z",
    "gaussian_central_freq": 0.0,
    "gaussian_fwhm": 0.0,
    "plot": False,
    "conserve_fluence": True,
    "apply_beam_model": True, 
    "apply_fluence_pipeline_calibration": False,
    "apply_calibration_factor": True,
    "sample_beam": False,
    "use_ra_dec": False,
    "use_manual_xy": True,
    "use_empirical_spectral_model": True,
    "use_gaussian_spectral_model": False
}

INJ_DATE_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"

FRB_DTYPE = [('beam_no', np.int),
             ('injection_program_id', np.int),
             ('beam_x', np.float),
             ('beam_y', np.float),
             ('dm', np.float),
             ('tau_1_ghz', np.float),
             ('pulse_width_ms', np.float),
             ('fluence', np.float),
             ('spindex', np.float),
             ('running', np.float),
             ('to_inject', bool),
             ('injected', bool)]

def delay_from_dm(dm):
    """
    Returns the delayover the CHIME band in seconds.
    """
    return 20*dm/1000.
