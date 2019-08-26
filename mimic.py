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
from sanic.response import json
from sanic.exceptions import ServerError

# Asynchronous processing
import asyncio

# Unique ids to track jobs/injections
import uuid

# Import data models
from models import models

# Logging Config
LOGGING_CONFIG = {}
logging_format = "[%(asctime)s] %(process)d-%(levelname)s "
logging_format += "%(module)s::%(funcName)s():l%(lineno)d: "
logging_format += "%(message)s"

logging.basicConfig(format=logging_format, level=logging.INFO)
log = logging.getLogger()

# Create the mimic app
app = Sanic("mimic",log_config=LOGGING_CONFIG)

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

# Worker functions

async def spawn_job(
    request,
    image_name,
    run_arg,
    job_name,
    command="python",
    click_options=None,
    click_args=None,
    mount_archiver=True
):
    """
    A function for convenience in spawning jobs on the analysis cluster.
    
    Parameters
    ----------
        image_name : str
        Name of the docker image to use for spawning job

        run_arg : str
        The argument that comes after "python" on the command line: i.e.,
        the script to be run

        job_name : str
        The name of the job on the analysis cluster

        command : str, opt
        The command for the docker container to run.
        Defaults to "python"

        click_options : list, opt
        The list of click options to use if the script allows them.
        Defaults to None

        click_args : list, opt
        The list of arguments for the the corresponding click option.
        Must be the same length as click_options.
        Defaults to None

        mount_archiver : bool, opt
        Whether to mount the archiver at /frb-archiver in the docker container.
        Defaults to True
    
        

    Returns
    -------

    """
    log.info("Spawning job {} on analysis cluster".format(job_name))
    try:
        # Set the url for spawn jobs
        url = MIMIC_CONFIG["frb_master_host"] + \
            ":" + MIMIC_CONFIG["frb_master_port"] + \
            "/v1/swarm/spawn-job"
        
        # Set the basic arguments for spawning the job. This is 
        # just running the (probably python script) run_arg
        arguments = ["-u", run_arg, "run"]
        
        # Add any click arguments
        assert len(click_options) == len(click_args),\
            "Click options and args not same length! Aborting."
        log.debug("Spawn job arguments: {}".format(arguments))
        for option, arg in zip(click_options, click_args):
            arguments.append(option)
            arguments.append(arg)
        payload = {
            "image_name": image_name,
            "command": [command],
            "arguments": arguments,
            "job_name": job_name,
            "mount_archiver": mount_archiver,
            "swarm_network": True,
        }

        # Make a request to the API to spawn job
        response = requests.post(url, json=payload)
        response.raise_for_status()
        log.debug("Spawn job response code: {}".format(response.json()))
    except Exception as e:
        raise ServerError(e)

# Route for generating a pulse
@app.route("/generate-pulse", methods=["POST"], strict_slashes=True)
@doc.summary("Generate an array of intensities using simpulse")
@doc.consumes(models.FRBInjections, location="body")
async def get_intensity(request):
    # Unpack requested arguments
    pulse_pars = request.json
    image_name = "chimefrb/simpulse:latest"
    # TODO: make these request args?
    run_arg = "generate_pulse.py"
    job_name = "test-simpulse"
    click_options = pulse_pars.keys()
    click_args = pulse_pars.values()
    log.debug("click_options: {}".format(click_option))
    log.debug("click_args: {}".format(click_args))
    # Spawn simpulse job to generate an array on the cluster
    spawn_job(
        request,
        image_name,
        run_arg,
        job_name,
        click_options,
        click_args
    )
    return json(pulse_parameters)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8003)
