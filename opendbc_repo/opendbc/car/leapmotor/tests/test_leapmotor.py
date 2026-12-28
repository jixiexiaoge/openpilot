from unittest.mock import patch

import pytest

from opendbc.can import CANPacker
from opendbc.car import gen_empty_fingerprint, structs
from opendbc.car.car_helpers import interfaces
from opendbc.car.fw_versions import match_fw_to_car_exact
from opendbc.car.leapmotor.values import CAR

B10 = CAR.LEAPMOTOR_B10
# Global-market 2025 B10 captures from StarPilotHQ/StarPilot 60106ec62.
ACC = bytes.fromhex("B90A005A64005F00007D007000A47F000178007D000008000000000000000000")
POWER = bytes.fromhex("450B04401004B42C000000800000000055E2048D5E2013000000000000000000")
FCW = bytes.fromhex("050E310D4402001C8032120000000000")


@pytest.fixture
def car():
  with patch("opendbc.car.interfaces.Params") as params:
    params.return_value.get_bool.return_value = False
    interface = interfaces[B10]
    return interface(interface.get_params(B10, gen_empty_fingerprint(), [], True, False, False))


def test_firmware_identity():
  parts = {0x735: b"3401100-AG01", 0x736: b"3565101-AG03", 0x756: b"8021010-AH01"}
  live = {(addr, None): {part.ljust(19, b"\0")} for addr, part in parts.items()}
  assert match_fw_to_car_exact(live) == {B10}
  for key in live:
    assert B10 not in match_fw_to_car_exact({k: v for k, v in live.items() if k != key})
    assert B10 not in match_fw_to_car_exact({**live, key: {b"unknown"}})


def test_stock_acc_and_no_output(car):
  state = car.update([(1_000_000_000, [(0x83, ACC, 2), (0xB7, POWER, 0), (0x142, FCW, 2)])])
  assert state.cruiseState.enabled and state.cruiseState.available and state.stockFcw
  assert state.cruiseState.speedCluster * 3.6 == pytest.approx(76)
  assert car.CP.dashcamOnly and not car.CP.openpilotLongitudinalControl and not car.CP.alphaLongitudinalAvailable
  assert [config.safetyModel for config in car.CP.safetyConfigs] == [structs.CarParams.SafetyModel.noOutput]
  control = structs.CarControl(enabled=True, latActive=True, longActive=True)
  control.cruiseControl.cancel = True
  control.actuators.accel = 1
  control.actuators.steeringAngleDeg = 15
  assert not car.apply(control.as_reader(), 1_000_000_000)[1]
  stale = car.update([(1_300_000_000, [])])
  assert not stale.cruiseState.enabled and not stale.cruiseState.available and not stale.stockFcw
  assert stale.cruiseState.speed == 0


@pytest.mark.parametrize("payload,bus", [(ACC, 0), (ACC[:-1], 2), (ACC + b"\0", 2), (b"\0" + ACC[1:], 2)])
def test_reject_invalid_camera_frame(car, payload, bus):
  assert car.update([(1_000_000_000, [(0x83, payload, bus)])]).cruiseState.speed == 0


def test_right_turn_signs(car):
  state = car.update([(1_000_000_000, [
    (0x18D, bytes.fromhex("0B0602CAE4009EC5869A5E012C2C0000D5128658A3E803000000000000000000"), 0),
    (0x233, bytes.fromhex("4C06C88947811100"), 0),
  ])])
  assert state.steeringAngleDeg < -400
  assert state.yawRate < -0.5


def test_motion_and_optional_blindspot_expiry(car):
  packer = CANPacker("leapmotor_b10")
  frames = [packer.make_can_msg("WHEEL_SPEEDS", 0, {f"WHEEL_SPEED_{wheel}": 36 for wheel in ("FL", "FR", "RL", "RR")}),
            packer.make_can_msg("VEHICLE_STATE", 0, {"GEAR": 3, "BRAKE_PRESSED": 1}),
            packer.make_can_msg("BSD_LEFT", 0, {"OBJECT_DETECTED": 1})]
  state = car.update([(1_000_000_000, frames)])
  assert state.vEgoRaw == pytest.approx(10) and not state.standstill
  assert state.gearShifter == "drive" and state.brakePressed
  assert state.leftBlindspot and not state.rightBlindspot
  stale = car.update([(1_300_000_000, [])])
  assert not stale.leftBlindspot and stale.gearShifter == "unknown"
  assert stale.vEgoRaw == 0 and not stale.standstill


def test_complete_bus_stream_and_camera_loss(car):
  packer = CANPacker("leapmotor_b10")
  now = 1_000_000_000
  for i in range(50):
    frames = [packer.make_can_msg(name, 0, {}) for name in (
      "WHEEL_SPEEDS", "CLUSTER", "IMU", "VEHICLE_STATE", "EPS_STEERING", "BODY_CONTROL", "SEATBELT", "POWERTRAIN_STATE")]
    if i < 20:
      frames.extend(packer.make_can_msg(name, 2, {}) for name in ("ADAS_LKA", "ROAD_SIGNS"))
    state = car.update([(now + i * 20_000_000, frames)])
    if i == 19:
      assert state.canValid and not state.canTimeout and state.standstill
  assert state.canTimeout and not state.canValid
