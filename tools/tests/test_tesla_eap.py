from openpilot.cereal import log
from openpilot.tools.tesla_eap import timeline


def batch(stamp, *packets, valid=True):
  event = log.Event.new_message(logMonoTime=stamp, valid=valid)
  frames = event.init("can", len(packets))
  for frame, (bus, address, data) in zip(frames, packets, strict=True):
    frame.src, frame.address, frame.dat = bus, address, data
  return event.as_reader()


def test_tacc_and_emergency_are_independent_observations():
  events = [batch(100, (2, 0x39B, b"\x03" + bytes(7)), (2, 0x488, bytes(4))),
            batch(120, (0, 0x370, bytes(6) + b"\xa0\x00"), (2, 0x488, b"\x00\x00\xc0\x00"))]
  assert [(ns, name, raw) for ns, _, _, name, raw in timeline(events) if not name.endswith("Counter")] == [
    (0, "DAS_autopilotState", 3), (0, "DAS_autoLaneChangeState", 0), (0, "DAS_steeringControlType", 0),
    (20, "EPAS3S_eacStatus", 5), (20, "DAS_steeringControlType", 3)]


def test_no_gen2_guess_echo_or_invalid_state():
  events = [batch(1, (2, 0x399, bytes(8)), (130, 0x39B, bytes(8)), (2, 0x39B, bytes(4))),
            batch(2, (2, 0x39B, bytes(8)), valid=False)]
  assert list(timeline(events)) == [(0, 2, "0x39b", "wrong_length", 4), (1, 2, "0x39b", "invalid_batch", 8)]


def test_same_batch_stalk_edges_are_not_collapsed():
  events = [batch(1, *((1, 0x229, bytes((0, value, 0))) for value in (0x30, 0x41, 2, 0x33, 4)))]
  assert [raw for _, _, _, name, raw in timeline(events) if name == "SCCM_rightStalkStatus"] == [3, 4, 0, 3, 0]
