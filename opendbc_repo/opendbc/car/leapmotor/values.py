from opendbc.car import Bus, CarSpecs, PlatformConfig, Platforms
from opendbc.car.docs_definitions import CarDocs, CarHarness, CarParts
from opendbc.car.fw_query_definitions import FwQueryConfig, Request
from opendbc.car.structs import CarParams


class CAR(Platforms):
  LEAPMOTOR_B10 = PlatformConfig(
    [CarDocs("Leapmotor B10 2025", "ACC & LCC (dashcam only)", car_parts=CarParts.common([CarHarness.custom]))],
    CarSpecs(mass=1780, wheelbase=2.735, steerRatio=15.2),
    {Bus.pt: "leapmotor_b10"},
  )


Ecu = CarParams.Ecu
# Require all three known part numbers rather than identifying a B10 by its brake ECU alone.
FW_QUERY_CONFIG = FwQueryConfig(requests=[
  Request([b"\x22\xf1\x87"], [b"\x62\xf1\x87"], whitelist_ecus=[Ecu.eps, Ecu.abs, Ecu.fwdCamera], bus=0),
])
DBC = CAR.create_dbc_map()
