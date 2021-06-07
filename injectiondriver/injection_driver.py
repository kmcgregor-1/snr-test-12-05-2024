import requests
import h5py
import signal
import threading
import numpy as np
import logging
from os import path
from datetime import datetime as dt
from time import sleep

from injectiondriver.definitions import DEFAULT_INJ_DICT, INJ_DATE_FORMAT, FRB_DTYPE
from injectiondriver.injection_handler import InjectionHandler

logging.basicConfig(
    filename="injectiondriver_{}.log".format(dt.utcnow().isoformat()),
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.DEBUG,
)


class InjectionDriver(object):
    def __init__(self):
        
        self.logger = logging.getLogger(__name__)
        self.init = False

    def initialize(
        self,
        filepath,
        mimic_url,
        frbmaster_url,
        injection_endpoint,
        beam_start_wait_time,
        beam_stop_wait_time,
        injection_wait_time,
        injection_future_time,
        dry_run=False,
        dm_spacing=True,
    ):

        self.filepath = filepath

        try:
            self.fh = h5py.File(self.filepath, "r+")
            self.logger.info("Opened file {}".format(self.filepath))
        except Exception as e:
            self.logger.error("Could not open file {}. Got error {}. Exiting".format(self.filepath, e))
            self.init=False
            return

        self.filename = path.basename(self.filepath)

        self.num_beams = 4  # fixed for now.

        self.mimic_url = mimic_url
        self.frbmaster_url = frbmaster_url
        self.injection_endpoint = injection_endpoint

        self.beam_start_wait_time = beam_start_wait_time
        self.beam_stop_wait_time = beam_stop_wait_time
        self.injection_wait_time = injection_wait_time
        self.injection_future_time = injection_future_time
        self.dry_run = dry_run
        self.dm_spacing = dm_spacing

        # setup an empty list for InjectionHandlers
        self.injection_handlers = []
        self.current_beam_nos = self.receiver_status()

        # comment out till further testing.
        #self.update_injection_status_from_injectiondb()

        self.injection_beam_order = []
        self.make_random_beam_order()

        self.run_thread = threading.Thread(target=self.run_loop)

        # this is unused.
        #self.update_thread = threading.Thread(target=self.update_loop) 

        self.run = False
        self.pause_lock = threading.RLock()
        self.start_new_injection_handlers = threading.RLock()

        self.init = True
        self.logger.info("Get beam order: {}".format(self.get_beam_order()))
        self.logger.info("Injection beam order: {}".format(self.injection_beam_order))
        self.logger.info("Made to end of InjectionDriver initialization!")

    def start(self):

        try:
            assert self.init
        except AssertionError as e:
            self.logger.error("Need to initialize first!")
            return "Error. InjectionDriver has not been initialized"

        self.logger.info("Starting run thread and update thread")
        self.run = True
        self.run_thread.start()
        #self.update_thread.start()

    def pause(self):

        try:
            assert self.init
        except AssertionError as e:
            self.logger.error("Need to initialize first!")
            return "Error. InjectionDriver has not been initialized"

        self.pause_lock.acquire()
        self.start_new_injection_handlers.acquire()

        # if there are any current injection handlers, pause them
        for ih in self.injection_handlers:
            ih.pause_injections()

        self.logger.info("Paused Injections")

    def resume(self):

        try:
            assert self.init
        except AssertionError as e:
            self.logger.error("Need to initialize first!")
            return "Error. InjectionDriver has not been initialized"

        self.pause_lock.release()
        self.start_new_injection_handlers.release()

        # if there are any current injection handlers resume them
        for ih in self.injection_handlers:
            ih.resume_injections()
        self.logger.info("Resumed Injections")

    def stop(self):

        try:
            assert self.init
        except AssertionError as e:
            self.logger.error("Need to initialize first!")
            return "Error. InjectionDriver has not been initialized"

        self.logger.info("Stopping run thread and update thread")
        self.run = False
        self.start_new_injection_handlers.acquire()

        # if there are any current injection handlers stop them
        for ih in self.injection_handlers:
            ih.stop_injections(blocking=False)

        try:
            self.run_thread.join()
        except Exception as e:
            self.warning("Got exception {} in run_thread.join().".format(e))

        #self.update_thread.join()
        self.fh.close()
        self.init = False
        self.logger.info("Stopped everything")

    def run_loop(self):

        while self.injection_beam_order and self.run:
            # starts with an empty injection handler list
            # no beams are operating.

            # these beams should be currently streaming
            with self.pause_lock:

                self.logger.debug("Current beams = {}".format(self.current_beam_nos))

                num_new_beams = min(self.num_beams, len(self.injection_beam_order))

                new_beam_nos = self.injection_beam_order[0:num_new_beams]
                self.logger.info("Chose new beams {}".format(new_beam_nos))

                start_success = False
                for new_beam_no in new_beam_nos:
                    start_success = self.start_beam(new_beam_no)
                    if start_success:
                        break
                    else:
                        sleep(1)
                if not start_success:
                    self.logger.error(
                        "Forking for beams {} could not be started. Removing them from injection_beam order.".format(
                            new_beam_nos
                        )
                    )
                    # also issue stop commands 
                    for new_beam_no in new_beam_nos:
                        self.stop_beam(new_beam_no)
                    for new_beam_no in new_beam_nos:
                        self.injection_beam_order.remove(new_beam_no)
                    self.logger.info('Continuing to next set of beams.')
                    continue

            self.logger.debug(
                "Waiting {:d} seconds to stop beams".format(self.beam_stop_wait_time)
            )
            sleep(
                self.beam_stop_wait_time
            )  # wait for XX seconds to ensure that the reciever node crashes :)

            if not set(self.current_beam_nos) == set(new_beam_nos):
                # corner case can happen at the beginning.
                # stop old beams
                stop_success = False

                if self.current_beam_nos == []:
                    stop_success = True
                    # nothing to stop

                self.logger.debug("Stopping old beams")
                for beam_no in self.current_beam_nos:
                    stop_success = self.stop_beam(beam_no)
                    if stop_success:
                        break
                    else:
                        sleep(1)
                if not stop_success:
                    self.logger.error(
                        "Sending nodes {} could not be stopped. Human help is needed! Exiting.".format(
                            new_beam_nos
                        )
                    )
                    self.run = False
                    return

            # check what the beam numbers are on the received node
            ntries = 10
            for i in range(ntries):
                received_beams = self.receiver_status()
                self.logger.debug(
                    "Receiver node is getting {} beams".format(received_beams)
                )
                if set(received_beams) == set(new_beam_nos):
                    break
                else:
                    self.logger.warning('Receiver node is not receving correct beams. Waiting ...'.format(received_beams))
                    sleep(20)
                if i==ntries-1:
                    self.logger.error("Reciever node is not receving correct beams despite {} tries. Human help is needed! Exiting.".format(ntries))
                    self.run=False
                    return

            self.logger.debug("Waiting for new beam variances to get to correct level")
            sleep(self.beam_start_wait_time)  # wait for a long time to

            with self.pause_lock:
                with self.start_new_injection_handlers:
                    for new_beam_no in new_beam_nos:
                        self.logger.info(
                            "Adding a new injection handler for beam no {:04d}".format(
                                new_beam_no
                            )
                        )
                        self.add_new_injection_handler(new_beam_no)
                        self.injection_beam_order.remove(
                            new_beam_no
                        )  # remove that beam_no from the list
                    self.current_beam_nos = new_beam_nos

            self.logger.debug("Waiting for all injection handlers to finish injecting")
            self.wait_for_all_injection_handlers()
            self.update_injections_file()
            self.logger.debug("All injection handlers to finish injecting")
            self.logger.debug("Waiting for injection_future_time")
            sleep(self.injection_future_time+10)
            self.injection_handlers = []

        # finished with these injection handlers.
        for beam_no in self.current_beam_nos:
            self.stop_beam(beam_no)

        self.logger.info("Run loop is complete. Exiting")
        return

    def reset_beams(self):
        """
        Stop duplication on all beams
        """
        all_beams = list(range(0, 256))
        all_beams.extend(list(range(1000, 1256)))
        all_beams.extend(list(range(2000, 2256)))
        all_beams.extend(list(range(3000, 3256)))

        for beam in all_beams:
            self.stop_beam(beam)

        return 0

    def start_beam(self, beam_no):
        """
        Start beam duplication for beam_no
        """
        if not self.dry_run:
            self.logger.info("Starting beam {:04d}".format(beam_no))
            try:
                r = requests.get(
                    self.mimic_url + "/start-fork/{:d}".format(beam_no), timeout=15
                )
                if r.status_code == 200:
                    return r.json()
                else:
                    self.logger.warning("Got return code {}".format(r.status_code))
                    return False
            except Exception as e:
                self.logger.warning("Got exception in starting the beam {}".format(e))
                self.logger.warning(
                    "Should be okay as long as other beams were started."
                )
                return False
        else:
            self.logger.debug("DRY_RUN: Fake start_beam {:04d}".format(beam_no))
            return False

    def stop_beam(self, beam_no):
        """
        Stop beam duplication for beam_no
        """
        if not self.dry_run:
            self.logger.info("Stopping beam {:04d}".format(beam_no))
            try:
                r = requests.get(
                    self.mimic_url + "/stop-fork/{:d}".format(beam_no), timeout=15
                )
                if r.status_code == 200:
                    return r.json()
                else:
                    self.logger.warning("Got return code {}".format(r.status_code))
                    return False
            except Exception as e:
                self.logger.warning("Got exception in stopping the beam {}".format(e))
                self.logger.warning(
                    "Should be okay as long as other beams were stopped."
                )
                return False
        else:
            self.logger.debug("DRY_RUN: Fake stop_beam {:04d}".format(beam_no))
            return False

    def update_injection_status_from_injectiondb(self):
        """
        Updates the injected_flags in the injection file from the injection database.
        """
        if self.dry_run:
            self.logger.debug("DRY_RUN: Updating injection_status_from_injectiondb")
            return

        r = requests.get(
            self.frbmaster_url + "/v2/mimic/injection/program/{}".format(self.filename)
        )
        injections = r.json()["injections"]

        self.logger.info("Got {} existing injections".format(len(injections)))

        injection_ids = [inj["injection_program_id"] for inj in injections]
        beams = [inj["beams"][0] for inj in injections]

        for i in range(len(injection_ids)):
            try:
                injection_id = int(injection_ids[i])
                self.update_frb_injection_in_file(beams[i], injection_id)
                self.logger.debug(
                    "Updated FRB {} in beam {}".format(injection_id, beams[i])
                )
            except ValueError:
                self.logger.warning(
                    "Could not convert injection ID {} to int".format(injection_ids[i])
                )

        self.fh.flush()

    def update_frb_injection_in_file(self, beam_no, idx):
        try:
            self.fh["injection_frbs_by_beam"]["{:04d}".format(beam_no)][idx][
                "injected"
            ] = True
        except IndexError as e:
            self.logger.warning(
                "Injection ID {} not found in beam {}. Cannot update injection flag".format(
                    injection_id, beam_no
                )
            )

    def add_new_injection_handler(self, beam_no):
        frbs = self.read_frbs_for_beam(beam_no)
        self.injection_handlers.append(
            InjectionHandler(
                beam_no,
                frbs,
                self.filename,
                self.mimic_url,
                self.injection_endpoint,
                self.injection_wait_time,
                self.injection_future_time,
                self.dry_run,
                self.dm_spacing,
            )
        )
        self.logger.info("Added injection handler for beam {:04d}".format(beam_no))

    def wait_for_all_injection_handlers(self):
        for ih in self.injection_handlers:
            ih.run_thread.join()

    def read_frbs_for_beam(self, beam_no):
        try:
            frbs = self.fh["injection_frbs_by_beam"]["{:04d}".format(beam_no)]
            self.logger.debug("Read {} FRBs for beam {:04d}".format(len(frbs), beam_no))
            self.logger.debug("frb dtype is {}".format(type(frbs)))
        except KeyError as e:
            self.logger.warning("Could not read frbs for beam {:04d}. Got {}".format(beam_no, e))
            return []
        return frbs

    def make_random_beam_order(self):
        """
        Makes a list of randomized beam order for injection.
        We group beams in sets of 4 that are sent to the same node.
        That means that there are 256 beam sets in total.
        
        The beam switching can occur on any one of the 4 beams.
        E.g. if beam 1058 is requested to fork, 1056, 1057, 1058, 1059 are
        all streamed to the receiver node.

        The incoherent beams 0000, 1000, 2000, 3000 go to another node,
        so we don't use the first beam of the set to switch. We will use the
        second beam of the sets to  maintain consistency.

        We also need to ensure that the beams on two networks of the same node are not consecutive.
        That will cause crashes of the sending node. We'll do this by using all the eno1 beams first
        and the eno2 beams next.
        """

        # Choose a random node order
        # TODO! do not include beams 3000--3007
        eno1_beams = np.concatenate(
            [
                np.arange(0, 256, 8),
                1000 + np.arange(0, 256, 8),
                2000 + np.arange(0, 256, 8),
                3000 + np.arange(0, 256, 8),
            ]
        )

        eno1_beams = self.remove_empty_beam_sets(list(eno1_beams))
        np.random.shuffle(eno1_beams)

        eno2_beams = (
            np.concatenate(
                [
                    np.arange(0, 256, 8),
                    1000 + np.arange(0, 256, 8),
                    2000 + np.arange(0, 256, 8),
                    3000 + np.arange(0, 256, 8),
                ]
            )
            + 4
        )  # add 4 get into eno2 beams.
        eno2_beams = self.remove_empty_beam_sets(list(eno2_beams))
        np.random.shuffle(eno2_beams)

        # make sure that the last beam of eno1 is not on the same node as the
        # first beam of eno2.
        if len(eno1_beams)>0 and len(eno2_beams)>0:
            while np.abs(eno2_beams[0] - eno1_beams[-1]) <= 4:
                self.logger.debug(
                    "Shuffling eno2. eno2_beams[0] = {}, eno1_beams[-1] = {}".format(
                        eno2_beams[0], eno1_beams[-1]
                    )
                )
                np.random.shuffle(eno2_beams)
        else:
            self.logger.debug("Length of eno1 beams: {}, Length of eno2 beams: {}".format(len(eno1_beams), len(eno2_beams)))

        full_list = list(np.concatenate([eno1_beams, eno2_beams]))
        self.injection_beam_order = []
        for beam_no in full_list:
            beam_no = int(beam_no)
            self.injection_beam_order.extend(
                [beam_no, beam_no + 1, beam_no + 2, beam_no + 3]
            )
        self.logger.info("Made new beam order")

    def remove_empty_beam_sets(self, node_beam_list):
        """
        Goes through beam_list in sets of self.num_beams and removes any sets where none of the beams have any defined injections in self.fh
        This is meant to work withthe eno1 and eno2 lists in make_random_beam_order.
        Beamlist should have only the first of each 4 beams. 
        """

        node_beams_to_remove = [3000, 3001, 3002, 3003,
                                3208, 3209, 3210, 3211,
                                3212, 3213, 3214, 3215,
                                3248, 3249, 3250, 3251,
                                3252, 3253, 3254, 3255]

        for node_beam_no in node_beam_list:
            empty_beams = 0

            for beam in range(node_beam_no, node_beam_no + 4):
                frbs = self.read_frbs_for_beam(beam)
                if len(frbs) > 0:
                    n_frbs_to_inject = np.count_nonzero(np.logical_and(frbs['to_inject'], np.logical_not(frbs['injected'])))
                else:
                    n_frbs_to_inject = 0

                if n_frbs_to_inject == 0:
                    empty_beams += 1

            if empty_beams == self.num_beams:
                node_beams_to_remove.append(node_beam_no)

        for node_beam_no in node_beams_to_remove:
            try:
                node_beam_list.remove(node_beam_no)
                self.logger.info(
                    "Removed beam no {:04d} and 3 after it since they have no injections".format(
                        node_beam_no
                    )
                )
            except Exception as e:
                self.logger.info("Couldn't remove beam_no {:04d} since it doesn't exist in the list".format(node_beam_no))

        return node_beam_list

    def receiver_status(self):
        """
        Get a status of all the beams that the receiver node is receiving.
        """
        try:
            r = requests.get(self.mimic_url + "/received_beams", timeout=15)
            if r.status_code == 200:
                beams_10k = r.json()
                beams = []
                for beam in beams_10k:
                    beams.append(int(beam) - 10000)
            else:
                self.logger.warning(
                    "Got a bad response from receiver! {}".format(r.status_code)
                )
                beams = []

        except Exception as e:
            self.logger.warning(
                "Got timeout from received_beams. Should be okay unless it happens too often."
            )
            beams = []

        return beams

    def stop_injection_handlers(self):
        self.logger.info("Stopping all injection handlers")
        for ih in self.injection_handlers:
            ih.stop_injections()

    def update_injections_file(self):
        """
        Gets the frbs injected in each injection_handler and sets the injected flag in the file.
        """
        for ih in self.injection_handlers:
            self.logger.debug('Updating the injections file for {}'.format(ih.beam_no))
            ih.update_file()
            
    def get_beam_order(self):
        try:
            assert self.init
        except AssertionError as e:
            self.logger.error("Need to initialize first!")
            return "Error. InjectionDriver has not been initialized"
        return self.injection_beam_order

    def get_injection_status(self):
        """
        Returns the status of the full injection and the individual handlers
        """
        status = {}
        
        # check if pause_lock is locked. -1 == locked --> paused.
        status['paused'] = (self.pause_lock.__str__().find('unlocked') == -1)

        n_frbs, n_to_inject,n_to_be_injected, n_injected = self.calculate_injection_stats()

        status['n_frbs_total'] = n_frbs
        status['n_frbs_to_inject'] = n_to_inject
        status['n_frbs_to_be_injected'] = n_to_be_injected
        status['n_frbs_injected'] = n_injected

        injection_handler_statuses = {}
        for ih in self.injection_handlers:
            injection_handler_statuses[ih.beam_no] = ih.get_injection_status()
        status['injection_handlers'] = injection_handler_statuses
        
        return status

    def calculate_injection_stats(self):
        n_frbs = 0 
        n_to_inject = 0
        n_to_be_injected = 0
        n_injected = 0
        
        for key in self.fh['injection_frbs_by_beam'].keys():
            if self.fh['injection_frbs_by_beam'][key] is not None and\
               len(self.fh['injection_frbs_by_beam'][key]) >0:
                n_frbs+= len(self.fh['injection_frbs_by_beam'][key])
                n_to_inject+= np.count_nonzero(self.fh['injection_frbs_by_beam'][key]['to_inject'])
                n_to_be_injected+= np.count_nonzero(np.logical_and(self.fh['injection_frbs_by_beam'][key]['to_inject'], np.logical_not(self.fh['injection_frbs_by_beam'][key]['injected'])))
                n_injected+= np.count_nonzero(self.fh['injection_frbs_by_beam'][key]['injected']) 

        return n_frbs, n_to_inject, n_to_be_injected, n_injected

if __name__=='__main__':
    injd = InjectionDriver('rack_5_only_injections_sparse_200624.h5', 
                           "http://frb-vsop.chime:8220", 
                           "http://frb-analysis2:8001",
                           "/generate-pulse", 
                           30,  # beam_start_wait_time   s
                           1,  # beam_stop_wait_time    s
                           10,  # injection_wait_time    s
                           30,  # injection_future_time  s
                           False)

    injd.start()
    sleep(3600)
    injd.stop()


if __name__ == "__main__":
    main()
