#!/usr/bin/env python3

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


EARTH_RADIUS_M = 6378135.0
DEFAULT_GROUND_STATION = "0,Default-GS,0.0,0.0,0.0\n"
DEFAULT_DYNAMIC_STATE_ALGORITHM = "algorithm_free_one_only_over_isls"


@dataclass(frozen=True)
class Constellation:
    base_name: str
    nice_name: str
    eccentricity: float
    arg_of_perigee_degree: float
    phase_diff: bool
    mean_motion_rev_per_day: float
    altitude_m: float
    max_gsl_length_m: float
    max_isl_length_m: float
    num_orbits: int
    num_sats_per_orbit: int
    inclination_degree: float


def max_isl_length_m(altitude_m: float) -> float:
    return 2 * math.sqrt((EARTH_RADIUS_M + altitude_m) ** 2 - (EARTH_RADIUS_M + 80000) ** 2)


def build_constellations() -> dict[str, Constellation]:
    starlink_altitude_m = 550000.0
    starlink_cone_radius_m = 940700.0
    kuiper_altitude_m = 630000.0
    kuiper_cone_radius_m = kuiper_altitude_m / math.tan(math.radians(30.0))

    return {
        "kuiper": Constellation(
            base_name="kuiper_630",
            nice_name="Kuiper-630",
            eccentricity=0.0000001,
            arg_of_perigee_degree=0.0,
            phase_diff=True,
            mean_motion_rev_per_day=14.80,
            altitude_m=kuiper_altitude_m,
            max_gsl_length_m=math.sqrt(kuiper_cone_radius_m**2 + kuiper_altitude_m**2),
            max_isl_length_m=max_isl_length_m(kuiper_altitude_m),
            num_orbits=34,
            num_sats_per_orbit=34,
            inclination_degree=51.9,
        ),
        "starlink": Constellation(
            base_name="starlink_550",
            nice_name="Starlink-550",
            eccentricity=0.0000001,
            arg_of_perigee_degree=0.0,
            phase_diff=True,
            mean_motion_rev_per_day=15.19,
            altitude_m=starlink_altitude_m,
            max_gsl_length_m=math.sqrt(starlink_cone_radius_m**2 + starlink_altitude_m**2),
            max_isl_length_m=max_isl_length_m(starlink_altitude_m),
            num_orbits=72,
            num_sats_per_orbit=22,
            inclination_degree=53.0,
        ),
    }


CONSTELLATIONS = build_constellations()
CELESTRAK_GROUPS = {
    "kuiper": "KUIPER",
    "starlink": "STARLINK",
}


def add_satgenpy_to_path() -> None:
    repo_dir = Path(__file__).resolve().parent
    sys.path.insert(0, str(repo_dir / "satgenpy"))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate a focused distributed-ml-ns3 Hypatia run directory."
    )
    parser.add_argument(
        "--constellation",
        choices=sorted(CONSTELLATIONS.keys()),
        default="kuiper",
        help="Built-in constellation defaults. Default: kuiper.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        help="Run directory to create. Default: hypatia_runs/<generated-name>.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Remove the output directory first if it already exists.",
    )
    parser.add_argument(
        "--duration-s",
        type=int,
        default=1,
        help=(
            "Duration for generated dynamic state and the ns-3 safety stop. "
            "It must cover the expected workload runtime. Default: 1."
        ),
    )
    parser.add_argument(
        "--time-step-ms",
        type=int,
        default=1000,
        help="Forwarding-state update granularity. Default: 1000.",
    )
    parser.add_argument(
        "--threads",
        type=int,
        default=os.cpu_count() or 1,
        help="Worker processes for satgenpy dynamic-state generation. Default: all CPUs.",
    )
    parser.add_argument(
        "--tle-source",
        choices=["synthetic", "celestrak", "file"],
        default="synthetic",
        help="TLE source. Synthetic is default because it preserves plus-grid ordering.",
    )
    parser.add_argument(
        "--tle-file",
        type=Path,
        help="Input TLE file for --tle-source=file. May be raw 3-line TLE or Hypatia tles.txt.",
    )
    parser.add_argument(
        "--celestrak-group",
        help="CelesTrak GP group name. Default comes from --constellation.",
    )
    parser.add_argument(
        "--max-satellites",
        type=int,
        help="Limit satellites for CelesTrak/raw TLE input.",
    )
    parser.add_argument(
        "--orbits",
        type=int,
        help="Override synthetic orbit count.",
    )
    parser.add_argument(
        "--sats-per-orbit",
        type=int,
        help="Override synthetic satellites per orbit.",
    )
    parser.add_argument(
        "--isls",
        choices=["plus-grid", "none"],
        default="plus-grid",
        help="ISL topology to generate when --isls-file is not set. Default: plus-grid.",
    )
    parser.add_argument(
        "--isls-file",
        type=Path,
        help="Copy this ISL file instead of generating one.",
    )
    parser.add_argument(
        "--ground-stations-basic",
        type=Path,
        help="Input ground_stations.basic.txt. Default: one placeholder ground station.",
    )
    parser.add_argument("--simulation-seed", type=int, default=123456789)
    parser.add_argument("--isl-rate-mbps", type=float, default=10000.0)
    parser.add_argument("--gsl-rate-mbps", type=float, default=10000.0)
    parser.add_argument("--isl-queue-pkts", type=int, default=100000)
    parser.add_argument("--gsl-queue-pkts", type=int, default=100000)
    parser.add_argument("--tcp-socket-type", default="TcpNewReno")
    parser.add_argument(
        "--force-static",
        action="store_true",
        help="Use satellite positions at the first TLE epoch and do not update dynamic state.",
    )
    parser.add_argument(
        "--enable-isl-utilization-tracking",
        action="store_true",
    )
    parser.add_argument(
        "--isl-utilization-interval-ns",
        type=int,
        help="Required only when utilization tracking is enabled. Default: update interval.",
    )
    parser.add_argument(
        "--print-satgen-logs",
        action="store_true",
        help="Enable verbose satgenpy forwarding-state logs.",
    )
    return parser.parse_args()


def require_positive(value: int, name: str) -> None:
    if value <= 0:
        raise ValueError(f"{name} must be positive")


def ensure_output_dir(path: Path, force: bool) -> None:
    if path.exists():
        if not force:
            raise FileExistsError(f"{path} already exists; pass --force to replace it")
        shutil.rmtree(path)
    path.mkdir(parents=True)


def sanitize_tle_name(name: str, fallback: str) -> str:
    safe = "_".join(name.strip().split())
    return safe or fallback


def grouped_tle_records(lines: Iterable[str]) -> list[tuple[str, str, str]]:
    clean = [line.rstrip("\n") for line in lines if line.strip()]
    records = []
    i = 0
    while i < len(clean):
        if clean[i].startswith("1 ") and i + 1 < len(clean) and clean[i + 1].startswith("2 "):
            records.append((f"SAT-{len(records)}", clean[i], clean[i + 1]))
            i += 2
        elif (
            i + 2 < len(clean)
            and clean[i + 1].startswith("1 ")
            and clean[i + 2].startswith("2 ")
        ):
            records.append((clean[i], clean[i + 1], clean[i + 2]))
            i += 3
        else:
            preview = clean[i][:80]
            raise ValueError(f"Could not parse TLE record starting with: {preview}")
    return records


def write_records_as_hypatia_tles(
    output_file: Path,
    records: list[tuple[str, str, str]],
    max_satellites: int | None,
) -> tuple[int, int, int]:
    if max_satellites is not None:
        records = records[:max_satellites]
    if not records:
        raise ValueError("No TLE records found")

    with output_file.open("w", encoding="utf-8") as tle_out:
        tle_out.write(f"1 {len(records)}\n")
        for sid, (name, line1, line2) in enumerate(records):
            tle_out.write(f"{sanitize_tle_name(name, f'SAT-{sid}')} {sid}\n")
            tle_out.write(line1 + "\n")
            tle_out.write(line2 + "\n")

    return 1, len(records), len(records)


def write_tles_from_file(
    output_file: Path,
    input_file: Path,
    max_satellites: int | None,
) -> tuple[int, int, int]:
    lines = input_file.read_text(encoding="utf-8").splitlines()
    if lines and len(lines[0].split()) == 2 and all(part.isdigit() for part in lines[0].split()):
        n_orbits, sats_per_orbit = [int(part) for part in lines[0].split()]
        total = n_orbits * sats_per_orbit
        if max_satellites is not None and max_satellites != total:
            records = grouped_tle_records(lines[1:])
            return write_records_as_hypatia_tles(output_file, records, max_satellites)
        shutil.copyfile(input_file, output_file)
        return n_orbits, sats_per_orbit, total

    records = grouped_tle_records(lines)
    return write_records_as_hypatia_tles(output_file, records, max_satellites)


def celestrak_url(group: str) -> str:
    query = urllib.parse.urlencode({"GROUP": group.upper(), "FORMAT": "TLE"})
    return f"https://celestrak.org/NORAD/elements/gp.php?{query}"


def write_tles_from_celestrak(
    output_file: Path,
    group: str,
    max_satellites: int | None,
) -> tuple[int, int, int, str]:
    url = celestrak_url(group)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "distributed-ml-ns3-hypatia-config/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            text = response.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"CelesTrak request failed with HTTP {exc.code}: {url}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"CelesTrak request failed: {url}") from exc

    records = grouped_tle_records(text.splitlines())
    n_orbits, sats_per_orbit, total = write_records_as_hypatia_tles(
        output_file, records, max_satellites
    )
    return n_orbits, sats_per_orbit, total, url


def write_ground_stations(satgen, network_dir: Path, ground_stations_basic: Path | None) -> None:
    basic_file = network_dir / "ground_stations.basic.txt"
    extended_file = network_dir / "ground_stations.txt"
    if ground_stations_basic is None:
        basic_file.write_text(DEFAULT_GROUND_STATION, encoding="utf-8")
    else:
        shutil.copyfile(ground_stations_basic, basic_file)
    satgen.extend_ground_stations(str(basic_file), str(extended_file))


def write_synthetic_tles(
    satgen,
    output_file: Path,
    constellation: Constellation,
    num_orbits: int,
    sats_per_orbit: int,
) -> int:
    satgen.generate_tles_from_scratch_manual(
        str(output_file),
        constellation.nice_name,
        num_orbits,
        sats_per_orbit,
        constellation.phase_diff,
        constellation.inclination_degree,
        constellation.eccentricity,
        constellation.arg_of_perigee_degree,
        constellation.mean_motion_rev_per_day,
    )
    return num_orbits * sats_per_orbit


def write_isls(
    satgen,
    output_file: Path,
    isls_file: Path | None,
    isls_mode: str,
    n_orbits: int,
    sats_per_orbit: int,
) -> None:
    if isls_file is not None:
        shutil.copyfile(isls_file, output_file)
        return
    if isls_mode == "none":
        satgen.generate_empty_isls(str(output_file))
        return
    if n_orbits < 3 or sats_per_orbit < 3:
        raise ValueError("plus-grid ISLs require at least 3 orbits and 3 satellites per orbit")
    satgen.generate_plus_grid_isls(str(output_file), n_orbits, sats_per_orbit, isl_shift=0)


def write_config(
    run_dir: Path,
    duration_s: int,
    time_step_ms: int,
    args: argparse.Namespace,
) -> None:
    dynamic_state_dir = f"satellite_network/dynamic_state_{time_step_ms}ms_for_{duration_s}s"
    update_interval_ns = time_step_ms * 1000 * 1000
    utilization_interval_ns = args.isl_utilization_interval_ns or update_interval_ns

    lines = [
        f"simulation_end_time_ns={duration_s * 1000 * 1000 * 1000}",
        f"simulation_seed={args.simulation_seed}",
        "enable_distributed=false",
        'satellite_network_dir="satellite_network"',
        f'satellite_network_routes_dir="{dynamic_state_dir}"',
        f"dynamic_state_update_interval_ns={update_interval_ns}",
        f"satellite_network_force_static={'true' if args.force_static else 'false'}",
        f"isl_data_rate_megabit_per_s={args.isl_rate_mbps:g}",
        f"gsl_data_rate_megabit_per_s={args.gsl_rate_mbps:g}",
        f"isl_max_queue_size_pkts={args.isl_queue_pkts}",
        f"gsl_max_queue_size_pkts={args.gsl_queue_pkts}",
        "enable_satellite_trace_file_logging=false",
        f"enable_isl_utilization_tracking={'true' if args.enable_isl_utilization_tracking else 'false'}",
    ]
    if args.enable_isl_utilization_tracking:
        lines.append(f"isl_utilization_tracking_interval_ns={utilization_interval_ns}")
    lines.append(f"tcp_socket_type={args.tcp_socket_type}")
    (run_dir / "config_ns3.properties").write_text("\n".join(lines) + "\n", encoding="utf-8")


def validate_dynamic_state(run_dir: Path, duration_s: int, time_step_ms: int) -> None:
    dynamic_state_dir = (
        run_dir / "satellite_network" / f"dynamic_state_{time_step_ms}ms_for_{duration_s}s"
    )
    simulation_end_time_ns = duration_s * 1000 * 1000 * 1000
    time_step_ns = time_step_ms * 1000 * 1000
    missing = []

    for time_since_epoch_ns in range(0, simulation_end_time_ns, time_step_ns):
        for prefix in ("fstate", "gsl_if_bandwidth"):
            path = dynamic_state_dir / f"{prefix}_{time_since_epoch_ns}.txt"
            if not path.exists():
                missing.append(path)

    if missing:
        preview = "\n".join(str(path) for path in missing[:20])
        remaining = "" if len(missing) <= 20 else f"\n... and {len(missing) - 20} more"
        raise RuntimeError(
            "satgenpy dynamic-state generation did not produce every expected file:\n"
            f"{preview}{remaining}"
        )


def main() -> int:
    args = parse_args()
    require_positive(args.duration_s, "--duration-s")
    require_positive(args.time_step_ms, "--time-step-ms")
    require_positive(args.threads, "--threads")
    require_positive(args.isl_rate_mbps, "--isl-rate-mbps")
    require_positive(args.gsl_rate_mbps, "--gsl-rate-mbps")
    require_positive(args.isl_queue_pkts, "--isl-queue-pkts")
    require_positive(args.gsl_queue_pkts, "--gsl-queue-pkts")
    if args.max_satellites is not None:
        require_positive(args.max_satellites, "--max-satellites")
    if args.isl_utilization_interval_ns is not None:
        require_positive(
            args.isl_utilization_interval_ns,
            "--isl-utilization-interval-ns",
        )

    constellation = CONSTELLATIONS[args.constellation]
    n_orbits = args.orbits if args.orbits is not None else constellation.num_orbits
    sats_per_orbit = (
        args.sats_per_orbit
        if args.sats_per_orbit is not None
        else constellation.num_sats_per_orbit
    )
    require_positive(n_orbits, "--orbits")
    require_positive(sats_per_orbit, "--sats-per-orbit")

    default_run_name = (
        f"{constellation.base_name}_{args.tle_source}_{args.isls}_"
        f"{args.time_step_ms}ms_for_{args.duration_s}s"
    )
    run_dir = args.output_dir or (Path(__file__).resolve().parent / "hypatia_runs" / default_run_name)
    run_dir = run_dir.resolve()
    network_dir = run_dir / "satellite_network"

    if args.tle_source == "file" and args.tle_file is None:
        raise ValueError("--tle-file is required with --tle-source=file")

    if (
        args.tle_source in {"celestrak", "file"}
        and args.isls == "plus-grid"
        and args.isls_file is None
    ):
        raise ValueError(
            "plus-grid ISLs over live/raw TLE ordering are not physically meaningful. "
            "Use --isls-file with a real topology or --isls none."
        )

    add_satgenpy_to_path()
    import satgen  # pylint: disable=import-error,import-outside-toplevel

    ensure_output_dir(run_dir, args.force)
    network_dir.mkdir()

    write_ground_stations(satgen, network_dir, args.ground_stations_basic)

    celestrak_source_url = None
    if args.tle_source == "synthetic":
        total_satellites = write_synthetic_tles(
            satgen, network_dir / "tles.txt", constellation, n_orbits, sats_per_orbit
        )
    elif args.tle_source == "file":
        n_orbits, sats_per_orbit, total_satellites = write_tles_from_file(
            network_dir / "tles.txt", args.tle_file, args.max_satellites
        )
    else:
        group = args.celestrak_group or CELESTRAK_GROUPS[args.constellation]
        n_orbits, sats_per_orbit, total_satellites, celestrak_source_url = write_tles_from_celestrak(
            network_dir / "tles.txt", group, args.max_satellites
        )

    write_isls(
        satgen,
        network_dir / "isls.txt",
        args.isls_file,
        args.isls,
        n_orbits,
        sats_per_orbit,
    )

    satgen.generate_description(
        str(network_dir / "description.txt"),
        constellation.max_gsl_length_m,
        constellation.max_isl_length_m,
    )

    ground_stations = satgen.read_ground_stations_extended(str(network_dir / "ground_stations.txt"))
    satgen.generate_simple_gsl_interfaces_info(
        str(network_dir / "gsl_interfaces_info.txt"),
        total_satellites,
        len(ground_stations),
        1,
        1,
        1,
        1,
    )

    satgen.help_dynamic_state(
        str(run_dir),
        args.threads,
        "satellite_network",
        args.time_step_ms,
        args.duration_s,
        constellation.max_gsl_length_m,
        constellation.max_isl_length_m,
        DEFAULT_DYNAMIC_STATE_ALGORITHM,
        args.print_satgen_logs,
        True,
    )
    validate_dynamic_state(run_dir, args.duration_s, args.time_step_ms)

    write_config(run_dir, args.duration_s, args.time_step_ms, args)

    manifest = {
        "constellation": args.constellation,
        "tle_source": args.tle_source,
        "celestrak_url": celestrak_source_url,
        "satellites": total_satellites,
        "orbits": n_orbits,
        "sats_per_orbit": sats_per_orbit,
        "duration_s": args.duration_s,
        "time_step_ms": args.time_step_ms,
        "dynamic_state_algorithm": DEFAULT_DYNAMIC_STATE_ALGORITHM,
        "satellite_only_forwarding": True,
        "run_dir": str(run_dir),
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(f"Generated Hypatia run directory: {run_dir}")
    print(f"Config: {run_dir / 'config_ns3.properties'}")
    print(f"Satellite network: {network_dir}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
