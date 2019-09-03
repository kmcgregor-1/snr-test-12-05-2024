#!/usr/bin/env python
# -*- coding: utf-8 -*-

# Logging
import logging

# For making interfacing with frb-master
import requests

# Environment variables
from os import environ

# API imports
from sanic import Sanic
from sanic_openapi import swagger_blueprint, doc
from sanic.response import json, file_stream, stream
from sanic.exceptions import ServerError

# Asynchronous processing
import asyncio

# Unique ids to track jobs/injections
import uuid

# Import data models
from models import models

# CHIME/FRB API
from chime_frb_api import distributor, frb_master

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
    "frb_master_host": environ.get("FRB_MASTER_HOST", default="0.0.0.0"),
    "frb_master_port": environ.get("FRB_MASTER_PORT", default="8001"),
    "distributor_host": environ.get("DISTRIBUTOR_HOST", default="0.0.0.0"),
    "distributor_port": environ.get("DISTRIBUTOR_PORT", default="8002"),
}


# Listener to ensure everything is properly set up for mimic to work before
# the server process begins
@app.listener("before_server_start")
async def setup(app, loop):
    # Use the distributor functionality of the CHIME/FRB API to access the
    # distributor
    log.debug(
        "distributor_url: {}".format(
            "http://{}:{}".format(
                MIMIC_CONFIG["distributor_host"], MIMIC_CONFIG["distributor_port"]
            )
        )
    )
    dist = distributor.Distributor(
        base_url="http://{}:{}".format(
            MIMIC_CONFIG["distributor_host"], MIMIC_CONFIG["distributor_port"]
        )
    )
    # Check if there is currently a mimic distributor running. If not, make one
    distributors = dist.get_status()
    if not "mimic" in distributors:
        payload = {"distributor": "mimic"}
        dist.create_distributor(distributor_name="mimic", cleanup=True)


@app.listener("after_server_start")
async def notify_server_started(app, loop):
    log.info("Mimic server successfully started")


# Route for generating a pulse
@app.route("/generate-pulse", methods=["POST"], strict_slashes=True)
@doc.summary("Generate an array of intensities using simpulse")
@doc.consumes(models.FRBInjections, location="body")
async def generate_pulse(request):
    log.info("Beginning generate-pulse routine...")
    # Unpack requested arguments
    pulse_pars = request.json
    log.info("pulse_pars: {}".format(pulse_pars))
    # Setup the commands and arguments necessary for spawning the simpulse
    # container
    image_name = "chimefrb/simpulse:latest"
    command = "python"
    arguments = ["-u", "/simpulse/generate_pulse.py", "run"]
    click_options = list(pulse_pars.keys())
    click_args = list(pulse_pars.values())
    log.info("click_options: {}".format(click_options))
    log.info("click_args: {}".format(click_args))
    for opt, arg in zip(click_options, click_args):
        arguments.append("--{}".format(opt)),
        arguments.append(arg)
    log.info(arguments)
    # Spawn simpulse job to generate an array on the cluster
    log.info(
        "frb_master_url: {}".format(
            "http://{}:{}".format(
                MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]
            )
        )
    )
    frbm = frb_master.FRBMaster(
        base_url="http://{}:{}".format(
            MIMIC_CONFIG["frb_master_host"], MIMIC_CONFIG["frb_master_port"]
        )
    )
    await frbm.swarm.spawn_job(
        image_name=image_name,
        command=command,
        arguments=arguments,
        job_name="simpulse-{}".format(unique_id),
    )
    return json(pulse_pars)


@app.get("/get-config", strict_slashes=True)
async def get_config(request):
    return json(MIMIC_CONFIG)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8003, debug=True)
