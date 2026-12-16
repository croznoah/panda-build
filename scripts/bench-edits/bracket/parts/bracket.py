from build123d import *
from params import PLATE_W, PLATE_D, PLATE_T, BOSS_D, BOSS_H, HOLE_D, SEAM_R
import panda


def slot_cutter(length):
    return Box(length, 200, 4)


@panda.feature
def plate():
    """Base plate."""
    return Box(PLATE_W, PLATE_D, PLATE_T, align=(Align.CENTER, Align.CENTER, Align.MIN))


@panda.feature
def boss(shape):
    """Round boss on top."""
    return shape + Pos(0, 0, PLATE_T) * Cylinder(BOSS_D / 2, BOSS_H, align=(Align.CENTER, Align.CENTER, Align.MIN))


@panda.feature
def hole(shape):
    return shape - Cylinder(HOLE_D / 2, 200)


@panda.feature
def slot(shape):
    return shape - Pos(PLATE_W / 2 - 8, 0, PLATE_T / 2) * slot_cutter(6)


@panda.feature
def seam(shape):
    return panda.fillet(shape, panda.edges_between(shape, "boss", "plate"), SEAM_R)


def build():
    return panda.chain(plate, boss, hole, slot, seam)
