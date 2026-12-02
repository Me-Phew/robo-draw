# -*- coding: UTF-8 -*-
"""Wrapper around the RoboDK HanwhaDriver for the RoboDK.asar 1.0.1 controller plugin.

The stock driver only knows CONNECT, DISCONNECT, STOP, QUIT, CJNT, MOVJ, MOVL, MOVC,
SETDO and SETAO. Any other command gets "Unknown ..." without "Ready", so RoboDK waits forever.

This wrapper answers "Ready" to the configuration commands below without sending them on.
MOVJ carries joint values and is always safe. MOVL and MOVC carry only the TCP pose, and the
controller interprets that pose with the TCP selected on the teach pendant. They are refused
unless the tool RoboDK announces matches CONTROLLER_TCP.

Copy this file to C:\\RoboDK\\api\\Robot\\ (next to the v310 folder) and select it in
Connect to robot -> More options -> Driver.
"""

import importlib
import sys
import time

# The TCP set on the teach pendant, in mm and degrees: x, y, z, rx, ry, rz.
# None: the pendant TCP is unknown, so linear and circular moves are refused.
CONTROLLER_TCP = None

POSITION_TOLERANCE_MM = 0.5
ANGLE_TOLERANCE_DEG = 0.5

# Commands the controller plugin does not support, acknowledged so RoboDK keeps going.
ACKNOWLEDGED = ("SETFRAME", "SPEED", "ACCEL", "SETROUNDING")

version_str = str(sys.version_info[0]) + str(sys.version_info[1])
driver = importlib.import_module("v" + version_str + ".HanwhaDriver")
stock_execute = driver.execute
robodk_tool = None


def _angle_diff(a, b):
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _tool_matches(tool):
    if tool is None or CONTROLLER_TCP is None:
        return False
    position_ok = all(abs(tool[i] - CONTROLLER_TCP[i]) <= POSITION_TOLERANCE_MM for i in range(3))
    angles_ok = all(_angle_diff(tool[i], CONTROLLER_TCP[i]) <= ANGLE_TOLERANCE_DEG for i in range(3, 6))
    return position_ok and angles_ok


def execute(line):
    global robodk_tool
    words = line.split()
    if not words:
        return
    command = words[0]

    if command == "SETTOOL":
        try:
            robodk_tool = [float(value) for value in words[1:7]]
        except ValueError:
            robodk_tool = None
        if robodk_tool is None or len(robodk_tool) != 6:
            robodk_tool = None
            driver.status_message("Invalid SETTOOL")
            return
        if _tool_matches(robodk_tool):
            driver.push_message("SETTOOL matches the pendant TCP")
        else:
            driver.push_message(
                "SETTOOL kept in RoboDK only. MOVL/MOVC are refused until CONTROLLER_TCP matches: " + line
            )
        driver.status_message("Ready")
        return

    if command in ("MOVL", "MOVC"):
        if not _tool_matches(robodk_tool):
            driver.status_message(
                command + " refused: RoboDK tool " + str(robodk_tool) + " differs from pendant TCP " + str(CONTROLLER_TCP)
            )
            return
        stock_execute(line)
        return

    if command == "PAUSE" and len(words) > 1:
        try:
            time.sleep(max(0.0, float(words[1])) / 1000.0)
        except ValueError:
            pass
        driver.status_message("Ready")
        return

    if command in ACKNOWLEDGED:
        driver.push_message("Ignored by the controller plugin: " + line)
        driver.status_message("Ready")
        return

    stock_execute(line)


driver.execute = execute

if __name__ == "__main__":
    driver.push_message("RoboDK Driver: " + __file__)
    driver.RunMain()
