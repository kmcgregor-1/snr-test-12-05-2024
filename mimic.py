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
from datetime import datetime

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
    "mimic_port": environ.get("MIMIC_PORT", default="8003"),
    "simpulse_host": environ.get("SIMPULSE_HOST", default="0.0.0.0"),
    "simpulse_port": environ.get("SIMPULSE_PORT", default="8004"),
    "frb_master_host": environ.get("FRB_MASTER_HOST", default="0.0.0.0"),
    "frb_master_port": environ.get("FRB_MASTER_PORT", default="8001"),
}

master = frb_master.FRBMaster("http://{}:{}".format(MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]))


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

    frame0_ctime : np array of np.datetime64
        The GPS time at frame 0, given as a us precision datetime in a numpy array
    """
    resp = requests.get(url)
    tinfo = resp.json()
    frame0_time = np.array(tinfo["frame0_ctime"] * 1e6, dtype="int").astype("<M8[us]")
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
    
    # Determine the fpga frame number for the injection
    t_injection = pulse_pars["t_injection"]
    date_format = "%Y-%m-%dT%H:%M:%S.%fZ"
    t_injection = np.datetime64(datetime.strptime(t_injection, date_format), "us") 
    frame0_ctime = get_frame0_time()
    fpga0 = timestamp2fpga(t_injection, frame0_ctime)
    pulse_pars["fpga0"] = fpga0
    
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
        # Remove the frb_master_url that's used for the simpulse container
        frb_master_base_url = pulse_pars.pop("frb_master_base_url")
        frb_master_url = "{}/v1/mimic/injection".format(
            frb_master_base_url
        )
        payload = {"injection_parameters": pulse_pars}
        log.info("frb_master_url: {}".format(frb_master_url))
        resp = requests.post(frb_master_url, json=payload)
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
