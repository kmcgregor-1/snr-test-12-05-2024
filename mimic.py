#!/usr/bin/env python
# -*- coding: utf-8 -*-

# Logging
import logging

# For making interfacing with frb-master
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

# Utilities for mimic API
from mimic_utils import get_bonsai_variances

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
    "http://{}:{}".format(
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

####################
# HELPER FUNCTIONS #
####################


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
    frame0_ctime = get_frame0_time()
    fpga0_expected = timestamp2fpga(t_expected_np, frame0_ctime)
    pulse_pars["timestamp_fpga_expected"] = fpga0_expected

    # Set the frb master url for use in the simpulse container
    pulse_pars["frb_master_base_url"] = frb_master_base_url
    log.info("pulse_pars: {}".format(pulse_pars))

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
            "snr": pulse_pars["snr"],
            "fluence": pulse_pars["fluence"],
            "ra": pulse_pars["ra"],
            "dec": pulse_pars["dec"],
            "injection_program": pulse_pars["injection_program"],
            "injection_program_id": pulse_pars["injection_program_id"],
            "extra_injection_parameters": {
                "tau_1_ghz": pulse_pars["tau_1_ghz"],
                "spindex": pulse_pars["spindex"],
                "running": pulse_pars["running"],
                "gaussian_central_freq": pulse_pars["gaussian_central_freq"],
                "gaussian_fwhm": pulse_pars["gaussian_fwhm"],
                "t_expected": pulse_pars["t_expected"],
            },
        }
        # Remove the frb_master_url that's used for the simpulse container
        frb_master_base_url = pulse_pars.pop("frb_master_base_url")
        frb_master_url = "{}/v1/mimic/injection".format(frb_master_base_url)
        log.info("frb_master_url: {}".format(frb_master_url))
        resp = requests.post(frb_master_url, json=injection_dict)
        uuid = resp.json()["uuid"]
        log.info("Inserted injection into the database with uuid {}".format(uuid))
        return json(uuid)
    else:
        log.info("Something went wrong...")
        return json(False)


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
