from sanic_openapi import doc

#######################
# FRBInjections Model #
#######################


# This class acts as a list of models for the injection service API. It gives
# a list of parameters, their types, and whether they are required for the
# pulse generation endpoint.


class FRBInjections:
    timeout_sec = doc.Float(
        "Timeout for retiring injection, default 300s.", required=False
    )
    injection_program = doc.String("Name of the injection program", required=True)
    injection_program_id = doc.String("ID within the injection program", required=True)
    ra = doc.Float("J2000 right ascension in decimal degrees", required=False)
    dec = doc.Float("J2000 declination in decimal degrees", required=False)
    beam_x = doc.Float(
        "The x coordinate in the beam model. If given with a beam_y and without ra/dec/sample_beam, then choose the specific given (x,y) for beam model application",
        required=False,
    )
    beam_y = doc.Float(
        "The y coordinate in the beam model. If given with a beam_x and without ra/dec/sample_beam, then choose the specific given (x,y) for beam model application",
        required=False,
    )
    beam_no = doc.Integer("The beam number to inject into", required=True)
    dm = doc.Float("The dm of the pulse to be injected", required=True)
    tau_1_ghz_ms = doc.Float(
        "The scattering time at 1GHz in ms of the pulse to be generated", required=True
    )
    pulse_width_ms = doc.Float(
        "The Gaussian FWHM width of the pulse to be generated, in ms", required=True
    )
    fluence_jy_ms = doc.Float(
        "The fluence of the pulse to be generated in BF * ms if not applying a calibration, and Jy * ms if applying a calibration",
        required=True,
    )
    spindex = doc.Float(
        "The spectral index of the pulse to be generated", required=True
    )
    running = doc.Float(
        "The spectral running (from the morphology working group's empirical model) of the pulse to be generated",
        required=True,
    )
    injection_time = doc.String(
        "A datetime string in the form in ISO format (`%y-%m-%dT%H:%M:%SZ`) representing the desired UTC injection time referenced to infinite frequency",
        required=True,
    )
    gaussian_central_freq = doc.Float(
        "The central frequency (in MHz) for a gaussian spectrum modulation",
        required=False,
    )
    gaussian_fwhm = doc.Float(
        "The FWHM (in MHz) for a gaussian spectrum modulation", required=False
    )
    plot = doc.Boolean(
        "A boolean stating whether you want to make a plot of the injected pulse into an array of zeroes",
        required=False,
    )
    apply_fluence_pipeline_calibration = doc.Boolean(
        "A boolean stating whether or not to apply the BF per Jy fluence calibration spectrum from the fluence pipeline",
        required=False,
    )
    apply_calibration_factor = doc.Boolean(
        "A boolean stating whether or not to apply the calibration factors introduced from the pipeline to the data. Not applied if apply_fluence_pipeline_calibration is True",
        required=False,
    ),
    apply_beam_model = doc.Boolean(
        "A boolean stating whether or not to apply the beam model. Set true to apply the beam model, by default the central x/y of the beam will be applied",
        required=False,
    )
    use_ra_dec = doc.Boolean(
        "A boolean stating whether or not to use ra/dec when applying the beam model. Set True to use ra/dec",
        required=False,
    )
    use_manual_xy = doc.Boolean(
        "A boolean stating whether or not to use manual x/y coordinates when applying the beam model. Set True to use manual x/y coordinates",
        required=False,
    )
    sample_beam = doc.Boolean(
        "A boolean stating whether or not to sample the beam uniformly in (x,y) within the beam width using the data driven beam model. If a beam_x and beam_y are given, those are used instead.",
        required=False,
    )
    use_empirical_spectral_model = doc.Boolean(
        "A boolean stating whether to use the empirical spectral model (spectral index + running)",
        required=False,
    )
    use_gaussian_spectral_model = doc.Boolean(
        "A boolean stating whether to use a gaussian spectral model (gaussian centrel frequency + FWHM)",
        required=False,
    )
