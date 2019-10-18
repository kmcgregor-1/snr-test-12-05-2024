from sanic_openapi import doc

#######################
# FRBInjections Model #
#######################

# This class acts as a list of models for the injection service API. It gives
# a list of parameters, their types, and whether they are required for the 
# pulse generation endpoint.

class FRBInjections:
    nt = doc.Integer(
        "Number of time samples per chunk, default is 1024", required=False,
    )
    nfreq = doc.Integer(
        "Number of frequency samples per chunk, default is 16384", required=False
    )
    freq_lo_MHz = doc.Float(
        "The lowest frequency value in a chunk, default is 400.1953125 MHz",
        required=False,
    )
    freq_hi_MHz = doc.Float(
        "The highest frequency value in a chunk, default is 800.1953125 MHz",
        required=False,
    )
    ra = doc.Float("J2000 right ascension in decimal degrees", required=True)
    dec = doc.Float("J2000 declination in decimal degrees", required=True)
    beam_no = doc.Integer("The beam number to inject into", required=True)
    dm = doc.Float("The dm of the pulse to be injected", required=True)
    sm = doc.Float(
        "The scattering time at 1GHz in ms of the pulse to be generated", required=True
    )
    width = doc.Float(
        "The width of the pulse to be generated, in s", required=True
    )
    fluence = doc.Float(
        "The fluence of the pulse to be generated in units * s", required=True
    )
    spindex = doc.Float(
        "The spectral index of the pulse to be generated", required=True
    )
    t_injection = doc.String(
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
    unique_id = doc.String(
        "The unique ID used to identify the injection", required=True
    )
    frb_master_base_url = doc.String(
        "The base url used to access various frb-master API endpoints", 
        required=False
    )
