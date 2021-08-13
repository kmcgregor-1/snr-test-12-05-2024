import requests
import numpy as np
import healpy as hp
from os import environ, path

# Import the RPC client
from ch_frb_l1.rpc_client import RpcClient

# Import the beam model and set the beam model configuration
from frb_common import beam_model

bm = beam_model.FutureCompositeBeamModel(
    beam_model.current_config, interpolate_bad_freq=True
)

# As a part of the polyphase filterbank (PFB) technique, some of the fluence
# of the pulse is lost to "ghost" images. Simulations were run to quantify
# this effect, which resulted in corrections per 16 channels repeated across
# the 16k channels of the band. Ziggy Pleunis wrote up a document detailing
# this, and it can be found on the CHIME doclib by looking up his name
pfb_bandpass = np.array(
    [
        0.52225748,
        0.58330915,
        0.6868705,
        0.80121821,
        0.89386546,
        0.95477358,
        0.98662733,
        0.99942558,
        0.99988676,
        0.98905127,
        0.95874124,
        0.90094667,
        0.81113021,
        0.6999944,
        0.59367968,
        0.52614263,
    ]
)
ghost_fraction = np.array(
    [
        0.6153307,
        0.81554234,
        0.93197548,
        0.9785794,
        0.98985761,
        0.99494398,
        0.99325186,
        0.99588874,
        0.99401113,
        0.99476594,
        0.9939824,
        0.99200857,
        0.97712371,
        0.94350243,
        0.84376553,
        0.63381582,
    ]
)


#############
# CONSTANTS #
#############


# CHIME constants
CHIME_freq_hi_MHz = 800.1953125
CHIME_freq_lo_MHz = 400.1953125
CHIME_nfreq = 16384
CHIME_nt = 1024


####################
# HELPER FUNCTIONS #
####################


# ------------------
# SPECTRAL MODIFIERS
# ------------------


def gaussian(nfreq, f_c, f_low, f_hi, fwhm):
    """
    Simple function to generate a gaussian array which will
    modulate the frequency component of an injected pulse
    with a gaussian envelope

    INPUT:
    ------

    nfreq : int
        The number of frequency channels in the pulse
    f_c : float
        The central frequency of the gaussian
    f_low : float
        The lowest frequency (in MHz) of the pulse (eg: 400 MHz for CHIME)
    f_hi : float
        The highest frequency (in MHz) of the pulse (eg: 800 MHz for CHIME)
    fwhm : float
        The full width at half-maximum for the Gaussian envelope (in MHz)

    OUTPUT:
    -------

    gaussian_modulation: numpy array of np.float32
        Numpy array containing a gaussian profile normalized to conserve fluence
    """
    freq = np.linspace(f_low, f_hi, nfreq, dtype=np.float32)
    sigma = fwhm / (2 * np.sqrt(2 * np.log(2)))
    gaussian_modulation = np.exp(-1 / 2 * ((freq - f_c) / sigma) ** 2)
    # Normalize so that the fluence of the intrinsic spectrum is conserved
    gaussian_modulation *= 16384.0 / gaussian_modulation.sum()
    return gaussian_modulation


def empirical_spectral_model(nfreq, f_low, f_hi, spindex, running):
    """
    Simple function to generate an array which can modulate the
    spectrum of an injected pulse using the empirical FRB model
    with spectral index and spectral running from the morphologies
    working group

    INPUT:
    ------

    nfreq : int
        The number of frequency channels in the pulse
    f_low : float
        The lowest frequency (in MHz) of the pulse (eg: 400 MHz for CHIME)
    f_hi : float
        The highest frequency (in MHz) of the pulse (eg: 800 MHz for CHIME)
    spindex : float
        The spectral index of the pulse to be used in the empirical model
    running : float
        The spectral running of the pulse to be used in the empirical model

    OUTPUT:
    -------

    empirical_modulation: numpy array of np.float32
        Numpy array containing the spectral modulation of the model normalized to conserve fluence
    """
    freq = np.linspace(f_low, f_hi, nfreq, dtype=np.float32)
    empirical_modulation = (freq / f_low) ** (spindex + running * np.log(freq / f_low))
    # Normalize so that the fluence of the intrinsic spectrum is conserved
    empirical_modulation *= 16384.0 / empirical_modulation.sum()
    return empirical_modulation


def get_beam_sensitivities_skycoords(ra, dec, t_inj, beam_number, freqs):
    """
    A function which uses the updated data driven primary beam model
    to retrieve sensitivities of the beam for a given ra, dec, and time.

    INPUT:
    ------

    ra : float
        The right ascension in celestial coordinates (in degrees)
    dec : float
        The declination in celestial coordinates (in degrees)
    t_inj : datetime
        The time of injection for the burst which the beam model is being calculated
    beam_number : int
        The beam number which the injection will occur
    freqs : numpy array
        The array of frequencies for which to calculate the beam model

    OUTPUT:
    -------

    sensitivities : numpy array
        The array of sensitivities for the given ra, dec, time, and beam number
    """
    # Set beams as an array, necessary for bm function
    beams = [beam_number]

    # Get the beam (x, y) from given (ra, dec)
    positions = bm.get_position_from_equatorial(ra, dec, t_inj)

    sensitivities = bm.get_sensitivity(
        beams=beams, positions=np.array(positions), freqs=freqs
    ).flatten()  # usually returned array has 3 axes, so flatten to (16384,)
    return sensitivities


def get_beam_sensitivities_beamcoords(x, y, beam_number, freqs):
    """
    A function which uses the updated data driven primary beam model
    to retrieve sensitivities of the beam for a given x,y.

    INPUT:
    ------

    x : float
        The beam model x position
    y : float
        The beam model y position
    beam_number : int
        The beam number which the injection will occur
    freqs : numpy array
        The array of frequencies for which to calculate the beam model

    OUTPUT:
    -------

    sensitivities : numpy array
        The array of sensitivities for the given x, y, and beam number
    """
    # Set beams as an array, necessary for bm function
    beams = [beam_number]

    # Get positions (array shape is due to bm function requirement)
    positions = np.array([[x, y]])

    # Calculate sensitivities
    sensitivities = bm.get_sensitivity(
        beams=beams, positions=positions, freqs=freqs
    ).flatten()  # usually returned array has 3 axes, so flatten to (16384,)
    return sensitivities


def beam_sampler(beam_number, freqs):
    """
    A function which takes a given beam number and randomly samples the beam
    model uniformly within the beam width

    INPUT:
    ------

    beam_number : int
        The number of the beam for which to calculate the combined, data driven
        beam model
    freqs : numpy array
        The array of frequencies for which to calculate the beam model

    OUTPUT:
    -------

    sensitivities : numpy array
        The array of sensitivities for the given beam_number and frequencies
    """
    # Set beams as an array, necessary for bm function
    beams = [beam_number]

    # Get the central (x,y) for beam 1064 @ 600 MHz
    x_c, y_c = bm.get_beam_positions(beams, freqs=[bm.clamp_freq]).flatten()

    # Get the beam widths (dx,dy) for beam 1064 @ bottom of the band
    dx, dy = bm.get_beam_widths(beams, CHIME_freq_lo_MHz).flatten()

    # Select some random positions within the beam width
    x_rand = np.random.random() * 2 * dx - dx
    y_rand = np.random.random() * 2 * dy - dy

    # Get positions (array shape is due to bm function requirement)
    positions = np.array([[x_c + x_rand, y_c + y_rand]])

    # Calculate sensitivities
    sensitivities = bm.get_sensitivity(
        beams=beams, positions=positions, freqs=freqs
    ).flatten()  # usually returned array has 3 axes, so flatten to (16384,)
    return sensitivities


# ----------------------
# TIME RELATED FUNCTIONS
# ----------------------


def get_frame0_time(url="http://carillon.chime:54321/get-frame0-time"):
    """
    Make a request to recieve the GPS time for frame number 0

    INPUT:
    ------

    url : string
        The url from which to request the frame0 ctime

    OUTPUT:
    -------

    frame0_ctime : int
        The GPS time at frame 0, given as a us int
    """
    resp = requests.get(url)
    tinfo = resp.json()
    frame0_time = int(tinfo["frame0_ctime"] * 1e6)
    return frame0_time


def timestamp2fpga(time, frame0_ctime):
    """
    Returns the fpga frame number for a given timestamp and frame0 ctime.

    INPUT:
    ------

    time : datetime
        The timestamp to turn to an FPGA frame number

    frame0_ctime : datetime
        The frame0 ctime with which to correct the timestamp

    OUTPUT:
    -------

    fpga_time : int
        The FPGA number corresponding to `time`
    """
    fpga_time = int((time - frame0_ctime).astype(int) / 2.56)
    return fpga_time


def dm_sweep(dm):
    # DM constant
    k_DM = 1.0 / 2.41e-4
    dt = k_DM * (1 / CHIME_freq_lo_MHz ** 2 - 1 / np.inf ** 2) * dm
    return dt


def get_bonsai_variances(beam_no, master):
    """
    A function to retrieve the bonsai variances from the L1 node via rpc_client
    for the given beam number.
    """
    rpc_server = master.parameters.get_beam_info(beam_no)["rpc_server"]
    # Use the "heavy" rpc port for retrieving variances
    if rpc_server.endswith("5555"):
        rpc_server = rpc_server.replace("5555", "5556")

    servers = {"get-variances": rpc_server}
    client = RpcClient(servers=servers)
    variances = client.get_bonsai_variances()
    return variances


# ---------------------
# RADIOMETER CONVERSION
# ---------------------


haslam_file = environ.get('HASLAM_MAP_FILE') #"/intensity-data/processed/haslam_map/haslam408_ds_Remazeilles2014.fits"
haslam_lb = hp.read_map(haslam_file, dtype=float)
haslam = hp.Rotator(coord=["G", "C"]).rotate_map_pixel(
    haslam_lb
)  # change map to ra, dec coordinates
nside = hp.npix2nside(len(haslam))


def get_sky_temp(ra, dec):
    """
    Takes the destriped Haslam map available on the frb-archiver and calculates
    the sky temperature at a given ra/dec

    INPUT:
    ------

    ra : float
        The right ascension of the sky coordinate to obtain the sky temperature
    dec : float
        The declination of the sky coordinate to obtain the sky temperature

    OUTPUT:
    -------

    t_sky : float
        The sky temperature (in Kelvin) of the chosen sky location at (ra, dec)
    """
    idx = hp.ang2pix(nside, ra, dec, lonlat=True)
    t_sky = haslam[idx]
    return t_sky


def fluence_to_snr_radiometer(fluence_jy_ms, width, ra, dec):
    """
    Take a burst with a given fluence, width, ra, and dec, and calculate the SNR
    expected for the burst using the radiometer equation. Some representative
    values for the system temperature and gain are taken.

    INPUT:
    ------

    fluence_jy_ms : float
        The input fluence of the simulated burst in Jy ms
    width : float
        The input width of the simulated burst in ms
    ra : float
        The right ascension of the sky coordinate to obtain the sky temperature
    dec : float
        The declination of the sky coordinate to obtain the sky temperature

    OUTPUT:
    -------

    snr : float
        The estimated resulting SNR using the radiometer equation
    """
    t_rec = 50.0  # K
    t_sky = get_sky_temp(ra, dec)
    # Haslam map is at 408 MHz: scale using an index of -2.55
    # to 600 MHz
    t_sky *= (600.0 / 408.0) ** (-2.55)
    # The below gain estimate comes from the first 13 paper, and was used to
    # roughly estimate an FRB rate
    g = 1.16  # K / Jy
    n_p = 2.0  # Number of polarisations
    bw = 400e6  # Bandwidth in Hz

    # Radiometer equation, see e.g. Handbook of Pulsar Astronomy by Lorimer & Kramer
    snr = fluence_jy_ms * g * np.sqrt(n_p * bw) / ((t_rec + t_sky) * np.sqrt(width))
    return snr


# ---------------
# BEAM POSITIONS
# ---------------


def get_beam_centre(beam_no):
    """
    Get the centre of the beam at the clamping frequency using the beam model

    INPUT:
    ------

    beam_no : int
        The beam number to calculate the beam centre for

    OUTPUT:
    -------

    beam_x : float
        The x coordinate of the beam centre at the clamping frequency
    beam_y : float
        The y coordinate of the beam centre at the clamping frequency
    """
    beam_x, beam_y = np.squeeze(bm.get_beam_positions(beam_no, freqs=bm.clamp_freq))
    return beam_x, beam_y


def get_beam_centre_skycoords(beam_no, t_inj):
    """
    Get the centre of the beam at the clamping frequency using the beam model

    INPUT:
    ------

    beam_no : int
        The beam number to calculate the beam centre for
    t_inj : datetime
        The time of injection for the burst which the beam model is being calculated

    OUTPUT:
    -------

    ra : float
        The ra of the beam centre at the clamping frequency
    dec : float
        The dec of the beam centre at the clamping frequency
    """
    beam_x, beam_y = get_beam_centre(beam_no)
    ra, dec = np.squeeze(bm.get_equatorial_from_position(beam_x, beam_y, t_inj))
    return ra, dec
