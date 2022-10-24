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

from definitions import (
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
        #beam_no,
        frbs,  # either numpy array or H5 dataset.
        injection_program_name,
        mimic_url,
        injection_endpoint,
        injection_wait_time,
        injection_future_time,
        dry_run=False,
        dm_spacing=True,
    ):

        #self.beam_no = beam_no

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
            name="InjectionHandler"
        )
        self.current_idx = 0
         
        self.run = True
        self.perform_injections()
        #self.pause_lock = threading.RLock()
        #self.run_thread = threading.Thread(target=self.perform_injections)
        #self.run_thread.start()

    def perform_injections(self):
        """
        Performs a loop of injections
        """

        while self.run and (self.current_idx < len(self.frbs['beams'])):

            #with self.pause_lock:
                if self.frbs['to_inject'][self.current_idx] and not self.frbs['injected'][self.current_idx]:
                #if self.current_idx < 10 : 
                    print(self.current_idx)
                    self.beam_no = self.frbs['beams'][self.current_idx]
                    t0 = time()
                    self.logger.debug('Injecting at Beam no {} Current index {}'.format(self.beam_no, self.current_idx))
                    uuid = self.inject_frb()

                    if uuid is not None:
                        self.frbs['injected'][self.current_idx]=True
                    else:
                        self.logger.warning('UUID was None. Issue in injecting.')

                    self.logger.info("Injection Call Time: {}".format(time()-t0))
                    # Sleep, but account for the time required by the self.inject_frb call.
                    if self.dm_spacing:
                        sleep(max(0,
                                  delay_from_dm(self.frbs['dm'][self.current_idx])
                                  + self.injection_wait_time - (time()-t0)))
                    else:
                        sleep(max(0, self.injection_wait_time - (time()-t0)))
 
                self.current_idx += 1
        print(self.current_idx)
        self.logger.info("Finished injecting")
        self.run = False  # if it comes out of the loop after finishing the list


    def inject_frb(self):
        """
        Makes the injection dictionary and injects the current frb
        """
        #current_frb = self.frbs[self.current_idx]
        injection_payload = copy.copy(DEFAULT_INJ_DICT)
        injection_payload["injection_program"] = self.injection_program_name
        injection_payload["beam_no"] = int(self.beam_no)
        #injection_payload["injection_program_id"] = int(current_frb['injection_program_id'])
        injection_payload["beam_x"] = float(self.frbs["beam_x"][self.current_idx])
        injection_payload["beam_y"] = float(self.frbs["beam_y"][self.current_idx])
        injection_payload["beams"] = float(self.frbs["beams"][self.current_idx])
        injection_payload["dm"] = float(self.frbs["dm"][self.current_idx])
        injection_payload["tau_1_ghz_ms"] = float(self.frbs["tau_1_ghz_ms"][self.current_idx])
        injection_payload["pulse_width_ms"] = float(self.frbs["pulse_width_ms"][self.current_idx])
        injection_payload["fluence_jy_ms"] = 100*float(self.frbs["fluence_jy_ms"][self.current_idx])
        #injection_payload["spindex"] = float(self.frbs["spindex"][self.current_idx])
        #injection_payload["running"] = float(self.frbs["running"][self.current_idx])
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
                    self.frbs["injected"][self.current_idx] = True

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
            #self.run_thread.join()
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
    '''
    frbs = [{
  "timeout_sec": 600,
  "injection_program": "catalog2_nondup_test_4",
  "injection_program_id": "catalog2_nondup_test_4",
  "ra": 0,
  "dec": 0,
  "beam_x": 0.0,
  "beam_y": 0.0,
  "beam_no": 1064,
  "dm": 400.0,
  "tau_1_ghz_ms": 0.0,
  "pulse_width_ms": 3.0,
  "fluence_jy_ms": 0.01,
  "spindex": 0,
  "running": 0,
  "injection_time": "",
  "gaussian_central_freq": 0,
  "gaussian_fwhm": 0,
  "plot": False,
  "apply_fluence_pipeline_calibration": False,
  "apply_beam_model": False,
  "use_ra_dec": False,
  "use_manual_xy": False,
  "apply_calibration_factor": True,
  "sample_beam": False,
  "use_empirical_spectral_model": False,
  "use_gaussian_spectral_model": False,
  "duplicated_beams": False
}]
'''
    with h5py.File("cat_1_80k_data_testing_mimic_2.h5") as fh:
    #    frbs = fh['frb']
    #for i in range(10):    
        logging.info("Starting handler")
        #frbs[0]["fluence_jy_ms"] = np.random.randint(10,41)
        print(fh['beams'].size)
        handler = InjectionHandler(
            fh,
            "Injection_test_after_restart",
            "http://localhost:8220",
            "/generate-pulse",
            5,
            1,
            False,
        )
        sleep(1)
        logging.info("Stopping handler")
        handler.stop_injections(blocking=True)
        logging.info("Handler stopped")
        
