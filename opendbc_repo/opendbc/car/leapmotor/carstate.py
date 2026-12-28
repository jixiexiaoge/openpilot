from opendbc.can import CANParser
from opendbc.car import Bus, DT_CTRL, create_button_events, structs
from opendbc.car.common.conversions import Conversions as CV
from opendbc.car.common.filter_simple import FirstOrderFilter
from opendbc.car.interfaces import CarStateBase
from opendbc.car.leapmotor.values import DBC

Gear = structs.CarState.GearShifter
GEARS = (Gear.park, Gear.reverse, Gear.neutral, Gear.drive)


def fresh(cp, name):
  timestamp = cp.ts_nanos[name]["COUNTER"]
  return timestamp > 0 and 0 <= cp._last_update_nanos - timestamp <= 250_000_000


class CarState(CarStateBase):
  def __init__(self, CP):
    super().__init__(CP)
    self.last_angle = None
    self.eps_torque = FirstOrderFilter(0., 0.04, DT_CTRL)
    self.override_frames = 0
    self.cancel = False

  def update(self, can_parsers):
    pt, cam = can_parsers[Bus.pt], can_parsers[Bus.cam]
    ret = structs.CarState()
    if fresh(pt, "WHEEL_SPEEDS"):
      wheels = pt.vl["WHEEL_SPEEDS"]
      ret.wheelSpeeds = self.get_wheel_speeds(*(wheels[f"WHEEL_SPEED_{wheel}"] for wheel in ("FL", "FR", "RL", "RR")))
      ws = ret.wheelSpeeds
      ret.vEgoRaw = (ws.fl + ws.fr + ws.rl + ws.rr) / 4
      ret.vEgo, ret.aEgo = self.update_speed_kf(ret.vEgoRaw)
      ret.standstill = ret.vEgoRaw < 0.01
    if fresh(pt, "CLUSTER"):
      ret.vEgoCluster = pt.vl["CLUSTER"]["DISPLAY_SPEED"] * CV.KPH_TO_MS
    if fresh(pt, "IMU"):
      ret.yawRate = pt.vl["IMU"]["YAW_RATE"] * CV.DEG_TO_RAD

    vehicle = pt.vl["VEHICLE_STATE"]
    if fresh(pt, "VEHICLE_STATE"):
      ret.gearShifter = GEARS[int(vehicle["GEAR"])]
      ret.gasPressed = vehicle["ACCEL_PEDAL"] > 0
      ret.brakePressed = bool(vehicle["BRAKE_PRESSED"])

    if fresh(pt, "EPS_STEERING"):
      eps = pt.vl["EPS_STEERING"]
      angle = eps["STEER_ANGLE"]
      ret.steeringAngleDeg = angle
      if self.last_angle is not None and angle != self.last_angle:
        ret.steeringRateDeg = eps["STEER_SPEED_ABS"] * (1 if angle > self.last_angle else -1)
      self.last_angle = angle
      ret.steeringTorqueEps = eps["STEER_TORQUE_EPS"]
      ret.steeringTorque = eps["STEER_TORQUE_DRIVER"] + self.eps_torque.update(ret.steeringTorqueEps) / 15.5
      # The global B10 also asserts DRIVER_OVERRIDE at highway speed without driver input.
      override = eps["DRIVER_OVERRIDE"] and ret.vEgoRaw < 118 * CV.KPH_TO_MS
      self.override_frames = self.override_frames + 1 if override else 0
      ret.steeringPressed = self.update_steering_pressed(abs(ret.steeringTorque) > 3, 5) or self.override_frames >= 2
    else:
      self.last_angle = None
      self.override_frames = 0
      self.eps_torque.x = 0.
      self.update_steering_pressed(False, 5)

    if fresh(pt, "BODY_CONTROL"):
      body = pt.vl["BODY_CONTROL"]
      ret.leftBlinker, ret.rightBlinker = self.update_blinker_from_lamp(50, bool(body["BLINKER_LEFT"]), bool(body["BLINKER_RIGHT"]))
      ret.doorOpen = bool(body["DRIVER_DOOR_OPEN"])
    if fresh(pt, "SEATBELT"):
      ret.seatbeltUnlatched = bool(pt.vl["SEATBELT"]["DRIVER_SEATBELT_UNLATCHED"])
    ret.leftBlindspot = fresh(pt, "BSD_LEFT") and bool(pt.vl["BSD_LEFT"]["OBJECT_DETECTED"])
    ret.rightBlindspot = fresh(pt, "BSD_RIGHT") and bool(pt.vl["BSD_RIGHT"]["OBJECT_DETECTED"])
    ret.stockFcw = fresh(cam, "ROAD_SIGNS") and bool(cam.vl["ROAD_SIGNS"]["FCW"])

    power = pt.vl["POWERTRAIN_STATE"]
    if fresh(pt, "POWERTRAIN_STATE"):
      cancel = int(power["STALK_PUSH"]) == 3
      ret.buttonEvents = create_button_events(int(cancel), int(self.cancel), {1: structs.CarState.ButtonEvent.Type.cancel})
      self.cancel = cancel
      ret.cruiseState.enabled = bool(power["ASSIST_ENGAGED"])
      ret.cruiseState.standstill = ret.cruiseState.enabled and ret.standstill
    if fresh(cam, "ADAS_LKA"):
      adas = cam.vl["ADAS_LKA"]
      ret.cruiseState.available = ret.cruiseState.enabled or adas["ACC_STATE"] in (2, 3)
      ret.cruiseState.speed = adas["ACC_SET_SPEED"] * CV.KPH_TO_MS
    return ret

  @staticmethod
  def get_can_parsers(CP):
    dbc = DBC[CP.carFingerprint][Bus.pt]
    required = ("WHEEL_SPEEDS", "CLUSTER", "IMU", "VEHICLE_STATE", "EPS_STEERING", "BODY_CONTROL", "SEATBELT", "POWERTRAIN_STATE")
    # Blind-spot radars can be silent at standstill.
    parsers = {
      Bus.pt: CANParser(dbc, [(name, 0) for name in required] + [("BSD_LEFT", float("nan")), ("BSD_RIGHT", float("nan"))], 0),
      Bus.cam: CANParser(dbc, [("ADAS_LKA", 50), ("ROAD_SIGNS", 0)], 2),
    }
    for parser in parsers.values():
      for state in parser.message_states.values():
        state.enforce_size = True
    return parsers
