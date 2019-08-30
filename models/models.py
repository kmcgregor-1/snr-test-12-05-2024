from sanic_openapi import doc

class FRBInjections:
    nt = doc.Integer("Number of time samples per chunk, default is 1024", required=False)
    nfreq = doc.Integer("Number of frequency samples per chunk, default is 16384", required=False)
    freq_lo_MHz = doc.Float("The lowest frequency value in a chunk, default is 400 MHz", required=False),
    freq_hi_MHz = doc.Float("The highest frequency value in a chunk, default is 800 MHz", required=False)
    dm = doc.Float("The dm of the pulse to be injected.", required=True)
    sm = doc.Float("The scattering time at 1GHz in ms of the pulse to be generated", required=True)
    intrinsic_width = doc.Float("The width of the pulse to be generated, in s", required=True)
    fluence = doc.Float("The fluence of the pulse to be generated in units * s", required=True)
    spectral_index = doc.Float("The spectral index of the pulse to be generated", required=True)
    t_arrival = doc.Float("Arrival time of the pulse in seconds as freq -> infinity relative to an arbitrary origin", required=False)
    gaussian_central_freq = doc.Float("The central frequency (in MHz) for a gaussian spectrum modulation", required=False)
    gaussian_fwhm = doc.Float("The FWHM (in MHz) for a gaussian spectrum modulation", required=False)

class Filename:
    filename = doc.String("The filename to stream to the API", required=True)

class Pulse:
    data = doc.List("stuff")
