import h5py
import numpy as np
import click

from definitions import FRB_DTYPE


@click.command()
@click.argument("filename")
@click.argument("num_injections", type=click.INT)
@click.option("--min_beam", type=click.INT, default=-1)
@click.option("--max_beam", type=click.INT, default=-1)
def make_fake_file(filename, num_injections, min_beam, max_beam):
    """ 
    """
    fh = h5py.File(filename, "w")

    fh.create_group("injection_frbs_by_beam")

    # add FRBs by beam

    if min_beam and max_beam < 0:
        data = make_fake_frbs(num_injections)
    elif min_beam < max_beam and min_beam > 0:
        data = make_fake_frbs(num_injections, min_beam, max_beam)

    all_beams = np.concatenate(
        [
            np.arange(256),
            1000 + np.arange(256),
            2000 + np.arange(256),
            3000 + np.arange(256),
        ]
    ).astype(int)
    for beam_no in all_beams:
        filt = np.where(data["beam_no"] == beam_no)
        fh["injection_frbs_by_beam"].create_dataset(
            "{:04d}".format(beam_no), data=data[filt]
        )
        fh.flush()
    fh.close()


def make_fake_frbs(num_frbs, min_beam=None, max_beam=None):
    data = np.zeros((num_frbs,), dtype=FRB_DTYPE)

    data["injected"] = False
    data["injection_program_id"] = np.arange(num_frbs).astype(int)

    if min_beam is None:
        data["beam_no"] = (
            np.random.randint(0, 4, size=num_frbs) * 1000
            + np.random.randint(0, 256, size=num_frbs)
        ).astype(int)
    else:
        data["beam_no"] = np.random.randint(min_beam, max_beam, size=num_frbs)

    data["beam_x"] = (
        -0.4
        + 0.4 * data["beam_no"] % 1000
        + np.random.uniform(-0.2, 0.2, size=num_frbs)
    )
    data["beam_y"] = ((data["beam_no"] % 1000) / 128 - 1) * 60 + np.random.uniform(
        -0.2, 0.2, size=num_frbs
    )
    data["dm"] = np.random.uniform(30, 1000, size=num_frbs)
    data["tau_1_ghz"] = np.random.uniform(0, 1, size=num_frbs)
    data["pulse_width_ms"] = np.random.uniform(0.01, 10, size=num_frbs)
    data["fluence"] = np.random.uniform(20, 50, size=num_frbs)
    data["spindex"] = np.random.uniform(-1, 1, size=num_frbs)
    data["running"] = 0

    data["to_inject"] = data["fluence"] > 1

    return data


if __name__ == "__main__":
    make_fake_file()
