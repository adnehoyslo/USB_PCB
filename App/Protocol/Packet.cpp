#include "Packet.hpp"

namespace Protocol {

size_t payloadSize(Type type) {
    switch (type) {
        case Type::IMU:     return 12;
        case Type::VBUS:    return 6;
        case Type::TRIMMER: return 6;
        case Type::IMU_TEMP: return 2;
        case Type::STATUS:  return 8;
    }
    return 0;
}

uint8_t crc8(const uint8_t* data, size_t len, uint8_t crc) {
    for (size_t i = 0; i < len; ++i) {
        crc ^= data[i];
        for (uint8_t bit = 0; bit < 8; ++bit) {
            crc = (crc & 0x80) ? static_cast<uint8_t>((crc << 1) ^ 0x07) : static_cast<uint8_t>(crc << 1);
        }
    }
    return crc;
}

size_t buildPacket(uint8_t* out, Type type, uint8_t seq, uint32_t timestampMs,
                   const uint8_t* payload, size_t payloadLen) {
    if (payloadLen != payloadSize(type) || payloadLen > MAX_PAYLOAD) {
        return 0;
    }
    out[0] = START_TX;
    out[1] = static_cast<uint8_t>(type);
    out[2] = seq;
    out[3] = static_cast<uint8_t>(timestampMs);
    out[4] = static_cast<uint8_t>(timestampMs >> 8);
    out[5] = static_cast<uint8_t>(timestampMs >> 16);
    out[6] = static_cast<uint8_t>(timestampMs >> 24);
    for (size_t i = 0; i < payloadLen; ++i) {
        out[HEADER_SIZE + i] = payload[i];
    }
    out[HEADER_SIZE + payloadLen] = crc8(out + 1, HEADER_SIZE - 1 + payloadLen);
    return HEADER_SIZE + payloadLen + 1;
}

size_t buildCommand(uint8_t* out, Cmd cmd, uint8_t arg) {
    out[0] = START_RX;
    out[1] = static_cast<uint8_t>(cmd);
    out[2] = arg;
    out[3] = crc8(out + 1, 2);
    return 4;
}

bool CommandParser::feed(uint8_t byte, Command& out) {
    if (n_ == 0 && byte != START_RX) {
        return false;  // vent på startbyte
    }
    buf_[n_++] = byte;
    if (n_ < 4) {
        return false;
    }
    if (crc8(buf_ + 1, 2) == buf_[3]) {
        out.cmd = buf_[1];
        out.arg = buf_[2];
        n_ = 0;
        return true;
    }
    // Feil CRC: kast første byte og søk etter neste startbyte i resten, slik at vi resynkroniserer
    ++crcErrors_;
    uint8_t keep = 0;
    uint8_t i = 1;
    while (i < 4 && buf_[i] != START_RX) ++i;
    for (; i < 4; ++i) buf_[keep++] = buf_[i];
    n_ = keep;
    return false;
}

}  // namespace Protocol
