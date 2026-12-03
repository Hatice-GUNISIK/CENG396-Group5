"""Entry point: python3 -m app

Examples
--------
    python3 -m app
    python3 -m app --control off --amplitude 14
    python3 -m app --waveform square --frequency 0.4
    python3 -m app --waveform chirp --fault marker-loss --fault imu-dropout
    python3 -m app --replay examples/cv_mock.jsonl --speed 0.5
    python3 -m app --config my-config.json
"""

from __future__ import annotations

import argparse
import sys

from .config import AppConfig, ConfigError
from .server import DashboardServer


def build_config(args) -> AppConfig:
    config = AppConfig.load(args.config) if args.config else AppConfig()
    if args.host:
        config.host = args.host
    if args.port:
        config.port = args.port
    if args.trial_root:
        config.trial_root = args.trial_root
    if args.records_root:
        config.records_root = args.records_root
    if args.replay:
        config.source_mode = "replay"
        config.replay_path = args.replay
        config.replay_speed = args.speed
        config.replay_recorded_origin = args.recorded_origin
    if args.live:
        config.source_mode = "live"
    for key in ("m1", "m2", "m3"):
        endpoint = getattr(args, key)
        if endpoint:
            host, _, port = endpoint.rpartition(":")
            if not host or not port.isdigit():
                raise ConfigError(f"--{key} expects HOST:PORT, got {endpoint!r}")
            config.live_producers[key] = {"host": host, "port": int(port), "enabled": True}
    if args.control:
        config.simulated_control_on = args.control == "on"
    if args.amplitude is not None:
        config.simulated_base_amplitude_mm = args.amplitude
    if args.frequency is not None:
        config.simulated_frequency_hz = args.frequency
    if args.waveform:
        config.simulated_waveform = args.waveform
    for fault in args.fault or ():
        setattr(config, "fault_" + fault.replace("-", "_"), True)
    return config.validate()


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="app", description=__doc__)
    parser.add_argument("--config", help="JSON configuration file")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--trial-root", default=None, help="where trial folders are written")
    parser.add_argument("--records-root", default=None,
                        help="where OFF/ON records are kept (default: records/ next to app/)")
    parser.add_argument("--replay", default=None, help="JSONL file to replay instead of the simulator")
    parser.add_argument("--live", action="store_true",
                        help="connect to the real producers instead of the mock simulation")
    for key, name in (("m3", "camera"), ("m1", "stage control"), ("m2", "IMU")):
        parser.add_argument(f"--{key}", default=None, metavar="HOST:PORT",
                            help=f"live {name} producer endpoint (enables it)")
    parser.add_argument("--speed", type=float, default=1.0, help="replay speed multiplier")
    parser.add_argument("--recorded-origin", choices=("live", "synthetic"), default="synthetic",
                        help="what the replayed recording actually was")
    parser.add_argument("--control", choices=("on", "off"), default=None,
                        help="simulated control state reported by the mock M1 source")
    parser.add_argument("--amplitude", type=float, default=None, help="simulated base amplitude in mm")
    parser.add_argument("--frequency", type=float, default=None, help="simulated shake frequency in Hz")
    parser.add_argument("--waveform", default=None,
                        help="zero, constant, sine, square, triangle, sawtooth, "
                             "multitone, chirp, step, impulse or noise")
    parser.add_argument("--fault", action="append", default=None,
                        choices=("marker-loss", "reference-loss", "imu-dropout",
                                 "imu-saturation", "duplicates", "unmapped-imu-clock"),
                        help="inject a fault that holds for the whole run; repeatable")
    parser.add_argument("--autostart", action="store_true",
                        help="start the simulation or replay at once instead of waiting for Space")
    parser.add_argument("--verbose", action="store_true", help="log every HTTP request")
    args = parser.parse_args(argv)

    try:
        config = build_config(args)
        config.start_paused = not args.autostart
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        return 2

    server = DashboardServer(config, verbose=args.verbose)
    origin = {"simulated": "MOCK SIMULATION", "replay": "REPLAY", "live": "LIVE"}[config.source_mode]
    print(f"STRATA Digital Twin and Analytics dashboard  ->  http://{config.host}:{config.port}")
    print(f"  data origin : {origin}" + ("" if origin == "LIVE"
          else "  (no physical measurement is claimed)"))
    if config.source_mode == "live":
        for spec in config.producer_specs():
            if spec.enabled:
                print(f"  producer    : {spec.label} <- tcp://{spec.host}:{spec.port}")
    if config.source_mode == "simulated":
        print(f"  waveform    : {config.build_waveform().label}")
        print(f"  faults      : {config.build_faults().summary()}")
    print(f"  records     : {config.records_root_path()}")
    if config.start_paused and config.source_mode != "live":
        print("  waiting     : press Space (or the play button) in the dashboard to start")
    print("  press Ctrl+C to stop")
    try:
        server.serve()
    except KeyboardInterrupt:
        print("\nstopping")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
