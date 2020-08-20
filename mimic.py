#!/usr/bin/env python
# -*- coding: utf-8 -*-

# Logging
import logging

# For interfacing with frb-master/simpulse container
import requests

# Environment variables
from os import environ, path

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

# RpcClient import
from ch_frb_l1.rpc_client import RpcClient

# Utilities for mimic API
from mimic_utils import *

# The injection driver for use in the API
from injectiondriver.injection_driver import InjectionDriver
#global injd

# Logging Config
LOGGING_CONFIG = {}
logging_format = "[%(asctime)s] %(process)d-%(levelname)s "
logging_format += "%(module)s::%(funcName)s():l%(lineno)d: "
logging_format += "%(message)s"

# Configure Logging
logging.basicConfig(filename="mimic.log", format=logging_format, level=logging.DEBUG)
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
    "hdf5_file_location": environ.get(
        "HDF5_FILE_LOCATION", default="/frb-archiver/injection_hdf5_files"
    ),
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

# CHIME constants
CHIME_freq_hi_MHz = 800.1953125
CHIME_freq_lo_MHz = 400.1953125
CHIME_nfreq = 16384
CHIME_nt = 1024


###################
# ASYNC FUNCTIONS #
###################


async def async_post(url, json_dict=None, timeout=30):
    """
    An asynchronous function to send a request to the simpulse container
    or frb-master, await a response, and allow the application in the meantime
    to send more requests.

    INPUT:
    ------

    url : str
        The destination url used to make the request
    json : dict
        The dictionary for the post to either the simpulse container or frb-master
    timeout : float
        Timeout in seconds for the request.
    OUTPUT: 
    ------- 
    
    resp : response object
        The API response from the request
    """
    response = requests.post(url, json=json_dict, timeout=timeout)
    return response


#####################
# MIMIC APPLICATION #
#####################


# Listener to ensure everything is properly set up for mimic to work before
# the server process begins
@app.listener("before_server_start")
async def setup(app, loop):
    app.injd = InjectionDriver()
    app.injd.logger.debug("Successfully created InjectionDriver")

@app.listener("after_server_start")
async def notify_server_started(app, loop):
    log.info("Mimic server successfully started")


# Route for generating a pulse
@app.route("/generate-pulse", methods=["POST"], strict_slashes=True)
@doc.summary(
    "Generate an array of intensities to inject into the CHIME/FRB datastream using simpulse"
)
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
    pulse_width_ms = pulse_pars["pulse_width_ms"]
    fluence_jy_ms = pulse_pars["fluence_jy_ms"]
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
    apply_calibration_factor = pulse_pars["apply_calibration_factor"]
    apply_beam_model = pulse_pars["apply_beam_model"]
    use_ra_dec = pulse_pars["use_ra_dec"]
    use_manual_xy = pulse_pars["use_manual_xy"]
    use_empirical_spectral_model = pulse_pars["use_empirical_spectral_model"]
    use_gaussian_spectral_model = pulse_pars["use_gaussian_spectral_model"]

    # If gaussian parameters are given, and not using the empirical model
    if use_gaussian_spectral_model and not use_empirical_spectral_model:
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
    elif use_empirical_spectral_model:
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

    # Base condition: should the beam model be applied?
    if apply_beam_model:
        # Secondary conditions: will we be using ra/dec to apply the beam model,
        # manual x/y, sampling the beam width, or defaulting to beam centre?
        if use_ra_dec and not sample_beam:
            log.info("Retrieving the sensitivity from the beam model using ra/dec...")
            freqs = np.linspace(CHIME_freq_lo_MHz, CHIME_freq_hi_MHz, CHIME_nfreq)
            beam_model = get_beam_sensitivities_skycoords(
                ra, dec, t_injection, beam_no, freqs
            )
        elif not use_ra_dec and not sample_beam:
            log.info(
                "Retrieving the sensitivity from the beam model using manual x/y..."
            )
            freqs = np.linspace(CHIME_freq_lo_MHz, CHIME_freq_hi_MHz, CHIME_nfreq)
            if not use_manual_xy:
                beam_x, beam_y = get_beam_centre(beam_no)
            beam_model = get_beam_sensitivities_beamcoords(
                beam_x, beam_y, beam_no, freqs
            )
        elif sample_beam:
            log.info(
                "Retrieving the sensitivity from the beam model randomizing position in the beam width..."
            )
            freqs = np.linspace(CHIME_freq_lo_MHz, CHIME_freq_hi_MHz, CHIME_nfreq)
            beam_model = beam_sampler(beam_no, freqs)
    else:
        log.info("apply_beam_model = False, not applying beam model, continuing...")

    # Apply calibration factor chosen
    # Note there is an L1 prescaling which happens to real data coming
    # into bonsai of 1e-4. This prescaling does not apply to msgpack data,
    # as msgpack assembly happens beforehand. Injections are put into the
    # pipeline after the prescaling is applied. This means that
    # injected data is artificially a factor 1e4 higher than real data. Thus
    # we must account for that in the fluence calibration
    l1_prescaling = 1e-4
    if apply_calibration_factor:
        log.info("Applying static calibration factor...")

        # Apply the factors which are applied to chime FRB baseband data
        # due to beamforming and calibration. Kiyoshi Masui figured out all
        # of these factors (though a factor of (# good frequencies)^2 is not
        # applied here, as that number has been multiplied into the baseband data),
        # and they can be found in his presentation from a CHIME/FRB general
        # call on 2020-04-03 (just search the date on the CHIME google drive)
        calibration_factor = (
            (1024.0 ** 2.0)
            * 2.0
            * 128.0
            * (1.0 / 32.0)
            * (1.0 / 0.806745)
            * (1.0 / 400.0)
        )  # BF/Jy
        log.info(
            "Input BF ms fluence: {}".format(
                fluence_jy_ms * calibration_factor * l1_prescaling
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
    # spectrum conserves fluence. Also check mean beam model sensitivity.
    should_be_16384 = np.sum(spectral_model) / (calibration_factor * l1_prescaling)
    log.info(
        "Sum of the spectral modulation list divided by calibration factors (should be 16384): {}".format(
            should_be_16384
        )
    )
    log.info("Band averaged beam model sensitivity: {}".format(np.mean(beam_model)))

    # Use the radiometer equation to determine what the SNR for the given fluence
    # and width should be
    if not use_ra_dec:
        ra, dec = get_beam_centre_skycoords(beam_no, t_injection)

    # Note the radiometer equation here uses a rough estimate for the gain,
    # scales the sky temperature to 600 MHz, and is scaled by the mean of
    # the beam model sensitivities
    band_averaged_sensitivity = np.mean(beam_model)
    pulse_pars["snr_radiometer"] = (
        fluence_to_snr_radiometer(fluence_jy_ms, pulse_width_ms, ra, dec)
        * band_averaged_sensitivity
    )

    # Keep a helpful extra parameter of band averaged beam model sensitivity
    pulse_pars["band_averaged_sensitivity"] = band_averaged_sensitivity

    # Make a request to the set of simpulse containers running on the cluster
    # as a part of the injections stack to inject a pulse
    simpulse_url = "http://{}:{}/inject-pulse".format(
        MIMIC_CONFIG["simpulse_host"], MIMIC_CONFIG["simpulse_port"]
    )

    try:
        resp_simpulse = await async_post(simpulse_url, json_dict=pulse_pars)
        log.info("response status: {}".format(resp_simpulse.status_code))
    
        if resp_simpulse.status_code == 200:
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
                "fluence_jy_ms": pulse_pars["fluence_jy_ms"],
                "ra": pulse_pars["ra"],
                "dec": pulse_pars["dec"],
                "injection_program": pulse_pars["injection_program"],
                "injection_program_id": pulse_pars["injection_program_id"],
                "extra_injection_parameters": {
                    "tau_1_ghz_ms": pulse_pars["tau_1_ghz_ms"],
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
                    "use_ra_dec": pulse_pars["use_ra_dec"],
                    "use_manual_xy": pulse_pars["use_manual_xy"],
                    "sample_beam": pulse_pars["sample_beam"],
                    "apply_beam_model": pulse_pars["apply_beam_model"],
                    "use_empirical_spectral_model": pulse_pars[
                        "use_empirical_spectral_model"
                    ],
                    "use_gaussian_spectral_model": pulse_pars[
                        "use_gaussian_spectral_model"
                    ],
                    "snr_radiometer": pulse_pars["snr_radiometer"],
                    "band_averaged_sensitivity": pulse_pars["band_averaged_sensitivity"],
                },
            }
            # Remove the frb_master_url that's used for the simpulse container
            frb_master_base_url = pulse_pars.pop("frb_master_base_url")
            frb_master_url = "{}/v2/mimic/injection".format(frb_master_base_url)
            log.debug("frb_master_url: {}".format(frb_master_url))
            log.debug("Got response {}".format(resp_simpulse.text))

            try:
                resp_frbmaster = await async_post(frb_master_url, json_dict=injection_dict)
                log.debug('Got FRB Master response: {}'.format(resp_frbmaster.text))
                
                uuid = resp_frbmaster.json()["uuid"]
                log.info("Inserted injection into the database with uuid {}".format(uuid))
                return json(uuid)
                    
            except Exception as e:
                log.error("Injected FRB through simpulse but could not send to frb-master. Injection parameters: {}\nStatus code {}\nText{}".format(injection_dict, resp_frbmaster.status_code, resp_frbmaster.text))
                raise ServerError("Injected FRB through simpulse but could not send to frb-master. Injection parameters: {}\nStatus code {}\nText{}".format(injection_dict, resp_frbmaster.status_code, resp_frbmaster.text), status_code=500)
        else:
            log.error("Got simpulse response {} {}".format(resp_simpulse.status_code, resp_simpulse.text))
            raise ServerError("Got error in simpulse response {} {}".format(resp_simpulse.status_code, resp_simpulse.text), status_code=500)

    except Exception as e:
        log.error("Could not inject {} {}".format(pulse_pars["injection_program"], pulse_pars["injection_program_id"]))
        raise ServerError("Could not inject to simpulse", status_code=500)

@app.route("/driver/initialize", methods=["POST"], strict_slashes=True)
@doc.summary(
    "Initializes the injection driver, which will read an injections hdf5 file and, when started, systematically go through all the injections in said file."
)
@doc.consumes(models.DriverPars, location="body")
async def initialize_driver(app, request):
    try:
        log.info("Loading in parameters from driver initialization request...")
        driver_pars = request.json
        hdf5_file_path = path.join(
            MIMIC_CONFIG["hdf5_file_location"], driver_pars["filename"]
        )
        log.info("Driver pars: {}".format(driver_pars))

        if not path.exists(hdf5_file_path):
            log.info(
                "Trying to find hdf5 file for injection driver at {}, but file doesn't exist!".format(
                    hdf5_file_path
                )
            )
            return_status = False
            return json(return_status)

        mimic_url = "http://{}:{}".format(
            MIMIC_CONFIG["mimic_host"], MIMIC_CONFIG["mimic_port"]
        )
        frbm_url = "http://{}:{}".format(
            MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]
        )
        injection_endpoint = "/generate-pulse"
        
        log.info("Initializing the injection driver...")
        app.injd.initialize(
            hdf5_file_path,
            mimic_url,
            frbm_url,
            injection_endpoint,
            driver_pars["beam_start_wait_time_s"],
            driver_pars["beam_stop_wait_time_s"],
            driver_pars["injection_wait_time_s"],
            driver_pars["injection_future_time_s"],
            driver_pars["dry_run"],
        )

        if app.injd.init:
            log.info("Successfully initialized injection driver instance!")
            return_status = True
        else:
            log.info("Could not successfully initialize!")
            return_status = False

        return json(return_status)
    except Exception as e:
        log.warning("Got exception {} when initializing injection driver...".format(e))
        return_status = False
        return json(return_status)


@app.route("/driver/start", methods=["POST"], strict_slashes=True)
@doc.summary("Starts the injection driver, assumed to be already initialized.")
async def start_driver(request):
    try:
        log.info("Starting the injection driver...")
        request.app.injd.start()
        log.info("Injection driver successfully started!")
        return_status = True
        return json(return_status)
    except Exception as e:
        log.warning("Got exception {} when starting injection driver...".format(e))
        return_status = False
        return json(return_status)


@app.route("/driver/stop", methods=["POST"], strict_slashes=True)
@doc.summary("Stops the injection driver, assumed to be already initialized.")
async def stop_driver(request):
    try:
        log.info("Stopping the injection driver...")
        request.app.injd.stop()
        log.info("Injection driver successfully stopped!")
        return_status = True
        return json(return_status)
    except Exception as e:
        log.warning("Got exception {} when stopping injection driver...".format(e))
        return_status = False
        return json(return_status)


@app.route("/driver/pause", methods=["POST"], strict_slashes=True)
@doc.summary("Stops the injection driver, assumed to be already initialized.")
async def pause_driver(request):
    try:
        log.info("Pausing the injection driver...")
        request.app.injd.pause()
        log.info("Injection driver successfully paused!")
        return_status = True
        return json(return_status)
    except Exception as e:
        log.warning("Got exception {} when pausing injection driver...".format(e))
        return_status = False
        return json(return_status)


@app.route("/driver/resume", methods=["POST"], strict_slashes=True)
@doc.summary(
    "Resumes the injection driver, assumed to be already initialized and paused."
)
async def resume_driver(request):
    try:
        log.info("Resuming the injection driver...")
        request.app.injd.resume()
        log.info("Injection driver successfully resumed!")
        return_status = True
        return json(return_status)
    except Exception as e:
        log.warning("Got exception {} when resuming injection driver...".format(e))
        return_status = False
        return json(return_status)


@app.route("/driver/current_beams", methods=["GET"], strict_slashes=True)
@doc.summary("Gets the current beams the injection driver is injecting into.")
async def get_driver_current_beams(request):
    try:
        log.info("Requesting current injection beams from driver...")
        return json(request.app.injd.current_beam_nos)
    except Exception as e:
        log.warning(
            "Got exception {} when retrieving injection driver beams...".format(e)
        )
        return_status = False
        return json(return_status)


@app.route("/driver/beam_order", methods=["GET"], strict_slashes=True)
@doc.summary("Gets the future order of beams for injection.")
async def get_driver_beam_order(app, request):
    try:
        log.info("Requesting future injection beams from driver...")
        log.info("driver init: {}".format(app.init))
        beam_order = app.injd.injection_beam_order
        return json(beam_order)
    except Exception as e:
        log.warning(
            "Got exception {} when retreiving injection beam order".format(e)
        )
        return_status = False
        return json(return_status)

# @app.route("/driver/beam_order", methods=["GET"], strict_slashes=True)
# @doc.summary("Gets the future order of beams for injection.")
# async def get_driver_beam_order(request):
#     #try:
#     log.info("Requesting future injection beams from driver...")
#     beam_order = request.app.injd.get_beam_order()
#     return json(beam_order)
#     #except Exception as e:
#     #    log.warning(
#     #        "Got exception {} when retreiving injection beam order".format(e)
#     #    )
#     #    return_status = False
#     #    return json(return_status)


@app.route("/driver/injection_status", methods=["GET"], strict_slashes=True)
@doc.summary("Gets the status of injections.")
async def get_driver_injection_status(request):
    try:
        log.info("Requesting status update from driver...")
        beam_order = request.app.injd.get_injection_status()
        return json(beam_order)
    except Exception as e:
        log.warning(
            "Got exception {} when retreiving injection status".format(e)
        )
        return_status = False
        return json(return_status)


@app.get("/start-fork/<beam_no:int>")
@doc.summary(
    "Starts a fork of intensity data to the receiver node for a given beam number."
)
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
    resp = client.start_fork(
        10000, ip_addr, port, timeout=10 * 1000
    )  # RpcClient timeout is in ms
    log.info("RpcClient response: {}".format(resp))
    if resp[0] is None:
        log.warning("Got response None for starting beam {}".format(beam_no))
        return_status = False
    else:
        try:
            resp_str = resp[0].decode("UTF-8")
            if resp_str == "":
                log.info("Started fork for beam {}!".format(beam_no))
                return_status = True
            else:
                log.info(
                    "Got resp_str = {} for starting beam {}".format(resp_str, beam_no)
                )
                return_status = False
        except Exception as e:
            log.warning(
                "Got exception {} and return status {} for starting beam {}".format(
                    e, resp[0], beam_no
                )
            )
            return_status = False

    return json(return_status)


@app.get("/stop-fork/<beam_no:int>")
@doc.summary(
    "Stops a fork of intensity data to the receiver node for a given beam number."
)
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
    resp = client.stop_fork(
        10000, ip_addr, port, timeout=10 * 1000
    )  # RpcClient timeout is in ms.
    log.info("RpcClient response: {}".format(resp))
    if resp[0] is None:
        log.warning("Got response None for stopping beam {}".format(beam_no))
        return_status = False

    else:
        try:
            resp_str = resp[0].decode("UTF-8")
            if resp_str == "":
                log.info("Stopped fork for beam {}!".format(beam_no))
                return_status = True
            else:
                log.info(
                    "Got resp_str = {} for stopping beam {}".format(resp_str, beam_no)
                )
                return_status = False
        except Exception as e:
            log.warning(
                "Got exception {} and return status {} for stopping beam {}".format(
                    e, resp[0], beam_no
                )
            )
            return_status = False

    return json(return_status)


@app.get("/received_beams")
@doc.summary("Retrieves the currently forked beams from the receiver node.")
async def received_beams(request):
    ip_addr = "10.8.210.16"  # Receiver node (currently cfan6)
    port = 3131
    servers = {"receiver_node": "tcp://10.8.210.16:5555"}  # cfan6
    client = RpcClient(servers=servers)
    resp = client.get_statistics()[0]
    log.debug("RpcClient response: {}".format(resp))

    # first two entries are for the cpu process stats
    # index 2 onwards refers to the beams.
    received_beams = [x[b"beam_id"] for x in resp[2:]]

    return json(received_beams)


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
    app.run(host=mimic_host, port=mimic_port, debug=True, workers=5)
