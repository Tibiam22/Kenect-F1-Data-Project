import math
import time
from copy import deepcopy
from f1.packets import TRACKS
from .protocol import history_lap

TEAMS = {
    0: "Mercedes", 1: "Ferrari", 2: "Red Bull Racing", 3: "Williams",
    4: "Aston Martin", 5: "Alpine", 6: "Racing Bulls", 7: "Haas",
    8: "McLaren", 9: "Sauber", 41: "F1 World", 104: "F1 Custom Team",
}


def finite(value):
    return value if math.isfinite(value) else None


class LiveState:
    def __init__(self):
        self.frames = {}
        self.updated = {}
        self.lap = {}
        self.car = {}
        self.status = {}
        self.tyres = {}
        self.damage = {}
        self.last_completed = None
        self.active_cars = None
        self.spacing = 2
        self.track = {
            "id": None, "name": None, "length_m": None,
            "points": [], "point_sectors": [], "cars": [],
        }

    def ingest(self, packet, now=None):
        h = packet.header
        kind, player = h.packet_id, h.player_car_index
        if h.overall_frame_identifier <= self.frames.get(kind, -1):
            return False
        self.frames[kind] = h.overall_frame_identifier
        self.updated[str(kind)] = time.time() if now is None else now

        if kind == 2:
            lap = packet.lap_data[player]
            self.lap = {
                "number": lap.current_lap_num,
                "time_ms": lap.current_lap_time_in_ms,
                "distance_m": finite(lap.lap_distance),
                "sector": lap.sector + 1,
                "invalid": bool(lap.current_lap_invalid),
                "sectors_ms": [
                    lap.sector1_time_ms_part + 60000 * lap.sector1_time_minutes_part,
                    lap.sector2_time_ms_part + 60000 * lap.sector2_time_minutes_part,
                    None,
                ],
            }
        elif kind == 1:
            if self.track["id"] is not None and self.track["id"] != packet.track_id:
                self.track["points"] = []
                self.track["point_sectors"] = []
                self.track["cars"] = []
                self.spacing = 2
            self.track.update(
                id=packet.track_id,
                name=TRACKS.get(packet.track_id, f"Track {packet.track_id}"),
                length_m=packet.track_length,
                starts=[
                    0,
                    finite(packet.sector2_lap_distance_start),
                    finite(packet.sector3_lap_distance_start),
                ],
            )
        elif kind == 0:
            cars = []
            indices = range(self.active_cars) if self.active_cars else [player]
            for index in indices:
                car = packet.car_motion_data[index]
                if not all(math.isfinite(v) for v in (
                    car.world_position_x, car.world_position_z
                )):
                    continue
                cars.append({
                    "index": index, "player": index == player,
                    "x": round(car.world_position_x, 2),
                    "z": round(car.world_position_z, 2),
                })
            self.track["cars"] = cars
            position = next((c for c in cars if c["player"]), None)
            if position:
                point = [position["x"], position["z"]]
                points, tags = self.track["points"], self.track["point_sectors"]
                distance = math.dist(points[-1], point) if points and points[-1] else None
                sector = self.lap.get("sector")
                starts = self.track.get("starts", [])
                lap_distance = self.lap.get("distance_m")
                length = self.track["length_m"] or 0
                if (
                    len(starts) == 3 and all(v is not None for v in starts)
                    and 0 < starts[1] < starts[2] < length
                    and lap_distance is not None and lap_distance >= 0
                ):
                    sector = 1 + int(lap_distance >= starts[1]) + int(lap_distance >= starts[2])
                if distance is None or distance >= self.spacing:
                    if distance is not None and distance > 150:
                        points.append(None)
                        tags.append(None)
                    points.append(point)
                    tags.append(sector)
                if len(points) > 2048:
                    keep = [
                        i for i, p in enumerate(points)
                        if p is None or i % 2 == 0 or i == len(points) - 1
                    ][-2048:]
                    self.track["points"] = [points[i] for i in keep]
                    self.track["point_sectors"] = [tags[i] for i in keep]
                    self.spacing *= 2
        elif kind == 4:
            self.active_cars = packet.num_active_cars
            person = packet.participants[player]
            self.car = {
                "team_id": person.team_id,
                "team": TEAMS.get(person.team_id, f"Team {person.team_id}"),
                "driver": person.name.decode("utf-8", errors="replace"),
                "number": person.race_number,
                "colours": [
                    "#%02x%02x%02x" % (c.red, c.green, c.blue)
                    for c in person.livery_colours[:person.num_colours]
                ],
            }
        elif kind == 6:
            t = packet.car_telemetry_data[player]
            self.status.update(engine_c=t.engine_temperature, drs_open=bool(t.drs))
            self.tyres.update(
                surface_c=list(t.tyres_surface_temperature),
                inner_c=list(t.tyres_inner_temperature),
                pressure_psi=[finite(v) for v in t.tyres_pressure],
                brakes_c=list(t.brakes_temperature),
            )
        elif kind == 7:
            s = packet.car_status_data[player]
            self.status.update(
                fuel_kg=finite(s.fuel_in_tank),
                ers_j=finite(s.ers_store_energy),
                max_rpm=s.max_rpm,
                idle_rpm=s.idle_rpm,
                brake_bias=s.front_brake_bias,
                drs_allowed=bool(s.drs_allowed),
            )
        elif kind == 10:
            d = packet.car_damage_data[player]
            self.tyres["wear_pct"] = [finite(v) for v in d.tyres_wear]
            self.damage = {
                name: getattr(d, name) for name in (
                    "front_left_wing_damage", "front_right_wing_damage",
                    "rear_wing_damage", "engine_damage",
                )
            }
        elif kind == 11 and packet.car_idx == player:
            for index in range(packet.num_laps - 1, -1, -1):
                row = packet.lap_history_data[index]
                if row.lap_time_in_ms and index + 1 < self.lap.get("number", 0):
                    self.last_completed = {"number": index + 1, **history_lap(row)}
                    break
        return True

    def snapshot(self):
        return deepcopy({
            "lap": self.lap, "car": self.car, "status": self.status,
            "tyres": self.tyres, "damage": self.damage, "track": self.track,
            "last_completed": self.last_completed, "updated": self.updated,
        })
