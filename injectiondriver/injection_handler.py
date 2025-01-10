import requests
import json
import threading
import copy
import numpy as np
import logging
import h5py

from time import time, sleep
from datetime import datetime as dt, timedelta as td
from pytz import UTC

from injectiondriver.definitions import (
    DEFAULT_INJ_DICT,
    INJ_DATE_FORMAT,
    FRB_DTYPE,
    delay_from_dm,
)


class InjectionHandler(object):
    """
    Works on injecting a list of FRBs into a given beam.
    Allows for getting status updates.
    """

    def __init__(
        self,
        beam_no,
        frbs,  # either numpy array or H5 dataset.
        injection_program_name,
        mimic_url,
        injection_endpoint,
        injection_wait_time,
        injection_future_time,
        dry_run=False,
        dm_spacing=True,
    ):

        self.beam_no = beam_no

        if isinstance(frbs, h5py.Dataset):
            self.dataset = frbs
            self.frbs = self.dataset[()]
        else:
            self.dataset = None
            self.frbs = frbs

        self.injection_program_name = injection_program_name
        self.url = mimic_url
        self.endpoint = injection_endpoint
        self.injection_wait_time = injection_wait_time
        self.injection_future_time = injection_future_time
        self.dry_run = dry_run
        self.dm_spacing = dm_spacing

        self.logger = logging.getLogger(
            name="InjectionHandler_{:04d}".format(self.beam_no)
        )
        self.current_idx = 0

        self.run = True
        self.pause_lock = threading.RLock()
        self.run_thread = threading.Thread(target=self.perform_injections)
        self.run_thread.start()

        def check_mimic_health(self):
        healthcheck_url = f"{self.url}/healthcheck"
        try:
            response = requests.get(healthcheck_url, timeout=5)
            if response.status_code == 200:
                return True
        except requests.RequestException as e:
            self.logger.error(f"Healthcheck failed: {e}")
        return False

    def kill_mimic(self):
        self.logger.warning("Killing mimic.py...")
        # Find and kill the mimic.py process
        try:
            for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
                if 'mimic.py' in proc.info['cmdline']:
                    os.kill(proc.info['pid'], signal.SIGTERM)
                    self.logger.info(f"Killed mimic.py with PID {proc.info['pid']}")
        except Exception as e:
            self.logger.error(f"Error killing mimic.py: {e}")

    def restart_mimic(self):
        self.logger.warning("Restarting mimic.py...")
        # Restart mimic.py
        subprocess.Popen([sys.executable, '/mimic/mimic.py'])
        self.resume_injections()

    def perform_injections(self, n_threads=8):
        """
        Performs a loop of injections
        """
        while self.run and (self.current_idx < len(self.frbs)):

            # Perform healthcheck
            if not self.check_mimic_health():
                self.logger.warning("Mimic healthcheck failed, pausing injections...")
                self.pause_injections()

                self.logger.warning("Mimic healthcheck failed, killing mimic.py...")
                self.kill_mimic()

                self.logger.warning("Mimic healthcheck failed, restarting mimic.py...")
                self.restart_mimic()

                self.logger.warning("Mimic healthcheck failed, resuming injections...")
                self.resume_injections()

            with self.pause_lock:
                if self.frbs[self.current_idx]['to_inject'] and not self.frbs[self.current_idx]['injected']:
                    t0 = time()
                    self.logger.debug('Injecting at Beam no {} Current index {}'.format(self.beam_no, self.current_idx))
                    uuid = self.inject_frb()

                    if uuid is not None:
                        self.frbs[self.current_idx]['injected']=True
                    else:
                        self.logger.warning('UUID was None. Issue in injecting.')

                    self.logger.info("Injection Call Time: {}".format(time()-t0))
                    # Sleep, but account for the time required by the self.inject_frb call.
                    if self.dm_spacing:
                        sleep(max(0,
                                  delay_from_dm(self.frbs[self.current_idx]['dm'])
                                  + self.injection_wait_time - (time()-t0)))
                    else:
                        sleep(max(0, self.injection_wait_time - (time()-t0)))
 
                self.current_idx += 1

        self.logger.info("Finished injecting")
        self.run = False  # if it comes out of the loop after finishing the list


    def inject_frb(self):
        """
        Makes the injection dictionary and injects the current frb
        """

        current_frb = self.frbs[self.current_idx]
        injection_payload = copy.copy(DEFAULT_INJ_DICT)
        injection_payload["injection_program"] = self.injection_program_name
        injection_payload["beam_no"] = int(self.beam_no)
        injection_payload["injection_program_id"] = int(current_frb['injection_program_id'])
        injection_payload["beam_x"] = float(current_frb["beam_x"])
        injection_payload["beam_y"] = float(current_frb["beam_y"])
        injection_payload["dm"] = float(current_frb["dm"])
        injection_payload["tau_1_ghz_ms"] = float(current_frb["tau_1_ghz"])
        injection_payload["pulse_width_ms"] = float(current_frb["pulse_width_ms"])
        injection_payload["fluence_jy_ms"] = float(current_frb["fluence"])
        injection_payload["spindex"] = float(current_frb["spindex"])
        injection_payload["running"] = float(current_frb["running"])
        current_time = UTC.localize(dt.utcnow())
        injection_time = current_time + td(seconds=self.injection_future_time)
        injection_payload["injection_time"] = injection_time.strftime(INJ_DATE_FORMAT)
        # "gaussian_central_freq": 0.0,
        # "gaussian_fwhm": 0.0,

        if not self.dry_run:
            self.logger.debug(
                "Injecting {} with {}".format(
                    self.url + self.endpoint, json.dumps(injection_payload)
                )
            )
            try:
                r = requests.post(self.url + self.endpoint, json=injection_payload, timeout=35)
                # set to 5 seconds longer than the timeout for mimic's internal calls.

                if r.status_code == 200:
                    self.logger.info("Injected event {}".format(self.current_idx))
                    self.frbs[self.current_idx]["injected"] = True

                    try:
                        uuid = r.json()
                        self.logger.info(
                            "Successfully injected event {} with uuid {}".format(
                                self.current_idx, uuid
                            )
                        )
                        
                    except Exception as e:
                        uuid = None
                        self.logger.warning(
                            "Could not JSONDecode (). Got following error: {}".format(e)
                        )
                else:
                    self.logger.warning(
                        "Could not successfully inject. This is the HTTP response I got {} {}".format(
                            r.status_code, r.text
                        )
                    )
                    uuid = None
        
            except Exception as e:
                self.logger.warning(
                    "Could not inject at all! Got exception {}".format(e)
                )
                uuid = None

        else:
            self.logger.info("DRY_RUN: Injected event {}".format(self.current_idx))
            uuid = "dry_run"

        return uuid

    def pause_injections(self):
        self.logger.info("Pausing injections")
        self.pause_lock.acquire(blocking=True)
        self.logger.info("Paused injections")

    def resume_injections(self):
        try:
            self.pause_lock.release()
            self.logger.info("Resumed injections")
        except RuntimeError:
            self.logger.warning("Tried to resume an unlocked pause_lock!")

    def stop_injections(self, blocking):
        self.logger.info("Stopping the thread!")
        self.run = False
        if blocking:
            self.run_thread.join()
            self.logger.info("Stopped thread")

    def update_file(self):
        if self.dataset is not None and len(self.frbs) > 0:
            self.logger.info("Writing updated FRB array to disk")
            self.dataset.write_direct(self.frbs)  # write to h5 file.
            self.dataset.flush()
        else:
            self.logger.info("update_file -- Nothing to update.")

    def get_injection_status(self):

        status_dict = {'n_total':len(self.frbs),
                       'n_injected':np.count_nonzero(self.frbs['injected']),
                       'n_to_be_injected': np.count_nonzero(np.logical_and(self.frbs['to_inject'],
                                                                           np.logical_not(self.frbs['injected']))),
                       'current_index':self.current_idx}

        return status_dict


if __name__ == "__main__":

    import h5py

    logging.basicConfig(
        filename="injection_handler_test_{}.log".format(dt.utcnow()),
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=logging.DEBUG,
    )

    with h5py.File("rack_5_only_injections_two_nodes.h5") as fh:
        frbs = fh["injection_frbs_by_beam"]["1067"]

        logging.info("Starting handler")
        handler = InjectionHandler(
            1064,
            frbs,
            "rack_5_only_injections_two_nodes",
            "http://frb-vsop.chime:8220",
            "/generate-pulse",
            5,
            600,
            False,
        )
        sleep(120)
        logging.info("Stopping handler")
        handler.stop_injections(blocking=True)
        logging.info("Handler stopped")
