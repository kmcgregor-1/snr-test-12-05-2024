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
    injection_program = doc.String("Name of the injection program", required=False)
    injection_program_id = doc.String("ID within the injection program", required=False)
    ra = doc.Float("J2000 right ascension in decimal degrees", required=True)
    dec = doc.Float("J2000 declination in decimal degrees", required=True)
    beam_no = doc.Integer("The beam number to inject into", required=True)
    dm = doc.Float("The dm of the pulse to be injected", required=True)
    tau_1_ghz = doc.Float(
        "The scattering time at 1GHz in ms of the pulse to be generated", required=True
    )
    pulse_width_ms = doc.Float(
        "The width of the pulse to be generated, in ms", required=True
    )
    snr = doc.Float("Injected SNR over the band", required=False)
    fluence = doc.Float(
        "The fluence of the pulse to be generated in units * s", required=True
    )
    spindex = doc.Float(
        "The spectral index of the pulse to be generated", required=True
    )
    running = doc.Float(
        "The spectral running (from the morphology working group's empirical model) of the pulse to be generated", required=True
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
    conserve_fluence = doc.Boolean(
        "A boolean stating whether fluence is to be conserved when applying a spectral modulation",
        required=False,
    )
    apply_calibration = doc.Boolean(
        "A boolean stating whether or not to apply the BF -> Jy fluence calibration spectrum",
        required=False
    )
    sample_beam = doc.Boolean(
        "A boolean stating whether or not to sample the beam uniformly in (x,y) within the beam width using the data driven beam model",
        required=False
    )
