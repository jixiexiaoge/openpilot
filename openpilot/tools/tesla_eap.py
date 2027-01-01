"""Offline Tesla 3/Y signal timeline: python -m openpilot.tools.tesla_eap /path/to/rlog.zst

Raw DBC observations only, not verified control ownership or driver intent.
No live CAN, Params, or control interfaces. Times are relative to the first CAN batch.
"""
import argparse
import csv
import sys
from contextlib import redirect_stdout
from pathlib import Path

from opendbc.can.dbc import DBC
from opendbc.can.parser import get_raw_value
from openpilot.tools.lib.logreader import LogReader


def signals():
  # The DBC loader prints names on first load; keep stdout strictly CSV.
  with redirect_stdout(sys.stderr):
    party = DBC("tesla_model3_party")
    vehicle = DBC("tesla_model3_vehicle")
  result = {}
  for bus, dbc, name, fields in (
    (1, vehicle, "SCCM_rightStalk", ("SCCM_rightStalkStatus", "SCCM_rightStalkCounter")),
    (0, party, "DI_state", ("DI_cruiseState", "DI_autoparkState")),
    (0, party, "EPAS3S_sysStatus", ("EPAS3S_eacStatus",)),
    (2, party, "DAS_settings", ("DAS_autosteerEnabled",)),
    (2, party, "DAS_status", ("DAS_autopilotState", "DAS_autoLaneChangeState")),
    (2, party, "DAS_steeringControl", ("DAS_steeringControlType", "DAS_steeringControlCounter")),
    (2, party, "APS_eacMonitor", ("APS_eacAllow", "APS_eacMonitorCounter")),
    (2, party, "DAS_control", ("DAS_accState", "DAS_aebEvent", "DAS_controlCounter")),
  ):
    msg = dbc.name_to_msg[name]
    result[bus, msg.address] = msg.size, [msg.sigs[field] for field in fields]
  return result


def timeline(events):
  layout = signals()
  start = None
  for event in events:
    if event.which() != "can":
      continue
    if start is None:
      start = event.logMonoTime
    elapsed = event.logMonoTime - start
    for frame in event.can:
      key = frame.src, frame.address
      if key not in layout:
        continue
      size, fields = layout[key]
      data = frame.dat
      if not event.valid or len(data) != size:
        yield elapsed, frame.src, hex(frame.address), "invalid_batch" if not event.valid else "wrong_length", len(data)
        continue
      for field in fields:
        yield elapsed, frame.src, hex(frame.address), field.name, get_raw_value(data, field)


def main():
  parser = argparse.ArgumentParser(description=__doc__)
  parser.add_argument("log", type=Path)
  args = parser.parse_args()
  if not args.log.is_file():
    parser.error("Expected a local log file")
  writer = csv.writer(sys.stdout)
  writer.writerow(("elapsed_ns", "bus", "address", "signal", "raw"))
  seen = set()
  for row in timeline(LogReader(str(args.log.resolve()), sort_by_time=True)):
    writer.writerow(row)
    seen.add(row[3])
  for field in ("SCCM_rightStalkStatus", "DAS_autopilotState", "DI_cruiseState", "DAS_steeringControlType", "EPAS3S_eacStatus"):
    if field not in seen:
      print(f"No usable {field} samples; unknown, not inactive.", file=sys.stderr)


if __name__ == "__main__":
  main()
