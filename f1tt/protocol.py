import math
from f1.packets import PacketHeader, HEADER_FIELD_TO_PACKET_TYPE


class PacketError(ValueError):
    pass


def decode(raw):
    if len(raw) < PacketHeader.size():
        raise PacketError("Truncated packet header")
    header = PacketHeader.unpack(raw)
    if header.packet_format != 2025 or header.game_year != 25:
        raise PacketError("Select F1 2025 UDP format")
    cls = HEADER_FIELD_TO_PACKET_TYPE.get(
        (header.packet_format, header.packet_version, header.packet_id)
    )
    if cls is None:
        raise PacketError("Unsupported packet ID/version")
    if len(raw) != cls.size():
        raise PacketError(
            f"Packet {header.packet_id}: expected {cls.size()} bytes, got {len(raw)}"
        )
    if header.player_car_index >= 22:
        raise PacketError("Invalid player index")
    packet = cls.unpack(raw)
    if header.packet_id == 11 and (
        packet.car_idx >= 22 or packet.num_laps > 100
    ):
        raise PacketError("Invalid history counts")
    if header.packet_id == 4:
        if not 0 < packet.num_active_cars <= 22:
            raise PacketError("Invalid participant count")
        if header.player_car_index >= packet.num_active_cars:
            raise PacketError("Player is outside active participants")
        if any(p.num_colours > 4 for p in packet.participants[:packet.num_active_cars]):
            raise PacketError("Invalid livery colour count")
    if header.packet_id == 6:
        telemetry = packet.car_telemetry_data[header.player_car_index]
        if not all(math.isfinite(v) for v in (
            telemetry.throttle, telemetry.brake, telemetry.steer
        )):
            raise PacketError("Non-finite driving telemetry")
    return packet


def history_lap(lap):
    sectors = [
        getattr(lap, f"sector{i}_time_ms_part")
        + 60000 * getattr(lap, f"sector{i}_time_minutes_part")
        for i in (1, 2, 3)
    ]
    total = int(lap.lap_time_in_ms)
    flags = int(lap.lap_valid_bit_flags)
    valid = (
        flags & 15 == 15
        and total > 0
        and all(value > 0 for value in sectors)
        and sum(sectors) == total
    )
    return {
        "time_ms": total,
        "sectors": sectors,
        "valid": bool(valid),
        "valid_flags": flags,
    }
