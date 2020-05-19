#!/usr/bin/env python
# -*- coding: utf-8 -*-

# Logging
import logging

# For interfacing with frb-master/simpulse container
import requests

# Environment variables
from os import environ

# numpy
import numpy as np

# datetime
from datetime import datetime, timedelta

# API imports
from sanic import Sanic
from sanic_openapi import swagger_blueprint, doc
from sanic.response import json, file_stream, stream
from sanic.exceptions import ServerError

# Asynchronous processing
import asyncio

# Import data models
from models import models

# CHIME/FRB API
from chime_frb_api import frb_master

# Beam model
from frb_common import beam_model

# RpcClient import
from ch_frb_l1.rpc_client import RpcClient

# Utilities for mimic API
from mimic_utils import get_bonsai_variances

# Import the beam model and set the beam model configuration
from frb_common import beam_model

bm = beam_model.FutureCompositeBeamModel(
    beam_model.current_config, interpolate_bad_freq=True
)

# Use glob to get the latest CygA calibration spectrum
from glob import glob

cal_path = "/frb-archiver/flux_calibration_products/CYG_A/frb_CYG_A*beam_1105*.npz"
cal_files = glob(cal_path).sort()

# Logging Config
LOGGING_CONFIG = {}
logging_format = "[%(asctime)s] %(process)d-%(levelname)s "
logging_format += "%(module)s::%(funcName)s():l%(lineno)d: "
logging_format += "%(message)s"

# Configure Logging
logging.basicConfig(format=logging_format, level=logging.DEBUG)
log = logging.getLogger()

# Create the mimic app
app = Sanic("mimic", log_config=LOGGING_CONFIG)

# OpenAPI blueprints
app.blueprint(swagger_blueprint)

# API configuration from environment variables
MIMIC_CONFIG = {
    "mimic_host": environ.get("MIMIC_HOST", default="0.0.0.0"),
    "mimic_port": environ.get("MIMIC_PORT", default="8220"),
    "simpulse_host": environ.get("SIMPULSE_HOST", default="0.0.0.0"),
    "simpulse_port": environ.get("SIMPULSE_PORT", default="8221"),
    "frb_master_host": environ.get("FRB_MASTER_HOST", default="0.0.0.0"),
    "frb_master_port": environ.get("FRB_MASTER_PORT", default="8001"),
}

master = frb_master.FRBMaster(
    base_url="http://{}:{}".format(
        MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]
    )
)


#############
# CONSTANTS #
#############


# Datetime formatting
date_format = "%Y-%m-%dT%H:%M:%S.%fZ"

# DM constant
k_DM = 1.0 / 2.41e-4

# CHIME constants
CHIME_freq_hi_MHz = 800.1953125
CHIME_freq_lo_MHz = 400.1953125
CHIME_nfreq = 16384
CHIME_nt = 1024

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
    dt = k_DM * (1 / 400 ** 2 - 1 / np.inf ** 2) * dm
    return dt


# ---
# ETC
# ---


def event_scrubber():
    """
    The event scrubber takes in the sky location and time for FRBs in a
    population and axes any events that would likely be far below the
    detection threshold.
    """
    pass


#####################
# MIMIC APPLICATION #
#####################


# Listener to ensure everything is properly set up for mimic to work before
# the server process begins
@app.listener("before_server_start")
async def setup(app, loop):
    pass


@app.listener("after_server_start")
async def notify_server_started(app, loop):
    log.info("Mimic server successfully started")


# Route for generating a pulse
@app.route("/generate-pulse", methods=["POST"], strict_slashes=True)
@doc.summary("Generate an array of intensities using simpulse")
@doc.consumes(models.FRBInjections, location="body")
async def generate_pulse(request):
    log.info("Beginning generate-pulse routine...")
    frb_master_base_url = "http://{}:{}".format(
        MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]
    )

    # Unpack requested arguments (a model for the pulse parameters
    # to be sent can be found in `models/models.py`)
    pulse_pars = request.json

    # Set CHIME constants
    pulse_pars["nt"] = CHIME_nt
    pulse_pars["nfreq"] = CHIME_nfreq
    pulse_pars["freq_hi_MHz"] = CHIME_freq_hi_MHz
    pulse_pars["freq_lo_MHz"] = CHIME_freq_lo_MHz

    # Determine the fpga frame number for the injection
    t_injection = pulse_pars["injection_time"]
    t_injection = datetime.strptime(t_injection, date_format)
    t_injection_np = np.datetime64(t_injection)

    # Set fpga0 of the injection time
    frame0_ctime = get_frame0_time()
    fpga0_injection = timestamp2fpga(t_injection_np, frame0_ctime)
    pulse_pars["timestamp_fpga_injection"] = fpga0_injection

    # Determine the expected detection time
    dm_sweep_s = dm_sweep(pulse_pars["dm"])
    t_expected = t_injection + timedelta(seconds=dm_sweep_s)
    t_expected_np = np.datetime64(t_expected)
    t_expected_str = datetime.strftime(t_expected, date_format)
    pulse_pars["t_expected"] = t_expected_str

    # Set fpga0 for the expected arrival
    fpga0_expected = timestamp2fpga(t_expected_np, frame0_ctime)
    pulse_pars["timestamp_fpga_expected"] = fpga0_expected

    # Set the frb master url for use in the simpulse container
    pulse_pars["frb_master_base_url"] = frb_master_base_url
    log.info("pulse_pars: {}".format(pulse_pars))

    # Create an array of spectral modulations to send to simpulse, and grab
    # all relevant parameters from the input regarding spectarl modulation
    spectral_model = np.ones(CHIME_nfreq)
    beam_model = np.ones(CHIME_nfreq)
    gaussian_central_freq = pulse_pars["gaussian_central_freq"]
    gaussian_fwhm = pulse_pars["gaussian_fwhm"]
    running = pulse_pars["running"]
    spindex = pulse_pars["spindex"]
    ra = pulse_pars["ra"]
    dec = pulse_pars["dec"]
    beam_x = pulse_pars["beam_x"]
    beam_y = pulse_pars["beam_y"]
    beam_no = pulse_pars["beam_no"]
    sample_beam = pulse_pars["sample_beam"]
    apply_fluence_pipeline_calibration = pulse_pars[
        "apply_fluence_pipeline_calibration"
    ]
    apply_calibration_factor = pulse_pars["apply_calibration_factor"]

    # If gaussian parameters are given, and not using the empirical model
    using_empirical_model = spindex or running
    if gaussian_central_freq and gaussian_fwhm and not using_empirical_model:
        # Modulate the frequency spectrum by a gaussian profile
        log.info("Generating spectral gaussian profile...")
        gaussian_modulation = gaussian(
            CHIME_nfreq,
            gaussian_central_freq,
            CHIME_freq_lo_MHz,
            CHIME_freq_hi_MHz,
            gaussian_fwhm,
        )
        spectral_model = spectral_model * gaussian_modulation
    # Apply empirical model if using that model instead
    elif using_empirical_model:
        log.info(
            "Generating a spectral profile using the empirical model with spectral running..."
        )
        empirical_modulation = empirical_spectral_model(
            CHIME_nfreq, CHIME_freq_lo_MHz, CHIME_freq_hi_MHz, spindex, running
        )
        spectral_model = spectral_model * empirical_modulation
    else:
        log.info(
            "No gaussian component or empirical modulation specified, continuing..."
        )

    # Retrieve the sensitivities from the beam model and modulate the frequency
    # spectrum once again. Note a decision is made here as to how exactly to
    # obtain the beam model position: either using ra/dec, using manual x/y, or
    # sampling within the beam width
    using_ra_dec = ra or dec
    using_x_y = beam_x or beam_y
    if using_ra_dec and not sample_beam:
        log.info("Retrieving the sensitivity from the beam model using ra/dec...")
        freqs = np.linspace(CHIME_freq_lo_MHz, CHIME_freq_hi_MHz, CHIME_nfreq)
        beam_model = get_beam_sensitivities_skycoords(
            ra, dec, t_injection, beam_no, freqs
        )
    elif using_x_y and not sample_beam:
        log.info("Retrieving the sensitivity from the beam model using manual x/y...")
        freqs = np.linspace(CHIME_freq_lo_MHz, CHIME_freq_hi_MHz, CHIME_nfreq)
        beam_model = get_beam_sensitivities_beamcoords(beam_x, beam_y, beam_no, freqs)
    elif sample_beam:
        log.info(
            "Retrieving the sensitivity from the beam model randomizing position in the beam width..."
        )
        freqs = np.linspace(CHIME_freq_lo_MHz, CHIME_freq_hi_MHz, CHIME_nfreq)
        beam_model = beam_sampler(beam_no, freqs)
    else:
        log.info(
            "No (ra,dec)/(x,y)/sample_beam given, not applying beam model, continuing..."
        )

    # Apply calibration factor chosen
    # Note there is an L1 prescaling which happens to real data coming
    # into bonsai of 1e-4. This prescaling does not apply to msgpack data,
    # as msgpack assembly happens beforehand. Injections are put into the
    # pipeline after the prescaling is applied. This means that
    # injected data is artificially a factor 1e4 higher than real data. Thus
    # we must account for that in the fluence calibration
    l1_prescaling = 1e-4
    if apply_fluence_pipeline_calibration:
        log.info("Applying latest calibration from the fluence calibration pipeline...")
        cal_fn = cal_files[-1]

        # Load the calibration spectrum of the latest CygA calibration
        # This spectrum is obtained by taking CygA's transit through the 1105
        # beam, subtracting the off-source spectrum (removing sky noise),
        # and then dividing by the FFT part of the beam model to remove spikes
        # Applying this calibration to data in Jy units should turn said data
        # into something with BF units, granted the appropriate beam model
        # correction is applied for the given beam location.
        bf_per_jy_spec = np.load(cal_fn)["calibration_spectrum"]  # BF/Jy
        spectral_model = spectral_model * bf_per_jy_spec * l1_prescaling

    elif apply_calibration_factor:
        log.info("Applying static calibration factor...")

        # Apply the factors which are applied to chime FRB baseband data
        # due to beamforming and calibration. Kiyoshi Masui figured out all
        # of these factors (though a factor of (# good frequencies)^2 is not
        # applied here, as that number has been multiplied into the baseband data),
        # and they can be found in his presentation from a CHIME/FRB general
        # call on 2020-04-03 (just search the date on the CHIME google drive)
        calibration_factor = 1024 ** 2 * 2 * 128 / 32 / 0.806745 / 400  # BF/Jy
        log.info(
            "Input BF s fluence: {}".format(
                pulse_pars["fluence"] * calibration_factor * l1_prescaling
            )
        )
        spectral_model = spectral_model * calibration_factor * l1_prescaling
    else:
        log.info(
            "Not applying any calibration, so injection will be in BF units, continuing..."
        )

    log.info("Creating spectral modulation list for simpulse...")
    pulse_pars["spectral_model"] = spectral_model.tolist()
    pulse_pars["beam_model"] = beam_model.tolist()

    # Check that the spectral model sums to ~16384, which it should if the intrinsic
    # spectrum conserves fluence
    log.info("Sum of the spectral modulation list: {}".format(np.sum(spectral_model)))

    # Get the tcp server address for the given beam_no from frb-master
    # log.info("Retrieving rpc_server address for beam {}...".format(beam_no))
    # frb_master_url = frb_master_base_url + "/v1/parameters/get-beam-info/{}".format(
    #    beam_no
    # )
    # resp = requests.get(frb_master_url)
    # rpc_server = resp.json()["rpc_server"]
    # Use the "heavy" rpc port for data injection
    # if rpc_server.endswith("5555"):
    #    rpc_server = rpc_server.replace("5555", "5556")
    # log.info("rpc_server: {}".format(rpc_server))

    # Make a request to the set of simpulse containers running on the cluster
    # as a part of the injections stack to inject a pulse
    simpulse_url = "http://{}:{}/inject-pulse".format(
        MIMIC_CONFIG["simpulse_host"], MIMIC_CONFIG["simpulse_port"]
    )
    resp = requests.post(simpulse_url, json=pulse_pars)
    log.info("response status: {}".format(resp.status_code))
    if resp.status_code == 200:
        log.info("Injection successful! Inserting to database...")
        # Set frb-master dictionary
        injection_dict = {
            "timeout_sec": pulse_pars["timeout_sec"],
            "injection_time": pulse_pars["injection_time"],
            "timestamp_fpga": pulse_pars["timestamp_fpga_expected"],
            "pulse_width_ms": pulse_pars["pulse_width_ms"],
            "dm": pulse_pars["dm"],
            "bandwidth": 0,
            "beams": [pulse_pars["beam_no"]],
            "fluence": pulse_pars["fluence"],
            "ra": pulse_pars["ra"],
            "dec": pulse_pars["dec"],
            "injection_program": pulse_pars["injection_program"],
            "injection_program_id": pulse_pars["injection_program_id"],
            "extra_injection_parameters": {
                "tau_1_ghz": pulse_pars["tau_1_ghz"],
                "spectral_index": pulse_pars["spindex"],
                "spectral_running": pulse_pars["running"],
                "gaussian_central_freq": pulse_pars["gaussian_central_freq"],
                "gaussian_fwhm": pulse_pars["gaussian_fwhm"],
                "t_expected": pulse_pars["t_expected"],
                "beam_x": pulse_pars["beam_x"],
                "beam_y": pulse_pars["beam_y"],
                "apply_fluence_pipeline_calibration": pulse_pars[
                    "apply_fluence_pipeline_calibration"
                ],
                "apply_calibration_factor": pulse_pars["apply_calibration_factor"],
            },
        }
        # Remove the frb_master_url that's used for the simpulse container
        frb_master_base_url = pulse_pars.pop("frb_master_base_url")
        frb_master_url = "{}/v2/mimic/injection".format(frb_master_base_url)
        log.info("frb_master_url: {}".format(frb_master_url))
        resp = requests.post(frb_master_url, json=injection_dict)
        uuid = resp.json()["uuid"]
        log.info("Inserted injection into the database with uuid {}".format(uuid))
        return json(uuid)
    else:
        log.info("Something went wrong...")
        return json(False)


@app.get("/start-fork/<beam_no:int>")
async def start_fork(request, beam_no):
    assert (
        0 < beam_no < 256
        or 1000 < beam_no < 1256
        or 2000 < beam_no < 2256
        or 3000 < beam_no < 3256
    ), "ERROR: invalid beam_no!"
    log.info("Starting fork for beam {}...".format(beam_no))
    master.API.reauthorize()
    beam_info = master.parameters.get_beam_info(beam_no)
    rpc_server = beam_info["rpc_server"]  # Sender node
    ip_addr = "10.8.210.16"  # Receiver node (currently cfan6)
    port = 3131
    log.debug(
        "Sending request to rpc server {} (sender) ip address {} (receiver) on port {} (receiver)".format(
            rpc_server, ip_addr, port
        )
    )
    servers = {"start-fork-injections": rpc_server}
    client = RpcClient(servers=servers)
    resp = client.start_fork(10000, ip_addr, port)
    log.debug("RpcClient response: {}".format(resp))
    log.info("Started fork for beam {}!")
    return json(True)


@app.get("/stop-fork/<beam_no:int>")
async def stop_fork(request, beam_no):
    assert (
        0 < beam_no < 256
        or 1000 < beam_no < 1256
        or 2000 < beam_no < 2256
        or 3000 < beam_no < 3256
    ), "ERROR: invalid beam_no!"
    log.info("Stopping fork for beam {}...".format(beam_no))
    master.API.reauthorize()
    beam_info = master.parameters.get_beam_info(beam_no)
    rpc_server = beam_info["rpc_server"]  # Sender node
    ip_addr = "10.8.210.16"  # Receiver node (currently cfan6)
    port = 3131
    log.debug(
        "Sending request to rpc server {} (sender) ip address {} (receiver) on port {} (receiver)".format(
            rpc_server, ip_addr, port
        )
    )
    servers = {"stop-fork-injections": rpc_server}
    client = RpcClient(servers=servers)
    resp = client.stop_fork(10000, ip_addr, port)
    log.debug("RpcClient response: {}".format(resp))
    log.info("Stopped fork for beam {}!")
    return json(True)


@app.route("/test-get-variances", methods=["POST"], strict_slashes=True)
@doc.consumes(models.FRBInjections, location="body")
async def get_variances(request):
    log.info("Testing getting variances...")
    test = get_bonsai_variances(8, master)
    return json(test)


# Check the configuration of the application
@app.get("/get-config", strict_slashes=True)
async def get_config(request):
    return json(MIMIC_CONFIG)


# Run the application on the specified host:port URL
if __name__ == "__main__":
    mimic_host = "{}".format(MIMIC_CONFIG["mimic_host"])
    mimic_port = int(MIMIC_CONFIG["mimic_port"])
    app.run(host=mimic_host, port=mimic_port, debug=True)
