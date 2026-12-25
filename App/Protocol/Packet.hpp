#pragma once
// Protokoll mellom STM32 og PC. Ingen HAL-avhengighet, slik at den kan testes på PC.
//
// MCU -> PC:  [0xAA][TYPE][SEQ][TS 4B LE, ms][PAYLOAD][CRC8]
//   CRC8 (poly 0x07, init 0) dekker alt etter startbyten (TYPE ... siste payload-byte).
//   SEQ teller per TYPE (wrapper 255->0), så PC kan se tapte pakker per strøm.
//   Payload-lengde er gitt av TYPE.
//
// PC -> MCU:  [0xBB][CMD][ARG][CRC8]   (fast lengde 4 byte, CRC8 over CMD og ARG)
#include <cstddef>
#include <cstdint>

namespace Protocol {

constexpr uint8_t START_TX = 0xAA;
constexpr uint8_t START_RX = 0xBB;

enum class Type : uint8_t {
    IMU     = 0x01,  // 12 B: AccX,Y,Z, GyroX,Y,Z (int16 LE, rå BMI270-verdier)
    VBUS    = 0x02,  // 6 B: spenning u16, strøm i16, effekt u16 (rå INA236-registre)
    TRIMMER = 0x03,  // 6 B: som VBUS
    IMU_TEMP = 0x04, // 2 B: BMI270-temperatur, int16 LE rå (°C = raw/512 + 23, -32768 = ugyldig). Sendes ca. 1 Hz når IMU er på
    STATUS  = 0x10,  // 8 B: aktive strømmer u8, flagg u8 (bit0 SD-fil åpen, bit1 SD-feil), droppede USB-pakker u16, droppede SD-pakker u16, 2 B reservert
};

constexpr size_t HEADER_SIZE  = 7;   // start + type + seq + 4B timestamp
constexpr size_t MAX_PAYLOAD  = 16;
constexpr size_t MAX_PACKET   = HEADER_SIZE + MAX_PAYLOAD + 1;

// Bitmaske for aktive strømmer (kommando 0x01)
enum Stream : uint8_t {
    STREAM_IMU     = 1u << 0,
    STREAM_VBUS    = 1u << 1,
    STREAM_TRIMMER = 1u << 2,
    STREAM_SD_LOG  = 1u << 3,
};

enum class Cmd : uint8_t {
    SET_STREAMS = 0x01,  // ARG = bitmaske
    GET_STATUS  = 0x02,  // ARG ignoreres; MCU svarer med STATUS-pakke
};

// Payload-lengde for en type, 0 hvis ukjent
size_t payloadSize(Type type);

uint8_t crc8(const uint8_t* data, size_t len, uint8_t crc = 0);

// Bygger en komplett pakke i `out` (må ha plass til MAX_PACKET). Returnerer lengde, 0 ved feil.
size_t buildPacket(uint8_t* out, Type type, uint8_t seq, uint32_t timestampMs,
                   const uint8_t* payload, size_t payloadLen);

// Bygger en kommando (4 byte) i `out`. Brukes bl.a. av testene.
size_t buildCommand(uint8_t* out, Cmd cmd, uint8_t arg);

struct Command {
    uint8_t cmd;
    uint8_t arg;
};

// Byte-for-byte parser for kommandoer fra PC. Trygg å kalle fra CDC_Receive_FS (kort og uten blokkering).
class CommandParser {
public:
    // Mater inn én byte. Returnerer true og fyller `out` når en gyldig kommando er mottatt.
    bool feed(uint8_t byte, Command& out);
    uint32_t crcErrors() const { return crcErrors_; }

private:
    uint8_t buf_[4] = {0, 0, 0, 0};
    uint8_t n_ = 0;
    uint32_t crcErrors_ = 0;
};

}  // namespace Protocol
