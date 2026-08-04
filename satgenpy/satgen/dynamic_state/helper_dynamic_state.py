# The MIT License (MIT)
#
# Copyright (c) 2020 ETH Zurich
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

from satgen.isls import *
from satgen.ground_stations import *
from satgen.tles import *
from satgen.interfaces import *
from .generate_dynamic_state import generate_dynamic_state_at
import os
import math
import tempfile
from multiprocessing import get_context


def worker(args):

    # Extract arguments
    (
        worker_id,
        output_generated_data_dir,
        output_dynamic_state_dir,
        name,
        start_ns,
        stop_ns,
        time_step_ns,
        max_gsl_length_m,
        max_isl_length_m,
        dynamic_state_algorithm,
        print_logs,
        satellite_only
     ) = args

    # Load inputs inside the worker process. This avoids pickling Skyfield and
    # NetworkX-heavy objects and gives each process independent mutable state.
    input_dir = output_generated_data_dir + "/" + name
    ground_stations = read_ground_stations_extended(input_dir + "/ground_stations.txt")
    tles = read_tles(input_dir + "/tles.txt")
    satellites = tles["satellites"]
    list_isls = read_isls(input_dir + "/isls.txt", len(satellites))
    list_gsl_interfaces_info = read_gsl_interfaces_info(
        input_dir + "/gsl_interfaces_info.txt",
        len(satellites),
        len(ground_stations)
    )
    epoch = tles["epoch"]

    prev_output = None
    if start_ns > 0:
        with tempfile.TemporaryDirectory(prefix="satgenpy-warmup-") as warmup_dir:
            prev_output = generate_dynamic_state_at(
                warmup_dir,
                epoch,
                start_ns - time_step_ns,
                satellites,
                ground_stations,
                list_isls,
                list_gsl_interfaces_info,
                max_gsl_length_m,
                max_isl_length_m,
                dynamic_state_algorithm,
                None,
                print_logs,
                satellite_only
            )

    total_iterations = max(1, int(math.ceil(float(stop_ns - start_ns) / float(time_step_ns))))
    progress_interval = max(1, int(math.floor(total_iterations) / 10.0))

    for i, time_since_epoch_ns in enumerate(range(start_ns, stop_ns, time_step_ns)):
        if not print_logs and i % progress_interval == 0:
            print("Process %d: calculating for T=%d (time step granularity is still %d ms)" % (
                worker_id, time_since_epoch_ns, time_step_ns / 1000000
            ))

        prev_output = generate_dynamic_state_at(
            output_dynamic_state_dir,
            epoch,
            time_since_epoch_ns,
            satellites,
            ground_stations,
            list_isls,
            list_gsl_interfaces_info,
            max_gsl_length_m,
            max_isl_length_m,
            dynamic_state_algorithm,
            prev_output,
            print_logs,
            satellite_only
        )

def help_dynamic_state(
        output_generated_data_dir, num_threads, name, time_step_ms, duration_s,
        max_gsl_length_m, max_isl_length_m, dynamic_state_algorithm, print_logs, satellite_only,
        is_infocom_test=False,
):

    # Directory
    output_dynamic_state_dir = output_generated_data_dir + "/" + name + "/dynamic_state_" + str(time_step_ms) \
                               + "ms_for_" + str(duration_s) + "s"

    # Use the fixed output directory name for infocom-test
    if is_infocom_test:
        output_dynamic_state_dir = output_generated_data_dir + "/" + name + "/dynamic_state_infocom_test"

    if not os.path.isdir(output_dynamic_state_dir):
        os.makedirs(output_dynamic_state_dir)

    # In nanoseconds
    simulation_end_time_ns = duration_s * 1000 * 1000 * 1000
    time_step_ns = time_step_ms * 1000 * 1000

    time_steps = list(range(0, simulation_end_time_ns, time_step_ns))
    if len(time_steps) == 0:
        raise ValueError("No dynamic-state timesteps to generate")

    worker_count = min(max(1, num_threads), len(time_steps))
    calculations_per_worker = int(math.floor(float(len(time_steps)) / float(worker_count)))
    workers_with_one_more = len(time_steps) % worker_count

    # Prepare arguments
    current_index = 0
    list_args = []
    for i in range(worker_count):

        # How many time steps to calculate for
        num_time_steps = calculations_per_worker
        if i < workers_with_one_more:
            num_time_steps += 1

        start_ns = time_steps[current_index]
        stop_ns = time_steps[current_index + num_time_steps - 1] + time_step_ns

        # Print goal
        print("Process %d does interval [%.2f ms, %.2f ms]" % (
            i,
            start_ns / 1e6,
            stop_ns / 1e6
        ))

        list_args.append((
            i,
            output_generated_data_dir,
            output_dynamic_state_dir,
            name,
            start_ns,
            stop_ns,
            time_step_ns,
            max_gsl_length_m,
            max_isl_length_m,
            dynamic_state_algorithm,
            print_logs,
            satellite_only
        ))

        current_index += num_time_steps

    # Run in parallel
    if worker_count == 1:
        worker(list_args[0])
    else:
        context = get_context("fork" if os.name != "nt" else "spawn")
        with context.Pool(worker_count) as pool:
            pool.map(worker, list_args)
