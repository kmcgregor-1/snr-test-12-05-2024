import requests
import h5py
import signal
import threading
import numpy as np
import logging
from datetime import datetime as dt
from time import sleep

from definitions import DEFAULT_INJ_DICT, INJ_DATE_FORMAT, FRB_DTYPE
from injection_handler import InjectionHandler

logging.basicConfig(filename='injectiondriver_{}.log'.format(dt.utcnow().isoformat()),
                    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
                    level=logging.DEBUG)

class InjectionDriver(object):
    def __init__(self, filename,
                 mimic_url, frbmaster_url, injection_endpoint,
                 beam_start_wait_time, beam_stop_wait_time,
                 injection_wait_time, injection_future_time,
                 dry_run=False):

        self.logger = logging.getLogger(__name__)
        
        self.filename = filename
        self.fh = h5py.File(self.filename, 'r+')
        self.logger.info("Opened file {}".format(self.filename))

        self.num_beams = 4 # fixed for now.
        self.num_active_injection_beams = 0

        self.mimic_url = mimic_url
        self.frbmaster_url = frbmaster_url
        self.injection_endpoint = injection_endpoint

        self.beam_start_wait_time  = beam_start_wait_time 
        self.beam_stop_wait_time   = beam_stop_wait_time  
        self.injection_wait_time   = injection_wait_time  
        self.injection_future_time = injection_future_time
        self.dry_run = dry_run
        
        # setup an empty list for InjectionHandlers
        self.injection_handlers = []
        self.current_beam_nos = []

        self.reset_beams() # clear all beam duplication

        self.update_injection_status_from_injectiondb()
        
        self.injection_beam_order = []
        self.make_random_beam_order()
        
        self.run_thread = threading.Thread(target=self.run_loop)
        self.update_thread = threading.Thread(target=self.update_loop)

        self.run = False
        self.pause_lock = threading.RLock()
        self.start_new_injection_handlers = threading.RLock()

    def start(self):
        self.logger.info('Starting run thread and update thread')
        self.run=True
        self.run_thread.start()
        self.update_thread.start()

    def pause(self):
        self.pause_lock.acquire()
        self.start_new_injection_handlers.acquire()

        # if there are any current injection handlers, pause them
        for ih in self.injection_handlers:
            ih.pause_injections()

        self.logger.info('Paused Injections')

    def resume(self):
        self.pause_lock.release()
        self.start_new_injection_handlers.release()

        # if there are any current injection handlers resume them
        for ih in self.injection_handlers:
            ih.resume_injections()
        self.logger.info('Resumed Injections')

    def stop(self):
        self.logger.info('Stopping run thread and update thread')
        self.run=False
        self.start_new_injection_handlers.acquire()

        # if there are any current injection handlers stop them
        for ih in self.injection_handlers:
            ih.stop_injections(blocking=False)

        self.run_thread.join()
        self.update_thread.join()
        self.logger.info('Stopped everything')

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
            
                for new_beam_no in new_beam_nos:
                    self.start_beam(new_beam_no)

            self.logger.debug("Waiting 10 seconds to stop beams")
            sleep(10) # wait for 10 seconds to ensure that the reciever node crashes :)

            # stop old beams
            self.logger.debug("Stopping old beams")
            for beam_no in self.current_beam_nos:
                self.stop_beam(beam_no)

            self.logger.debug("Waiting for new beam variances to get to correct level")
            sleep(self.beam_start_wait_time) # wait for a long time to 
            
            with self.pause_lock:
                with self.start_new_injection_handlers:
                    for new_beam_no in new_beam_nos:
                        self.logger.info("Adding a new injection handler for beam no {:04d}".format(new_beam_no))
                        self.add_new_injection_handler(new_beam_no)
                        self.injection_beam_order.remove(new_beam_no) # remove that beam_no from the list
                    self.current_beam_nos = new_beam_nos

            self.logger.debug("Waiting for all injection handlers to finish injecting")
            self.wait_for_all_injection_handlers()
            self.logger.debug("All injection handlers to finish injecting")
            self.injection_handlers = []

        # finished with these injection handlers.
        for beam_no in self.current_beam_nos:
            self.stop_beam(beam_no)

        self.logger.info("Run loop is complete. Exiting")
        return

    def update_loop(self):
        return 0
    
    def update_active_injection_beams(self):
        self.num_active_injection_beams = len([1 for ih in self.injection_handlers if ih.run])
        
    def reset_beams(self):
        """
        Stop duplication on all beams
        """
        all_beams = list(range(0,256))
        all_beams.extend(list(range(1000,1256)))
        all_beams.extend(list(range(2000,2256)))
        all_beams.extend(list(range(3000,3256)))

        for beam in all_beams:
            self.stop_beam(beam)
        
        return 0

    def start_beam(self, beam_no):
        """
        Start beam duplication for beam_no
        """
        if not self.dry_run:
            r = requests.post(self.mimic_url+'/start-fork/{:d}'.format(beam_no))
            return r.status_code
        else:
            self.logger.info("DRY_RUN: Fake start_beam {:04d}".format(beam_no))

    def stop_beam(self, beam_no):
        """
        Stop beam duplication for beam_no
        """
        if not self.dry_run:
            r = requests.post(self.mimic_url+'/stop-fork/{:d}'.format(beam_no))
            return r.status_code
        else:
            self.logger.info("DRY_RUN: Fake stop_beam {:04d}".format(beam_no))
    
    def update_injection_status_from_injectiondb(self):
        """
        Updates the injected_flags in the injection file from the injection database.
        """
        if self.dry_run:
            self.logger.info("DRY_RUN: Updating injection_status_from_injectiondb")
            return

        r = requests.get(self.frbmaster_url+'/v2/mimic/injection/program/{}'.format(self.filename))
        injections = r.json()['injections']

        injection_ids = [inj['injection_program_id'] for inj in injections]
        beams = [inj['beams'][0] for inj in injections]

        for i in range(len(injection_ids)):
            try:
                injection_id = int(injection_ids[i])
                self.update_frb_injection_in_file(beams[i], injection_id)
            except ValueError:
                self.logger.warning("Could not convert injection ID {} to int".format(injection_ids[i]))

        self.fh.flush()

    def update_frb_injection_in_file(self, beam_no, idx):
        try:
            self.fh['injection_frbs_by_beam']["{:04d}".format(beam_no)][idx]['injected']=True
        except IndexError as e:
            self.logger.warning('Injection ID {} not found in beam {}. Cannot update injection flag'.format(injection_id, beam_no))

    def add_new_injection_handler(self, beam_no):
        frbs = self.read_frbs_for_beam(beam_no)
        self.injection_handlers.append(\
            InjectionHandler(beam_no, frbs,
                self.filename, self.mimic_url,
                self.injection_endpoint, 
                self.injection_wait_time,
                self.injection_future_time,
                self.dry_run)
                )
        self.logger.info("Added injection handler for beam {:04d}".format(beam_no))

    def wait_for_all_injection_handlers(self):
        for ih in self.injection_handlers:
            ih.run_thread.join()

    def read_frbs_for_beam(self, beam_no):
        try:
            frbs = self.fh['injection_frbs_by_beam']["{:04d}".format(beam_no)] 
            self.logger.debug("Read {} FRBs for beam {:04d}".format(len(frbs), beam_no))
        except KeyError as e:
            self.warning("Could not read frbs for beam {:04d}. Got {}".format(beam_no, e))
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
        eno1_beams = np.concatenate(
            [np.arange(0,256,8),
             1000+np.arange(0,256,8),
             2000+np.arange(0,256,8),
             3000+np.arange(0,256,8)])

        eno1_beams = self.remove_empty_beam_sets(list(eno1_beams))
        np.random.shuffle(eno1_beams)
        
        eno2_beams = np.concatenate(
            [np.arange(0,256,8),
             1000+np.arange(0,256,8),
             2000+np.arange(0,256,8),
             3000+np.arange(0,256,8)]) + 4 # add 4 get into eno2 beams.
        eno2_beams = self.remove_empty_beam_sets(list(eno2_beams))
        np.random.shuffle(eno2_beams)

        # make sure that the last beam of eno1 is not on the same node as the 
        # first beam of eno2.
        while(np.abs(eno2_beams[0] - eno1_beams[-1]) <= 4):
            self.logger.debug('Shuffling eno2. eno2_beams[0] = {}, eno1_beams[-1] = {}'.format(eno2_beams[0],eno1_beams[-1]))
            np.random.shuffle(eno2_beams)
        
        full_list = list(np.concatenate([eno1_beams, eno2_beams]))
        self.injection_beam_order = []
        for beam_no in full_list:
            self.injection_beam_order.extend([beam_no, beam_no+1, beam_no+2, beam_no+3])
        self.logger.info("Made new beam order")
    
    def remove_empty_beam_sets(self, node_beam_list):
        """
        Goes through beam_list in sets of self.num_beams and removes any sets where none of the beams have any defined injections in self.fh
        This is meant to work withthe eno1 and eno2 lists in make_random_beam_order.
        Beamlist should have only the first of each 4 beams. 
        """

        node_beams_to_remove=[]

        for node_beam_no in node_beam_list:
            empty_beams = 0

            for beam in range(node_beam_no,node_beam_no+4):
                if len(self.read_frbs_for_beam(beam))==0:
                    empty_beams+=1

            if empty_beams == self.num_beams:
                node_beams_to_remove.append(node_beam_no)

        for node_beam_no in node_beams_to_remove:
            node_beam_list.remove(node_beam_no)
            self.logger.info('Removed beam no {:04d} and 3 after it since they have no injections'.format(node_beam_no))

        return node_beam_list

    def receiver_status(self):
        """
        Get a status of all the beams that the receiver node is receiving.
        """
        return 0

    def stop_injection_handlers(self):
        self.logger.info("Stopping all injection handlers")
        for ih in self.injection_handlers:
            ih.stop_injections()
        

if __name__=='__main__':
    injd = InjectionDriver('rack_5_only_injections_sparse.h5', 
                           "http://frb-vsop:8220/", 
                           "http://frb-vsop:8001/",
                           "/generate-pulse", 
                           1,  # beam_start_wait_time   s
                           1,  # beam_stop_wait_time    s
                           1,  # injection_wait_time    s
                           1,  # injection_future_time  s
                           True)

    injd.start()
    sleep(90)
    injd.pause()
    sleep(30)
    injd.resume()
    sleep(60)
    injd.stop()
