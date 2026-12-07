#!/usr/bin/env python3
"""Run Digital Twin and Analytics' independent test suite and write an acceptance report.

    python3 tools/run_verification.py
    python3 tools/run_verification.py --out ~/strata-trials/verification
    python3 tools/run_verification.py --scenario S11 --verbose
    python3 tools/run_verification.py --list

No hardware, no network, no dependencies beyond the standard library. Each
scenario drives the SIMULATED source through the same ingestion, normalization,
buffering and metric code the live dashboard uses, and compares the result with
an expectation stated before the run - a closed-form value where the waveform
has one.

What this report can establish: that Digital Twin and Analytics' data handling and arithmetic are
correct. What it cannot: anything about the physical demonstrator. No measurement
of the real structure appears here.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import __version__                                      # noqa: E402
from app.compare import compare_trials                           # noqa: E402
from app.config import AcceptanceConfig                          # noqa: E402
from app.scenarios import CATALOG, CATALOG_BY_ID, off_on_pair, run_scenario  # noqa: E402

# Verification-plan items this suite exercises, and what each still needs.
PLAN_COVERAGE = [
    ("V01", "covered", "Schema, null, finite values and units - tests/test_model.py"),
    ("V02", "covered", "Target loss and recovery - S11"),
    ("V03", "covered", "Reference loss invalidates every CV channel - S13"),
    ("V04", "covered", "Independent sources; one feed drops - S14"),
    ("V05", "covered", "Unmapped clock cannot enter synchronized analysis - S18"),
    ("V06", "covered", "Duplicate and out-of-order records - S16, S17"),
    ("V07", "covered", "Signed displacement reaches the view - tests/test_adapters.py"),
    ("V08", "covered", "Gaps, stale values, saturated samples excluded - S04, S11, S15"),
    ("V09", "covered", "Closed-form peak and RMS - S01-S06, S08, S09"),
    ("V10", "covered", "Uneven sample times - S07, tests/test_metrics.py"),
    ("V11", "covered", "Gap-aware coverage gate - S12"),
    ("V12", "covered", "No usable interval; RMS withheld - S01, S09, S12"),
    ("V13", "covered", "OFF/ON arithmetic - S19 pair"),
    ("V14", "covered", "Mode and provenance qualification - S19 pair"),
    ("V15", "covered", "Disturbance comparability surfaced - S19 pair"),
    ("V16", "partial", "Recording and export round trip - tests/test_recorder.py; "
                       "a physical trial has not been recorded yet"),
    ("V17", "partial", "Storage failure marks a trial incomplete - tests/test_recorder.py; "
                       "slow-UI case not measured"),
    ("V18", "not covered", "Transport faults - no transport is agreed yet"),
    ("V19", "not covered", "Measured rate, jitter and latency - needs real producers"),
    ("V20", "partial", "Replay equivalence across speeds - tests/test_adapters.py; "
                       "no recorded physical trial exists to replay"),
    ("V21", "covered", "Camera + IMU fusion: drift corrected, offset learnt, gap bridged - S20"),
]


def _run_all(scenarios, acceptance):
    results = []
    for scenario in scenarios:
        started = time.perf_counter()
        run = run_scenario(scenario, acceptance=acceptance)
        checks = [check(run) for check in scenario.checks]
        results.append(
            {
                "scenario": scenario,
                "run": run,
                "checks": checks,
                "passed": all(c.passed for c in checks),
                "elapsed_s": time.perf_counter() - started,
            }
        )
    return results


def _off_on(acceptance):
    off_scenario, on_scenario = off_on_pair()
    off_run = run_scenario(off_scenario, acceptance=acceptance)
    on_run = run_scenario(on_scenario, acceptance=acceptance)

    def summary(scenario, run):
        return {
            "trial_id": scenario.id,
            "control_mode": "ON" if scenario.control_on else "OFF",
            "origin": "simulated",
            "duration_ms": scenario.duration_ms,
            "metrics": [dict(entry, channel=channel) for channel, entry in run.metrics.items()],
        }

    off_summary = summary(off_scenario, off_run)
    on_summary = summary(on_scenario, on_run)
    comparison, context = compare_trials(off_summary, on_summary, channel="FLOOR_3",
                                         metric_name="peak_abs")
    arithmetic_ok = False
    if comparison.available:
        expected = 100.0 * (comparison.off_value - comparison.on_value) / comparison.off_value
        arithmetic_ok = abs(comparison.reduction_pct - expected) < 1e-9
    provenance_warned = any("not live measurement" in w for w in comparison.warnings)
    return {
        "off": off_summary, "on": on_summary,
        "comparison": comparison, "context": context,
        "arithmetic_ok": arithmetic_ok,
        "provenance_warned": provenance_warned,
        "passed": comparison.available and arithmetic_ok and provenance_warned,
    }


def _env() -> dict:
    return {
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "module_version": __version__,
        "python": platform.python_version(),
        "platform": f"{platform.system()} {platform.release()} ({platform.machine()})",
    }


# ------------------------------------------------------------------ markdown
def render_markdown(results, off_on, acceptance, env) -> str:
    total_checks = sum(len(r["checks"]) for r in results)
    passed_checks = sum(1 for r in results for c in r["checks"] if c.passed)
    failed = [r for r in results if not r["passed"]]
    verdict = "PASS" if not failed and off_on["passed"] else "FAIL"

    lines = [
        "# STRATA Digital Twin and Analytics - independent verification report",
        "",
        f"**Result: {verdict}** - {passed_checks} of {total_checks} checks passed "
        f"across {len(results)} scenarios, plus the OFF/ON comparison pair.",
        "",
        f"- Generated: {env['generated_utc']}",
        f"- Version: {env['module_version']}",
        f"- Python {env['python']} on {env['platform']}",
        f"- Acceptance policy: max analysis gap {acceptance.max_analysis_gap_ms:g} ms, "
        f"minimum coverage {acceptance.min_coverage:.2f}, "
        f"stale after {acceptance.stale_after_ms:g} ms",
        "",
        "## What this report does and does not establish",
        "",
        "Every scenario runs Digital Twin and Analytics alone: no camera, no IMU, no actuator. The input",
        "is a generated waveform whose correct peak and RMS are known in closed form,",
        "pushed through the same validation, normalization, clock mapping, buffering,",
        "deduplication and metric code the live dashboard uses. A failing check is a",
        "defect in Digital Twin and Analytics' software, not a property of the hardware.",
        "",
        "Nothing here measures the physical demonstrator. No value in this report is",
        "evidence about base isolation, structural response, or whether active",
        "stabilization works. Those require the real producers and real trials.",
        "",
        "## Scenario summary",
        "",
        "| ID | Scenario | Plan items | Input | Injected fault | Checks | Result |",
        "|---|---|---|---|---|---|---|",
    ]
    for entry in results:
        scenario = entry["scenario"]
        ok = sum(1 for c in entry["checks"] if c.passed)
        lines.append(
            f"| {scenario.id} | {scenario.title} | "
            f"{', '.join(scenario.verification_ids) or '-'} | {scenario.waveform.label} | "
            f"{scenario.condition_summary()} | {ok}/{len(entry['checks'])} | "
            f"{'PASS' if entry['passed'] else 'FAIL'} |"
        )
    comparison = off_on["comparison"]
    from app.scenarios import OFF_ON_WAVEFORM
    lines.append(
        f"| S19 | OFF/ON comparison pair | V13, V14, V15 | "
        f"{OFF_ON_WAVEFORM.label} (both runs) | identical disturbance | "
        f"{'3/3' if off_on['passed'] else 'see below'} | "
        f"{'PASS' if off_on['passed'] else 'FAIL'} |"
    )

    lines += ["", "## Scenario detail", ""]
    for entry in results:
        scenario = entry["scenario"]
        lines += [
            f"### {scenario.id} - {scenario.title}",
            "",
            f"*Input:* {scenario.waveform.label} - {scenario.waveform.description}  ",
            f"*Injected fault:* {scenario.condition_summary()}  ",
            f"*Reported control mode:* {'ON' if scenario.control_on else 'OFF'}  ",
            f"*Run length:* {scenario.duration_ms / 1000:g} s, "
            f"analysis window {scenario.analysis_window_ms()[0] / 1000:g}-"
            f"{scenario.analysis_window_ms()[1] / 1000:g} s  ",
            f"*Samples ingested:* {entry['run'].sample_count}",
            "",
            scenario.note,
            "",
            "| Check | Expected | Measured | |",
            "|---|---|---|---|",
        ]
        for check in entry["checks"]:
            lines.append(
                f"| {check.name} | {check.expected} | {check.actual} | "
                f"{'PASS' if check.passed else '**FAIL**'} |"
            )
        lines.append("")

    lines += [
        "### S19 - control OFF vs control ON",
        "",
        "Both runs use the same generated disturbance, so this tests the comparison",
        "arithmetic and the qualification rules, not the hardware. A real OFF/ON pair",
        "is shaken by hand and will never match this cleanly.",
        "",
        "| Quantity | OFF run | ON run |",
        "|---|---|---|",
    ]

    def _metric(summary, channel, key):
        for entry in summary["metrics"]:
            if entry["channel"] == channel:
                return entry.get(key)
        return None

    for label, channel, key in (
        ("Measured base input, peak |x| (mm)", "BASE", "peak_abs"),
        ("Measured base input, RMS (mm)", "BASE", "rms"),
        ("Roof displacement, peak |x| (mm)", "FLOOR_3", "peak_abs"),
        ("Roof displacement, RMS (mm)", "FLOOR_3", "rms"),
        ("Stage travel against base, peak |x| (mm)", "stage_relative_x", "peak_abs"),
    ):
        off_value = _metric(off_on["off"], channel, key)
        on_value = _metric(off_on["on"], channel, key)
        fmt = lambda v: "unavailable" if v is None else f"{v:.4f}"
        lines.append(f"| {label} | {fmt(off_value)} | {fmt(on_value)} |")

    lines += [
        "",
        f"**Reduction in roof peak:** "
        + (f"{comparison.reduction_pct:.2f}%" if comparison.available
           else f"unavailable ({comparison.reason})"),
        "",
        f"- Arithmetic agrees with 100 * (OFF - ON) / OFF: "
        f"{'PASS' if off_on['arithmetic_ok'] else 'FAIL'}",
        f"- Provenance warning raised because neither run is live measurement: "
        f"{'PASS' if off_on['provenance_warned'] else 'FAIL'}",
        "",
        "Warnings the comparison raised:",
        "",
    ]
    for warning in comparison.warnings or ["(none)"]:
        lines.append(f"- {warning}")

    lines += [
        "",
        "## Closed-form expectations used",
        "",
        "Over an integer number of cycles, zero mean:",
        "",
        "| Waveform | Peak \\|x\\| | Time-weighted RMS |",
        "|---|---|---|",
        "| constant c | \\|c\\| | \\|c\\| |",
        "| sine A | A | A / sqrt(2) |",
        "| square +/-A | A | A |",
        "| triangle A | A | A / sqrt(3) |",
        "| two tones A1, A2 | depends on phase | sqrt((A1^2 + A2^2) / 2) |",
        "| step 0 to A at time t0 in window T | A | A * sqrt((T - t0) / T) |",
        "| pulse A for width w in window T | A | A * sqrt(w / T) |",
        "",
        "The camera source runs at about 33 Hz, so the trapezoidal RMS carries a",
        "small repeatable bias against the continuous value - measured at 0.003 to",
        "0.004 mm for the periodic waveforms. Tolerances are set just above that",
        "bias. Coverage reads 0.999 rather than 1.000 because the last camera frame",
        "lands 20 ms before the analysis window closes.",
        "",
        "## Verification plan coverage",
        "",
        "| Item | Status | Where |",
        "|---|---|---|",
    ]
    for item, status, where in PLAN_COVERAGE:
        lines.append(f"| {item} | {status} | {where} |")

    lines += [
        "",
        "Items marked *not covered* need the real producers: a transport has not been",
        "agreed with Modules 1-3, and rate, jitter and latency cannot be measured",
        "against a generator that produces samples as fast as the machine allows.",
        "",
        "## Reproducing this report",
        "",
        "```sh",
        "cd M4-digital-twin",
        "python3 tools/run_verification.py",
        "python3 -m unittest discover -s tests -t . -v",
        "```",
        "",
        "Every scenario is deterministic, including the pseudo-random one, so the",
        "numbers above repeat exactly on any machine with the same software version.",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------- html
def _escape(text) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def render_html(results, off_on, acceptance, env) -> str:
    total_checks = sum(len(r["checks"]) for r in results)
    passed_checks = sum(1 for r in results for c in r["checks"] if c.passed)
    failed = [r for r in results if not r["passed"]]
    verdict = "PASS" if not failed and off_on["passed"] else "FAIL"
    comparison = off_on["comparison"]

    rows = []
    for entry in results:
        scenario = entry["scenario"]
        ok = sum(1 for c in entry["checks"] if c.passed)
        rows.append(
            "<tr>"
            f"<td class='id'>{_escape(scenario.id)}</td>"
            f"<td>{_escape(scenario.title)}</td>"
            f"<td class='plan'>{_escape(', '.join(scenario.verification_ids) or '-')}</td>"
            f"<td>{_escape(scenario.waveform.label)}</td>"
            f"<td>{_escape(scenario.condition_summary())}</td>"
            f"<td class='num'>{ok}/{len(entry['checks'])}</td>"
            f"<td class='{'pass' if entry['passed'] else 'fail'}'>"
            f"{'PASS' if entry['passed'] else 'FAIL'}</td></tr>"
        )

    details = []
    for entry in results:
        scenario = entry["scenario"]
        check_rows = "".join(
            "<tr>"
            f"<td>{_escape(c.name)}</td><td>{_escape(c.expected)}</td>"
            f"<td>{_escape(c.actual)}</td>"
            f"<td class='{'pass' if c.passed else 'fail'}'>{'PASS' if c.passed else 'FAIL'}</td>"
            "</tr>"
            for c in entry["checks"]
        )
        details.append(
            f"<section><h3>{_escape(scenario.id)} &middot; {_escape(scenario.title)}</h3>"
            f"<p class='meta'><b>Input:</b> {_escape(scenario.waveform.label)} &mdash; "
            f"{_escape(scenario.waveform.description)}<br>"
            f"<b>Injected fault:</b> {_escape(scenario.condition_summary())}<br>"
            f"<b>Reported control mode:</b> {'ON' if scenario.control_on else 'OFF'} &middot; "
            f"<b>Run:</b> {scenario.duration_ms / 1000:g}s &middot; "
            f"<b>Samples:</b> {entry['run'].sample_count} &middot; "
            f"<b>Plan items:</b> {_escape(', '.join(scenario.verification_ids) or '-')}</p>"
            f"<p class='note'>{_escape(scenario.note)}</p>"
            "<table><thead><tr><th>Check</th><th>Expected</th><th>Measured</th><th></th>"
            f"</tr></thead><tbody>{check_rows}</tbody></table></section>"
        )

    warnings = "".join(f"<li>{_escape(w)}</li>" for w in (comparison.warnings or ["(none)"]))
    plan_rows = "".join(
        f"<tr><td class='id'>{_escape(i)}</td>"
        f"<td class='{'pass' if s == 'covered' else ('partial' if s == 'partial' else 'fail')}'>"
        f"{_escape(s)}</td><td>{_escape(w)}</td></tr>"
        for i, s, w in PLAN_COVERAGE
    )

    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>STRATA Digital Twin and Analytics - independent verification report</title>
<style>
body{{font:14px/1.6 system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;background:#f6f7f9;color:#14181f}}
.wrap{{max-width:68rem;margin:0 auto;padding:2rem 1.5rem 4rem}}
h1{{font-size:1.5rem;margin:0 0 .3rem}} h2{{font-size:1.1rem;margin:2.2rem 0 .6rem;
  border-bottom:1px solid #d9dee6;padding-bottom:.3rem}}
h3{{font-size:.95rem;margin:1.6rem 0 .4rem}}
.verdict{{display:inline-block;padding:.35rem .9rem;border-radius:999px;font-weight:700;
  letter-spacing:.06em}}
.verdict.pass{{background:#e4f6ea;color:#17683a;border:1px solid #7cc79a}}
.verdict.fail{{background:#fdeaea;color:#8a1f1f;border:1px solid #e09494}}
.env{{color:#5a6472;font-size:.82rem;margin:.6rem 0 0}}
.scope{{background:#fff8e6;border-left:4px solid #d9a21b;padding:.8rem 1rem;margin:1.2rem 0}}
table{{border-collapse:collapse;width:100%;margin:.6rem 0;background:#fff;
  font-variant-numeric:tabular-nums;font-size:.84rem}}
th,td{{border:1px solid #dde2ea;padding:.4rem .6rem;text-align:left;vertical-align:top}}
th{{background:#eef1f6;font-weight:600}}
td.num{{text-align:right}} td.id{{font-weight:600;white-space:nowrap}}
td.plan{{color:#5a6472;white-space:nowrap}}
.pass{{color:#17683a;font-weight:600}} .fail{{color:#a01c1c;font-weight:700}}
.partial{{color:#8a6410;font-weight:600}}
.meta{{color:#48515e;font-size:.82rem;margin:.2rem 0 .4rem}}
.note{{color:#3a424f;margin:.2rem 0 .6rem}}
section{{background:#fff;border:1px solid #e2e7ee;border-radius:8px;padding:.9rem 1.1rem;margin:.9rem 0}}
code,pre{{background:#eef1f6;border-radius:4px}} pre{{padding:.7rem .9rem;overflow:auto}}
footer{{color:#6b7482;font-size:.8rem;margin-top:2.5rem;border-top:1px solid #d9dee6;padding-top:.8rem}}
</style></head><body><div class="wrap">
<h1>STRATA &middot; Digital Twin and Analytics &middot; independent verification report</h1>
<p><span class="verdict {verdict.lower()}">{verdict}</span>
&nbsp;{passed_checks} of {total_checks} checks passed across {len(results)} scenarios,
plus the OFF/ON comparison pair.</p>
<p class="env">{_escape(env['generated_utc'])} &middot; Digital Twin and Analytics v{_escape(env['module_version'])}
&middot; Python {_escape(env['python'])} &middot; {_escape(env['platform'])}<br>
Acceptance policy: max analysis gap {acceptance.max_analysis_gap_ms:g} ms,
minimum coverage {acceptance.min_coverage:.2f}, stale after {acceptance.stale_after_ms:g} ms</p>

<div class="scope"><b>Scope.</b> Every scenario runs Digital Twin and Analytics alone &mdash; no camera, no IMU,
no actuator. The input is a generated waveform whose correct peak and RMS are known in closed
form, pushed through the same validation, normalization, clock mapping, buffering,
deduplication and metric code the live dashboard uses. A failing check is a defect in Digital Twin and Analytics'
software. <b>Nothing here measures the physical demonstrator</b>, and no value in this report is
evidence about base isolation or whether active stabilization works.</div>

<h2>Scenario summary</h2>
<table><thead><tr><th>ID</th><th>Scenario</th><th>Plan items</th><th>Input</th>
<th>Injected fault</th><th>Checks</th><th>Result</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>

<h2>Control OFF vs control ON (S19)</h2>
<p class="note">Both runs use the same generated disturbance, so this tests the comparison
arithmetic and the qualification rules, not the hardware. A real OFF/ON pair is shaken by hand
and will never match this cleanly.</p>
<p><b>Reduction in roof peak:</b>
{(f"{comparison.reduction_pct:.2f}%" if comparison.available
  else "unavailable (" + _escape(comparison.reason or "") + ")")}
&nbsp;&middot;&nbsp; arithmetic check
<span class="{'pass' if off_on['arithmetic_ok'] else 'fail'}">
{'PASS' if off_on['arithmetic_ok'] else 'FAIL'}</span>
&nbsp;&middot;&nbsp; provenance warning
<span class="{'pass' if off_on['provenance_warned'] else 'fail'}">
{'PASS' if off_on['provenance_warned'] else 'FAIL'}</span></p>
<p class="note">Warnings raised:</p><ul>{warnings}</ul>

<h2>Scenario detail</h2>
{''.join(details)}

<h2>Verification plan coverage</h2>
<table><thead><tr><th>Item</th><th>Status</th><th>Where</th></tr></thead>
<tbody>{plan_rows}</tbody></table>
<p class="note">Items marked <i>not covered</i> need the real producers: no transport has been
agreed with Modules 1&ndash;3, and rate, jitter and latency cannot be measured against a
generator that produces samples as fast as the machine allows.</p>

<h2>Reproducing this report</h2>
<pre>cd M4-digital-twin
python3 tools/run_verification.py
python3 -m unittest discover -s tests -t . -v</pre>
<footer>Every scenario is deterministic, including the pseudo-random one, so these numbers
repeat exactly on any machine running the same software version. Experimental active
stabilization demonstrator; illustrative simulation only.</footer>
</div></body></html>
"""


# ---------------------------------------------------------------------- main
def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", default=None,
                        help="directory for the report files (default: ./verification)")
    parser.add_argument("--scenario", action="append", default=None,
                        help="run only this scenario id; repeatable")
    parser.add_argument("--list", action="store_true", help="list scenarios and exit")
    parser.add_argument("--json", action="store_true", help="also write results.json")
    parser.add_argument("--verbose", action="store_true", help="print every check")
    parser.add_argument("--no-files", action="store_true", help="console output only")
    args = parser.parse_args(argv)

    if args.list:
        for scenario in CATALOG:
            print(f"{scenario.id}  {scenario.title}")
            print(f"      input : {scenario.waveform.label}")
            print(f"      faults: {scenario.faults.summary()}")
            print(f"      plan  : {', '.join(scenario.verification_ids) or '-'}")
        return 0

    if args.scenario:
        unknown = [s for s in args.scenario if s not in CATALOG_BY_ID]
        if unknown:
            print(f"unknown scenario(s): {', '.join(unknown)}", file=sys.stderr)
            return 2
        scenarios = [CATALOG_BY_ID[s] for s in args.scenario]
    else:
        scenarios = list(CATALOG)

    acceptance = AcceptanceConfig()
    env = _env()
    results = _run_all(scenarios, acceptance)
    off_on = _off_on(acceptance) if not args.scenario else None

    print("STRATA Digital Twin and Analytics - independent verification")
    print(f"  {env['generated_utc']} | Python {env['python']} | module v{env['module_version']}")
    print()
    for entry in results:
        scenario = entry["scenario"]
        ok = sum(1 for c in entry["checks"] if c.passed)
        mark = "PASS" if entry["passed"] else "FAIL"
        print(f"  [{mark}] {scenario.id}  {scenario.title:42} {ok}/{len(entry['checks'])} checks"
              f"  ({entry['elapsed_s']:.2f}s)")
        for check in entry["checks"]:
            if args.verbose or not check.passed:
                flag = " ok " if check.passed else "FAIL"
                print(f"         {flag}  {check.name}")
                print(f"               expected {check.expected}")
                print(f"               measured {check.actual}")
    if off_on is not None:
        comparison = off_on["comparison"]
        mark = "PASS" if off_on["passed"] else "FAIL"
        value = (f"{comparison.reduction_pct:.2f}%" if comparison.available
                 else f"unavailable ({comparison.reason})")
        print(f"  [{mark}] S19  Control OFF vs ON, roof peak reduction {value}")
        if args.verbose:
            for warning in comparison.warnings:
                print(f"               warning: {warning}")

    total = sum(len(r["checks"]) for r in results)
    passed = sum(1 for r in results for c in r["checks"] if c.passed)
    all_ok = passed == total and (off_on is None or off_on["passed"])
    print()
    print(f"  {passed}/{total} checks passed"
          + ("" if off_on is None else f"; OFF/ON pair {'passed' if off_on['passed'] else 'FAILED'}"))
    print(f"  overall: {'PASS' if all_ok else 'FAIL'}")

    if not args.no_files and off_on is not None:
        out_dir = Path(args.out).expanduser() if args.out else Path.cwd() / "verification"
        out_dir.mkdir(parents=True, exist_ok=True)
        markdown = render_markdown(results, off_on, acceptance, env)
        html = render_html(results, off_on, acceptance, env)
        (out_dir / "verification-report.md").write_text(markdown, encoding="utf-8")
        (out_dir / "verification-report.html").write_text(html, encoding="utf-8")
        written = ["verification-report.md", "verification-report.html"]
        if args.json:
            payload = {
                "environment": env,
                "verdict": "PASS" if all_ok else "FAIL",
                "scenarios": [
                    {
                        **entry["scenario"].describe(),
                        "passed": entry["passed"],
                        "checks": [
                            {"name": c.name, "expected": c.expected,
                             "actual": c.actual, "passed": c.passed}
                            for c in entry["checks"]
                        ],
                        "metrics": entry["run"].metrics,
                    }
                    for entry in results
                ],
                "off_on": {
                    "comparison": off_on["comparison"].to_dict(),
                    "base_context": off_on["context"],
                    "passed": off_on["passed"],
                },
                "plan_coverage": [
                    {"item": i, "status": s, "where": w} for i, s, w in PLAN_COVERAGE
                ],
            }
            (out_dir / "results.json").write_text(
                json.dumps(payload, indent=2, ensure_ascii=False, default=str) + "\n",
                encoding="utf-8")
            written.append("results.json")
        print()
        print(f"  wrote {', '.join(written)} to {out_dir}")

    return 0 if all_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
